"""Synthetic regression coverage for encrypted settings, recovery and storage."""

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from contact_manager import history, merge_actions, preferences, review, storage, working
from contact_manager.server import FRONTEND, LocalServer
from contact_manager.workspace import Workspace, WorkspaceError
from test_name_rules import vcard


LOCAL = vcard("Example;Avery;;;", "Avery Example", "EMAIL:avery@EXAMPLE.INVALID",
              "TEL:020 7946 0958 ext. 004", "X-SAMPLE:Protected synthetic value")
FORMATTED = vcard("Example;Riley;;;", "Riley Example", "TEL:+442079460958", "EMAIL:riley@example.invalid")


def binding(active):
    return {"session": active["id"], "basis": active["basis"], "epoch": active["epoch"]}


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = storage.Vault.initialize(directory / "vault", confirm_key=lambda _: None)
        self.app = Workspace(self.vault)

    def load(self, data=LOCAL + FORMATTED, name="Synthetic session", intent="cleanup", *, existing=False):
        setup = storage.ImportSetup(name, "generic", "generic", intent)
        if existing:
            snapshot = self.vault.import_bytes("synthetic.vcf", data, setup=setup)
            return self.app.open(snapshot.id)
        return self.app.import_bytes("synthetic.vcf", data, setup)

    def settings(self, changes, apply=None, revision=None):
        if revision is None:
            revision = preferences.read(self.vault).revision
        return self.app.save_settings({"revision": revision, "changes": changes, "apply": apply})

    def override(self, active, **changes):
        return self.app.configure_session({**binding(active), "overrides": changes})

    def state(self, active):
        return working.read(self.vault, active["id"])

    def findings(self, active, rule):
        return [item.row for item in review.candidates(self.state(active)).values() if item.row["rule"] == rule]

    def test_encrypted_standard_snapshots_resume_and_session_isolation(self):
        before = self.load(name="Existing synthetic session", existing=True)
        standard = {"phone_region": "GB", "phone_format": "e164", "modes": {"R027": "I"}}
        result = self.settings({"standard": standard, "display": {"theme": "dark", "textSize": "large", "contrast": "high",
                                 "columns": ["organization"], "sort": "organization:desc", "sidebar": "compact", "dateFormat": "ymd"},
                                "regionConfirmed": True, "retentionDays": 90})
        self.assertEqual(result["active"]["epoch"], before["epoch"])
        self.assertEqual(result["settings"]["display"]["theme"], "dark")
        self.assertEqual(self.state(before).configuration.effective(), preferences.Profile())
        self.assertTrue(self.findings(before, "R027"))
        with self.assertRaisesRegex(WorkspaceError, "Close the active"):
            self.load(name="Blocked synthetic session")
        self.app.close(before["id"])
        later = self.load(name="New synthetic session")
        self.assertEqual(later["preferences"]["effective"]["phone_region"], "GB")
        self.assertFalse(self.findings(later, "R027"))
        r011 = self.findings(later, "R011")[0]
        self.assertEqual(r011["mode"], "P")
        self.assertEqual(r011["changes"][0]["after"], "+442079460958 ext. 004")
        updated = self.override(later, phone_region=None, alternate_regions=["GB"], modes={"R027": None})
        self.assertTrue(self.findings(updated, "R027"))
        self.assertEqual(self.findings(updated, "R011")[0]["mode"], "P")
        self.assertEqual(preferences.read(self.vault).standard.phone_region, "GB")
        # Simulate a fresh server after interruption. Settings and contacts survive without a browser cache.
        self.app = Workspace(storage.Vault(self.vault.directory, self.vault.key))
        home = self.app.home()
        self.assertIsNone(home["active"])
        self.assertEqual(home["recentSession"], later["id"])
        self.assertEqual(home["settings"], result["settings"])
        reopened = self.app.open(home["recentSession"])
        self.assertEqual(reopened["preferences"], updated["preferences"])
        self.assertEqual(self.vault.original(reopened["id"])[1], LOCAL + FORMATTED)
        self.assertNotIn(b'"phone_region"', self.vault.catalog.read_bytes())
        self.assertEqual([item.id for item in self.state(reopened).snapshot.records],
                         [item.id for item in self.state(later).original.records])
        self.app.close(reopened["id"])
        again = self.app.open(before["id"])
        self.assertEqual(again["preferences"]["effective"], preferences.Profile().public())
        self.assertTrue(self.findings(again, "R027"))

    def test_safety_modes_schema_migration_bypass_and_stale_settings(self):
        active = self.load(intent="migration")
        for changes in ({"standard": {"modes": {"R054": "A"}}}, {"standard": {"modes": {"R152": "I"}}},
                        {"standard": {"modes": {"R097": "I"}}}, {"standard": {"phone_region": "XX"}},
                        {"standard": {"alternate_regions": ["GB", "GB"]}}, {"display": {"textSize": []}},
                        {"dictionaries": []}, {"retentionDays": -1}):
            with self.subTest(changes=changes), self.assertRaises(storage.StorageError):
                self.settings(changes)
        with self.assertRaisesRegex(storage.StorageError, "Migration-only"):
            self.settings({"standard": {"phone_region": "GB"}}, apply=binding(active))
        self.assertEqual(preferences.read(self.vault).revision, 0)
        self.assertEqual(self.app.public()["review"]["pending"], 0)
        self.settings({"display": {"theme": "dark"}})
        with self.assertRaisesRegex(storage.StorageError, "preferences changed"):
            self.settings({"display": {"theme": "light"}}, revision=0)
        self.assertEqual(preferences.read(self.vault).display["theme"], "dark")
        self.app.close(active["id"])
        current = self.load()
        with self.assertRaisesRegex(storage.StorageError, "Standard profile changed"):
            self.app.configure_session({**binding(current), "adoptStandard": True, "revision": 0})
        # Existing vaults without session configuration retain the historical defaults.
        self.app.close(current["id"])
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("DELETE FROM session_preferences WHERE session_id = ?", (current["id"],))
        self.settings({"standard": {"phone_region": "GB"}})
        self.assertEqual(self.app.open(current["id"])["preferences"]["effective"], preferences.Profile().public())

    def test_declines_preserved_settings_invalidate_stale_apps_and_undo_stays_sequential(self):
        active = self.load(existing=True)
        state = self.state(active)
        first = self.findings(active, "R027")[0]
        initial = self.app.decide({**binding(active), "ids": [first["id"]], "status": "skipped",
                                   "revisions": {first["contact"]: first["revision"]}})
        before = self.state(initial)
        updated = self.override(initial, modes={"R027": "P"})
        same = self.findings(updated, "R027")[0]
        self.assertEqual((same["mode"], same["status"]), ("P", "skipped"))
        self.assertNotEqual(same["id"], first["id"])
        event = history.event(self.vault, updated["id"], {"id": str(updated["epoch"])})
        self.assertEqual(event["kind"], "settings")
        self.assertEqual(self.state(updated).snapshot, state.snapshot)
        self.assertEqual(self.state(updated).decisions, before.decisions)
        with self.assertRaisesRegex(storage.StorageError, "workspace changed"):
            self.app.decide({**binding(initial), "ids": [first["id"]], "status": "accepted",
                             "revisions": {first["contact"]: first["revision"]}})
        undone = self.app.undo(binding(updated))
        self.assertFalse(undone["undoAvailable"])
        self.assertEqual(self.findings(undone, "R027")[0]["mode"], "P")
        self.assertEqual(self.findings(undone, "R027")[0]["status"], "pending")
        accepted = self.app.decide({**binding(undone), "ids": [same["id"]], "status": "accepted",
                                    "revisions": {same["contact"]: 0}})
        changed = self.override(accepted, modes={"R027": "I"})
        self.assertEqual(changed["review"]["accepted"], 1)
        final = self.app.undo(binding(changed))
        self.assertFalse(final["undoAvailable"])
        self.assertEqual(self.state(final).snapshot, state.snapshot)
        self.assertEqual(self.vault.original(active["id"])[1], LOCAL + FORMATTED)

    def test_standard_apply_is_atomic_and_duplicate_previews_honor_session_modes(self):
        first = vcard("Example;Avery;;;", "Avery Example", "TEL:+12025550101", "NOTE:First")
        second = vcard("Example;Avery;;;", "Avery Example", "TEL:+12025550101", "NOTE:Second")
        active = self.load(first + second)
        state = self.state(active)
        pair, = merge_actions.analyze(state).pairs
        finder = {**binding(active), "fingerprint": pair.fingerprint, "survivor": pair.match.contacts[0], "selections": {}}
        preview = self.app.merge_preview(finder)
        finder["selections"] = {field["id"]: "all" for field in preview["conflicts"]}
        self.assertTrue(self.app.merge_preview(finder)["ready"])
        standard = {"modes": {"R085": "I"}, "phone_format": "e164"}
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            for statement in working._SCHEMA:
                conn.execute(statement)
            conn.execute("""CREATE TRIGGER abort_settings BEFORE INSERT ON change_history WHEN NEW.kind = 'settings'
                BEGIN SELECT RAISE(ABORT, 'synthetic rollback'); END""")
        with self.assertRaisesRegex(storage.StorageError, "encrypted database"):
            self.settings({"standard": standard}, apply=binding(active))
        self.assertEqual(preferences.read(self.vault).revision, 0)
        self.assertEqual(self.state(active), state)
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("DROP TRIGGER abort_settings")
        applied = self.settings({"standard": standard}, apply=binding(active))["active"]
        self.assertFalse(applied["undoAvailable"])
        self.assertFalse(merge_actions.analyze(self.state(applied)).pairs)
        with self.assertRaisesRegex(WorkspaceError, "session changed"):
            self.app.merge_preview(finder)
        with self.assertRaisesRegex(storage.StorageError, "changed"):
            self.app.merge({**finder, "confirmed": True, "revisions": {key: 0 for key in pair.match.contacts}})
        self.assertEqual(self.state(applied).snapshot, state.snapshot)

    def test_spreadsheet_rescan_uses_overrides_and_stales_previous_workbook(self):
        active = self.load()
        first_workbook = self.app.spreadsheet_download({**binding(active), "format": "xlsx"})[2]
        updated = self.override(active, modes={"R027": "I"})
        with self.assertRaisesRegex(storage.StorageError, "stale"):
            self.app.spreadsheet_import({"session": active["id"]}, first_workbook, apply=False)
        workbook = load_workbook(BytesIO(self.app.spreadsheet_download({**binding(updated), "format": "xlsx"})[2]))
        sheet = workbook["Contacts"]
        email = next(cell.column for cell in sheet[1] if cell.value == "Email")
        self.assertFalse(any(cell.comment and "R027" in cell.comment.text for row in sheet for cell in row))
        sheet.cell(2, email).value = "avery@SYNTHETIC.INVALID"
        payload = BytesIO()
        workbook.save(payload)
        args = {"session": active["id"]}
        preview = self.app.spreadsheet_import(args, payload.getvalue(), apply=False)
        result = self.app.spreadsheet_import({**args, "confirmed": True, "token": preview["token"]}, payload.getvalue(), apply=True)
        self.assertFalse(self.findings(result, "R027"))
        default = self.override(result, modes={})
        self.assertEqual(self.findings(default, "R027")[0]["fields"][0]["value"], "avery@SYNTHETIC.INVALID")

    def test_fallback_does_not_override_card_country_or_grant_automatic_approval(self):
        profile = preferences.parse_profile({"alternate_regions": ["GB"], "phone_format": "e164"})
        engine = preferences.engine(profile)
        for fields, expected in (((), "P"), (("ADR:;;;;;;Canada",), "M")):
            data = vcard("Example;Avery;;;", "Avery Example", "TEL:020 7946 0958 ext. 004", *fields)
            card = storage.vcf.inspect(data).cards[0]
            finding = next(row for row in engine.scan(card) if row.rule_id == "R011")
            self.assertEqual(finding.mode, expected)
            if expected == "P":
                self.assertEqual(finding.evidence.changes[0].after, "+442079460958 ext. 004")

    def test_detached_retention_and_session_deletion_rollback_keep_exact_original(self):
        first = self.load(name="Delete later")
        first_b = binding(first)
        self.override(first, phone_format="e164")
        indicator = first["id"]
        with self.assertRaisesRegex(WorkspaceError, "Close the session"):
            self.app.delete_storage({"id": indicator, "confirm": indicator, "action": "session"})
        with self.assertRaisesRegex(storage.StorageError, "required by a saved session"):
            self.app.delete_storage({"id": indicator, "confirm": indicator, "action": "backup"})
        with self.assertRaisesRegex(WorkspaceError, "confirm"):
            self.app.delete_storage({"id": indicator, "action": "session"})
        before = self.state(first)
        archive = self.vault._archive_path(indicator)
        encrypted = archive.read_bytes()
        self.app.close(indicator)
        second = self.load(name="Keep this session")
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("""CREATE TRIGGER abort_delete BEFORE DELETE ON records
                BEGIN SELECT RAISE(ABORT, 'synthetic rollback'); END""")
        with self.assertRaisesRegex(storage.StorageError, "encrypted database"):
            self.app.delete_storage({"id": indicator, "confirm": indicator, "action": "session"})
        self.assertEqual(self.state(first), before)
        self.assertEqual(archive.read_bytes(), encrypted)
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("DROP TRIGGER abort_delete")
        updated = self.app.delete_storage({"id": indicator, "confirm": indicator, "action": "session"})
        self.assertEqual([row["id"] for row in updated["sessions"]], [second["id"]])
        self.assertEqual([row["id"] for row in updated["backups"]], [indicator])
        self.assertEqual(self.vault.original(indicator)[1], LOCAL + FORMATTED)
        self.assertEqual(archive.read_bytes(), encrypted)
        self.assertEqual(self.app.home()["recentSession"], second["id"])
        with self.assertRaisesRegex(WorkspaceError, "matching session"):
            self.app.configure_session({**first_b, "overrides": {}})
        age = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
        with storage._database(archive, self.vault.key, "rw") as conn, conn:
            conn.execute("UPDATE original SET imported_at = ?", (age,))
        self.assertFalse(self.app.storage()["backups"][0]["due"])
        self.settings({"retentionDays": 30})
        self.assertTrue(self.app.storage()["backups"][0]["due"])
        self.assertTrue(archive.is_file())
        self.app.delete_storage({"id": indicator, "confirm": indicator, "action": "backup"})
        self.assertFalse(archive.exists())
        self.assertEqual(self.vault.original(second["id"])[1], LOCAL + FORMATTED)

    def test_interrupted_import_archive_recovery_and_missing_backup_guard(self):
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("""CREATE TRIGGER abort_index BEFORE INSERT ON imports
                BEGIN SELECT RAISE(ABORT, 'synthetic interruption'); END""")
        with self.assertRaisesRegex(storage.StorageError, "encrypted database"):
            self.load()
        orphan, = self.app.storage()["backups"]
        self.assertTrue(orphan["available"])
        self.assertEqual(self.vault.original(orphan["id"])[1], LOCAL + FORMATTED)
        self.assertEqual(self.vault.sessions(), ())
        bad = storage.Vault(self.vault.directory, bytes(32))
        with self.assertRaises(storage.StorageError):
            bad.original(orphan["id"])
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("DROP TRIGGER abort_index")
        active = self.load()
        self.app.close(active["id"])
        archive = self.vault._archive_path(active["id"])
        archive.unlink()  # Synthetic disk loss, not the application deletion action.
        self.assertFalse(self.app.home()["sessions"][0]["backup_available"])
        with self.assertRaises(storage.StorageError):
            self.app.delete_storage({"id": active["id"], "confirm": active["id"], "action": "session"})
        self.assertEqual(self.vault.sessions()[0].id, active["id"])

    def test_backup_deletion_cannot_race_an_import_between_publication_and_indexing(self):
        published, release = threading.Event(), threading.Event()
        identifiers = []
        original_backup = self.vault._backup

        def publish(identifier, *args):
            original_backup(identifier, *args)
            identifiers.append(identifier)
            published.set()
            if not release.wait(5):
                raise RuntimeError("Synthetic test did not release the import")

        with patch.object(self.vault, "_backup", side_effect=publish), ThreadPoolExecutor(2) as pool:
            importing = pool.submit(self.vault.import_bytes, "synthetic.vcf", LOCAL)
            try:
                self.assertTrue(published.wait(5))
                deletion = pool.submit(self.vault.delete_detached_backup, identifiers[0])
            finally:
                release.set()
            snapshot = importing.result(timeout=5)
            with self.assertRaisesRegex(storage.StorageError, "required by a saved session"):
                deletion.result(timeout=5)
        self.assertEqual(self.vault.original(snapshot.id)[1], LOCAL)


