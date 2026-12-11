"""Synthetic provider simulations. These assertions do not exercise provider accounts."""

import base64
import csv
import json
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from contact_manager import modified_export, outlook_csv, storage, vcf, working
from contact_manager.server import FRONTEND, LocalServer
from contact_manager.workspace import Workspace, WorkspaceError
from test_name_rules import vcard


APPLE = vcard("Sample;Élise;;;", "Élise Sample", "PRODID:-//Apple Inc.//macOS 15.0//EN",
              "item1.TEL;TYPE=WORK:+1 202 555 0101", "item1.X-ABLABEL:Dispatch", "item1.X-CUSTOM:Local label metadata",
              "X-SYNTHETIC:Preserve this value", "UID:synthetic-apple")
ANDROID = vcard("Example;Morgan;;;", "Morgan Example", "PRODID:-//Google LLC//Android 15//EN", "UID:synthetic-android")
V4 = vcard(None, "Élise Sample", "FN-ALIAS:Synthetic alias", "EMAIL:elise@EXAMPLE.INVALID",
           "TEL;VALUE=uri;TYPE=WORK:tel:+12025550101;ext=004", "PHOTO:data:image/jpeg;base64,/9j/2Q==",
           "UID;VALUE=uri:urn:uuid:00000000-0000-4000-8000-000000000001", "X-NOTE:Keep original",
           "NOTE:Unmodified\\ntext", version="4.0")
LEGACY = (b"BEGIN:VCARD\r\nVERSION:2.1\r\nN:Sample;Avery;;;\r\n"
          b"FN;CHARSET=ISO-8859-1;ENCODING=QUOTED-PRINTABLE:Andr=E9 Sample\r\n"
          b"TEL;HOME;VOICE:+1 202 555 0102\r\nPHOTO;ENCODING=BASE64;JPEG:/9j/2Q==\r\n"
          b"UID:synthetic-legacy\r\nEND:VCARD\r\n")
OUTLOOK = vcard("Sample;Élise;;;", "Élise Sample", "ORG:Synthetic Lab;Research",
                "TEL;TYPE=HOME:+12025550101", "TEL;TYPE=HOME:02000000123", "TEL;TYPE=HOME:02000000124",
                "TEL;TYPE=CELL;VALUE=uri:tel:+12025550102;ext=004",
                "EMAIL:elise@EXAMPLE.INVALID", "EMAIL;TYPE=INTERNET:second@example.invalid",
                "EMAIL:third@example.invalid", "EMAIL:fourth@example.invalid",
                "ADR;TYPE=HOME:;;1 Sample Rd;Sample Town;MA;00501;US", "NOTE:Line 1\\nLine 2",
                "UID:synthetic-outlook", "X-LOCAL:Keep", "PHOTO;ENCODING=b;TYPE=JPEG:/9j/2Q==")


def binding(active):
    return {"session": active["id"], "basis": active["basis"], "epoch": active["epoch"]}


def options(destination, format_, exclude=False):
    return {"destination": destination, "format": format_, "exclude": exclude}


def cards(payload):
    result = vcf.inspect(payload)
    assert result.exportable
    return result.cards