class PreferencesHTTPTests(unittest.TestCase):
    def test_lock_and_authenticated_settings_and_deletion_routes(self):
        with tempfile.TemporaryDirectory() as directory:
            vault = storage.Vault.initialize(Path(directory) / "vault", confirm_key=lambda _: None)
            with LocalServer(0, FRONTEND, vault) as server:
                with self.assertRaisesRegex(storage.StorageError, "vault open"):
                    LocalServer(0, FRONTEND, vault)
                thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
                thread.start()
                try:
                    def request(method, path, headers=None, body=None):
                        with closing(HTTPConnection(*server.server_address, timeout=7)) as conn:
                            conn.request(method, path, headers=headers or {}, body=body)
                            response = conn.getresponse()
                            return response.status, response.read()

                    self.assertEqual(request("GET", "/api/settings")[0], 403)
                    self.assertEqual(request("GET", "/api/storage")[0], 403)
                    auth = {"X-Contact-Session": server.session}
                    self.assertEqual(request("GET", "/api/storage/backup", auth)[0], 400)
                    headers = {**auth, "Content-Type": "application/json", "Origin": server.origin}
                    for endpoint in ("/api/settings", "/api/settings/session", "/api/storage/delete"):
                        self.assertEqual(request("POST", endpoint, headers, b"{}")[0], 403)
                        self.assertEqual(request("POST", endpoint, {**headers, "X-Contact-CSRF": server.csrf,
                                                                  "Origin": "http://example.invalid"}, b"{}")[0], 403)
                    valid = {**headers, "X-Contact-CSRF": server.csrf}
                    status, raw = request("POST", "/api/settings", valid,
                                          b'{"revision":0,"changes":{"display":{"theme":"dark"}}}')
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(raw)["settings"]["display"]["theme"], "dark")
                    self.assertEqual(request("POST", "/api/storage/delete", valid, b"{}")[0], 400)
                finally:
                    server.shutdown()
                    thread.join()
            with LocalServer(0, FRONTEND, storage.Vault(vault.directory, vault.key)) as server:
                self.assertEqual(server.workspace.home()["settings"]["display"]["theme"], "dark")