def first(card, name):
    return next(prop for prop in card.properties if prop.name == name)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = storage.Vault.initialize(directory / "vault", confirm_key=lambda _: None)
        self.workspace = Workspace(self.vault)

    def load(self, payload, source="unknown", destination="icloud", intent="migration"):
        active = self.workspace.import_bytes("synthetic.vcf", payload, storage.ImportSetup("Synthetic", source, destination, intent))
        self.session = active["id"]
        self.archive = self.vault._archive_path(self.session)
        self.sealed = self.archive.read_bytes()
        self.data = payload
        return active

    def state(self):
        return working.read(self.vault, self.session)

    def request(self, active, settings, selected=None):
        return {**binding(active), "scope": "all" if selected is None else "selected", "selected": selected,
                "options": settings, "filename": "migration.csv" if settings["format"] == "csv-outlook" else "migration.vcf"}

    def approve(self, request, **changes):
        return self.workspace.export({**request, "token": self.workspace.export_preview(request)["token"],
                                      "acknowledgeWarnings": True, "approveTransforms": True, "approveExclusions": True, **changes})[1]

    def test_source_uses_explicit_markers_and_never_overwrites_selected_provider(self):
        active = self.load(APPLE, source="google")
        summary = active["sourceInspection"]
        self.assertEqual(summary["provider"], "icloud")
        self.assertEqual(summary["versions"], {"3.0": 1})
        self.assertTrue(summary["mismatch"])
        self.assertEqual(active["setup"]["source"], "google")
        self.assertEqual(summary["linkedCards"], 1)
        self.workspace.close(self.session)
        active = self.load(APPLE + ANDROID)
        self.assertIsNone(active["sourceInspection"]["provider"])
        self.assertIn("mixed", active["sourceInspection"]["message"])
        self.workspace.close(self.session)
        active = self.load(vcard("Example;Avery;;;", "Avery Example", "item1.X-ABLABEL:Apple"))
        self.assertIsNone(active["sourceInspection"]["provider"])
        self.assertIn("Apple-style", active["sourceInspection"]["message"])
        self.workspace.close(self.session)
        active = self.load(b'"First Name","Last Name"\r\n"Synthetic","Example"\r\n')
        self.assertEqual(active["sourceInspection"]["format"], "Unrecognised")
        with self.assertRaisesRegex(storage.StorageError, "integrity issues"):
            self.workspace.export_preview(self.request(active, options("outlook-new", "csv-outlook", True)))
        self.assertEqual(self.vault.original(self.session)[1], self.data)

    def test_v4_to_v3_requires_approval_and_preserves_bytes_dialing_and_custom_fields(self):
        active = self.load(V4)
        request = self.request(active, options("icloud", "vcf3"))
        first_plan = self.workspace.export_preview(request)
        self.assertIsNone(first_plan["token"])
        self.assertGreater(first_plan["counts"]["block"], 0)
        self.assertEqual(first_plan["rule"], "R155")
        request["options"]["exclude"] = True
        before = self.state()
        preview = self.workspace.export_preview(request)
        report = self.workspace.export_preview(request, report=True)
        self.assertIn("FN-ALIAS", {row["field"] for row in report["findings"] if row["level"] == "exclude"})
        self.assertNotIn("token", report)
        self.assertEqual(preview["counts"]["exclude"], 1)
        self.assertGreater(preview["counts"]["transform"], 0)
        for key, message in (("acknowledgeWarnings", "Acknowledge"), ("approveTransforms", "transformations"),
                             ("approveExclusions", "exclusions")):
            with self.subTest(key=key), self.assertRaisesRegex(WorkspaceError, message):
                self.approve(request, **{key: False})
        output = self.approve(request)
        actual, = cards(output.payload)
        self.assertEqual(actual.version, "3.0")
        self.assertEqual(first(actual, "N").text, ";;;;")
        self.assertEqual(first(actual, "TEL").text, "+12025550101 ext. 004")
        self.assertEqual(first(actual, "TEL").parameters, (("TYPE", b"WORK"),))
        self.assertEqual(first(actual, "UID").text, "urn:uuid:00000000-0000-4000-8000-000000000001")
        self.assertEqual(base64.b64decode(first(actual, "PHOTO").value), b"\xff\xd8\xff\xd9")
        self.assertIn(b"X-NOTE:Keep original\r\nNOTE:Unmodified\\ntext\r\n", output.payload)
        self.assertIn("FN-ALIAS", {prop.name for prop in before.snapshot.records[0].card.properties})
        self.assertEqual(self.state(), before)
        self.assertEqual(self.archive.read_bytes(), self.sealed)

    def test_simulated_legacy_google_and_android_exports_preserve_values(self):
        active = self.load(LEGACY + ANDROID, destination="google")
        for destination in ("google", "android"):
            with self.subTest(destination=destination):
                result = self.approve(self.request(active, options(destination, "vcf3")))
                converted, other = cards(result.payload)
                self.assertEqual([converted.version, other.version], ["3.0", "3.0"])
                self.assertEqual(first(converted, "FN").text, "André Sample")
                self.assertEqual(first(converted, "FN").parameters, ())
                self.assertEqual(first(converted, "TEL").parameters, (("TYPE", b"HOME,VOICE"),))
                self.assertEqual(first(converted, "PHOTO").value, b"/9j/2Q==")
                self.assertTrue(result.payload.endswith(ANDROID))
        generic = self.approve(self.request(active, options("generic", "vcf-original")))
        self.assertEqual(generic.payload, LEGACY + ANDROID)
        self.assertEqual(self.vault.original(self.session)[1], LEGACY + ANDROID)

    def test_custom_and_linked_properties_travel_as_units_or_are_explicitly_excluded(self):
        active = self.load(APPLE, source="icloud", destination="android")
        keep = self.approve(self.request(active, options("android", "vcf3")))
        self.assertEqual(keep.payload, APPLE)
        request = self.request(active, options("android", "vcf3", True))
        report = self.workspace.export_preview(request, report=True)
        excluded = {row["field"] for row in report["findings"] if row["level"] == "exclude"}
        self.assertEqual(excluded, {"TEL", "X-ABLABEL", "X-CUSTOM"})
        stripped = self.approve(request).payload
        self.assertNotIn(b"item1", stripped)
        self.assertIn(b"X-SYNTHETIC:Preserve this value", stripped)
        self.assertIn(b"UID:synthetic-apple", stripped)
        self.assertEqual(self.vault.original(self.session)[1], APPLE)

    def test_outlook_variants_and_csv_mapping_preserve_utf8_phones_addresses_and_notes(self):
        active = self.load(OUTLOOK + ANDROID, destination="outlook-new")
        for destination in ("outlook-new", "outlook-web"):
            with self.subTest(destination=destination), self.assertRaisesRegex(storage.StorageError, "does not support"):
                self.workspace.export_preview(self.request(active, options(destination, "vcf3")))
        for destination in ("outlook-mac", "outlook"):
            with self.subTest(destination=destination), self.assertRaisesRegex(storage.StorageError, "does not support"):
                self.workspace.export_preview(self.request(active, options(destination, "csv-outlook")))
        classic = self.request(active, options("outlook-classic", "vcf3"))
        self.assertIsNone(self.workspace.export_preview(classic)["token"])
        individual = self.request(active, options("outlook-classic", "vcf3"), [self.state().snapshot.records[1].id])
        self.assertEqual(self.approve(individual).payload, ANDROID)
        first_request = self.request(active, options("outlook-web", "csv-outlook"))
        self.assertIsNone(self.workspace.export_preview(first_request)["token"])
        first_request["options"]["exclude"] = True
        report = self.workspace.export_preview(first_request, report=True)
        self.assertTrue({"PHOTO", "UID", "X-LOCAL", "EMAIL", "TEL"} <= {item["field"] for item in report["findings"] if item["level"] == "exclude"})
        output = self.approve(first_request)
        self.assertTrue(output.payload.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(len(output.contact_ids), 2)
        actual = list(csv.DictReader(StringIO(output.payload.decode("utf-8-sig"))))
        self.assertEqual(actual[0]["First Name"], "Élise")
        self.assertEqual(actual[0]["Company"], "Synthetic Lab")
        self.assertEqual(actual[0]["Department"], "Research")
        self.assertEqual(actual[0]["Home Postal Code"], "00501")
        self.assertEqual(actual[0]["Home Phone 2"], "02000000123")
        self.assertEqual(actual[0]["Mobile Phone"], "+12025550102 ext. 004")
        self.assertEqual(actual[0]["E-mail 3 Address"], "third@example.invalid")
        self.assertEqual(actual[0]["Notes"], "Line 1\nLine 2")
        self.assertNotIn(b"fourth@example.invalid", output.payload)
        self.assertEqual(actual[1]["Last Name"], "Example")
        with self.assertRaisesRegex(storage.StorageError, "ending in .csv"):
            self.approve({**first_request, "filename": "wrong.vcf"})
        self.assertEqual(self.vault.original(self.session)[1], self.data)

    def test_formula_like_cells_never_enter_outlook_csv(self):
        active = self.load(vcard("Example;Avery;;;", "Avery Example", "NOTE: \u200b\t＝1+1", "TEL;TYPE=HOME:+12025550101"))
        request = self.request(active, options("outlook-new", "csv-outlook"))
        self.assertIsNone(self.workspace.export_preview(request)["token"])
        request["options"]["exclude"] = True
        preview = self.workspace.export_preview(request)
        self.assertIn("outlook-unsafe-cell", {item["code"] for item in preview["findings"]})
        output = self.approve(request)
        self.assertNotIn("＝1+1".encode(), output.payload)
        self.assertIn(b"+12025550101", output.payload)
        self.assertIn("＝1+1".encode(), self.vault.original(self.session)[1])

    def test_ranked_preference_requires_approval_without_losing_the_phone_value(self):
        payload = vcard("Example;Morgan;;;", "Morgan Example", "TEL;VALUE=uri;PREF=2;TYPE=HOME:tel:+12025550101;ext=007", version="4.0")
        active = self.load(payload)
        request = self.request(active, options("icloud", "vcf3"))
        self.assertIsNone(self.workspace.export_preview(request)["token"])
        request["options"]["exclude"] = True
        report = self.workspace.export_preview(request, report=True)
        self.assertEqual([item["code"] for item in report["findings"] if item["level"] == "exclude"], ["vcard3-ranked-preference"])
        actual, = cards(self.approve(request).payload)
        self.assertEqual(first(actual, "TEL").text, "+12025550101 ext. 007")
        self.assertEqual(first(actual, "TEL").parameters, (("TYPE", b"HOME"),))
        self.assertEqual(self.vault.original(active["id"])[1], payload)

    def test_duplicate_uids_groups_and_integrity_cannot_be_acknowledged_away(self):
        group = vcard(None, "Synthetic group", "KIND:group", "MEMBER:urn:uuid:synthetic", version="4.0")
        active = self.load(ANDROID + ANDROID + group)
        request = self.request(active, options("icloud", "vcf3", True))
        preview = self.workspace.export_preview(request)
        self.assertIsNone(preview["token"])
        self.assertTrue({"group-record", "destination-duplicate-uid"} <= {item["code"] for item in preview["findings"]})
        one = self.request(active, options("icloud", "vcf3"), [self.state().snapshot.records[0].id])
        self.assertEqual(self.approve(one).payload, ANDROID)
        self.workspace.close(self.session)
        active = self.load(V4 + b"BEGIN:VCARD\r\nFN:Broken synthetic object\r\nEND:VCARD\r\n")
        for destination, format_ in (("icloud", "vcf3"), ("outlook-web", "csv-outlook"), ("generic", "vcf-original")):
            request = self.request(active, options(destination, format_, format_ != "vcf-original"))
            with self.subTest(destination=destination), self.assertRaisesRegex(storage.StorageError, "integrity issues"):
                self.workspace.export_preview(request)
        self.assertEqual(self.vault.original(self.session)[1], self.data)

    def test_plan_tokens_bind_scope_policy_destination_and_session_preference_revision(self):
        active = self.load(APPLE + ANDROID, intent="combined")
        first_id, second_id = (record.id for record in self.state().snapshot.records)
        request = self.request(active, options("icloud", "vcf3"), [first_id])
        token = self.workspace.export_preview(request)["token"]
        self.assertIsNotNone(token)
        decisions = self.state().decisions
        for changes in ({"selected": [second_id]}, {"options": options("android", "vcf3")},
                        {"options": options("icloud", "vcf3", True)}):
            with self.subTest(changes=changes), self.assertRaisesRegex(WorkspaceError, "Review the current destination"):
                self.workspace.export({**request, **changes, "token": token})
        with self.assertRaisesRegex(WorkspaceError, "nonempty"):
            self.workspace.export_preview({**request, "selected": []})
        self.workspace.configure_session({**binding(active), "overrides": {"phone_format": "e164"}})
        with self.assertRaisesRegex(storage.StorageError, "session changed"):
            self.workspace.export({**request, "token": token})
        self.assertEqual(self.state().decisions, decisions)
        with self.assertRaisesRegex(WorkspaceError, "destination compatibility"):
            self.workspace.export({key: value for key, value in request.items() if key != "options"})
        self.assertEqual(self.archive.read_bytes(), self.sealed)

    def test_migration_only_does_not_scan_or_apply_cleanup(self):
        from contact_manager import preferences

        with patch.object(preferences, "engine", side_effect=AssertionError("Optional cleanup was called")):
            active = self.load(V4, destination="google")
            self.assertTrue(active["migrationOnly"])
            self.assertEqual(active["review"]["pending"], 0)
            result = self.approve(self.request(active, options("google", "vcf3", True)))
        self.assertIn(b"EMAIL:elise@EXAMPLE.INVALID\r\n", result.payload)
        self.assertFalse(self.state().modified)
        self.assertFalse(self.state().undo_available)

    def test_independent_reimport_rejects_changed_output_values_or_counts(self):
        active = self.load(OUTLOOK)
        request = self.request(active, options("outlook-web", "csv-outlook", True))
        write = outlook_csv.render
        with patch.object(outlook_csv, "render", side_effect=lambda rows: write(rows).replace(b"00501", b"00000")):
            with self.assertRaisesRegex(vcf.VcfError, "independent-reimport"):
                self.approve(request)
        with patch.object(outlook_csv, "render", side_effect=lambda rows: write(rows + rows)):
            with self.assertRaisesRegex(vcf.VcfError, "independent-reimport"):
                self.approve(request)
        self.assertEqual(self.archive.read_bytes(), self.sealed)


class MigrationHttpTests(unittest.TestCase):
    def test_authenticated_preview_and_failed_verification_never_publish_an_attachment(self):
        with tempfile.TemporaryDirectory() as directory:
            vault = storage.Vault.initialize(Path(directory) / "vault", confirm_key=lambda _: None)
            with LocalServer(0, FRONTEND, vault) as server:
                active = server.workspace.import_bytes("synthetic.vcf", V4, storage.ImportSetup("Synthetic", "unknown", "icloud", "migration"))
                thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
                thread.start()
                try:
                    def request(path, data, authenticated=True):
                        headers = {"X-Contact-Session": server.session, "Origin": server.origin, "Content-Type": "application/json"}
                        if authenticated:
                            headers["X-Contact-CSRF"] = server.csrf
                        with closing(HTTPConnection(*server.server_address, timeout=8)) as conn:
                            conn.request("POST", path, body=json.dumps(data), headers=headers)
                            response = conn.getresponse()
                            return response.status, response.headers, response.read()

                    data = {**binding(active), "scope": "all", "selected": None, "filename": "out.vcf",
                            "options": options("icloud", "vcf3", True)}
                    self.assertEqual(request("/api/session/export/preview", data, False)[0], 403)
                    self.assertEqual(request("/api/session/export/report", data, False)[0], 403)
                    self.assertEqual(request("/api/session/export", data, False)[0], 403)
                    status, _, body = request("/api/session/export/preview", data)
                    self.assertEqual(status, 200)
                    approved = {**data, "token": json.loads(body)["token"], "approveTransforms": True,
                                "approveExclusions": True, "acknowledgeWarnings": True}
                    with patch.object(modified_export, "verify", side_effect=vcf.VcfError("synthetic independent failure")):
                        status, headers, body = request("/api/session/export", approved)
                    self.assertEqual(status, 409)
                    self.assertIsNone(headers.get("Content-Disposition"))
                    self.assertIn(b"verification failed", body)
                    status, headers, body = request("/api/session/export/report", data)
                    self.assertEqual(status, 200)
                    self.assertIn("contact-compatibility-report.json", headers["Content-Disposition"])
                    self.assertEqual(json.loads(body)["rule"], "R155")
                    self.assertEqual(vault.original(active["id"])[1], V4)
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == "__main__":
    unittest.main()
