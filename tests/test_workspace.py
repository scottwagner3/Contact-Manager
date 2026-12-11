import json
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import quote, urlencode

from contact_manager import storage
from contact_manager.server import FRONTEND, LocalServer
from contact_manager.storage import Vault
from contact_manager.vcf import MAX_FILE_BYTES

from test_name_rules import vcard


class WorkspaceHTTPTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = Vault.initialize(directory / "vault", confirm_key=lambda _: None)
        self.server = self.enterContext(LocalServer(0, FRONTEND, self.vault))
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.auth = {"X-Contact-Session": self.server.session}
        self.mutation = {**self.auth, "Origin": self.server.origin, "Sec-Fetch-Site": "same-origin",
                         "X-Contact-CSRF": self.server.csrf}
        self.synthetic = (
            vcard("North;Avery;;;", "Avery North", "item1.TEL;TYPE=WORK:+1 306 555 0123",
                  "item1.X-ABLABEL:Dispatch", "TEL;TYPE=HOME:+1 306 555 0151",
                  "EMAIL:avery@example.invalid", "EMAIL:extra@example.invalid",
                  "ADR:;Unit 3;12 Example Way;Regina;SK;S4P 1A1;CA", "NOTE:Synthetic lookup keyword",
                  "X-SYNTHETIC:Keep extended data", "UID:synthetic-uid")
            + vcard(None, "Cedar Sample Ltd.", "KIND:org", "ORG:Cedar Sample Ltd.;Logistics", version="4.0")
        )

    def request(self, method, path, headers=None, body=None):
        with closing(HTTPConnection(*self.server.server_address, timeout=7)) as client:
            client.request(method, path, body=body, headers=headers or {})
            response = client.getresponse()
            return response.status, response.headers, response.read()

    def get(self, path, **params):
        if params:
            path += "?" + urlencode(params)
        status, _, data = self.request("GET", path, self.auth)
        return status, json.loads(data)

    def post(self, path, payload):
        status, _, data = self.request("POST", path, {**self.mutation, "Content-Type": "application/json"},
                                       json.dumps(payload).encode())
        return status, json.loads(data) if data.startswith(b"{") else data

    def upload(self, data=None, **changes):
        meta = {"filename": "synthetic.vcf", "name": "Synthetic contacts", "source": "icloud",
                "destination": "generic", "intent": "cleanup", **changes}
        headers = {**self.mutation, "Content-Type": "application/octet-stream",
                   "X-Contact-Import": quote(json.dumps(meta), safe="")}
        status, _, body = self.request("POST", "/api/import", headers, self.synthetic if data is None else data)
        return status, json.loads(body)

    def test_mutations_require_independent_csrf_authentication_and_origin(self):
        path = "/api/session/close"
        for overrides in (
            {"X-Contact-Session": "wrong"}, {"X-Contact-CSRF": self.server.session}, {"X-Contact-CSRF": "wrong"},
            {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
            {"Origin": "http://example.invalid"}, {"Origin": "null"}, {"Host": "example.invalid"},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.request("POST", path, {**self.mutation, **overrides})[0], 403)
        for header in ("Origin", "X-Contact-CSRF", "X-Contact-Session"):
            self.assertEqual(self.request("POST", path, {key: value for key, value in self.mutation.items()
                                                         if key != header})[0], 403)
        self.assertEqual(self.request("GET", "/api/workspace")[0], 403)
        self.assertEqual(self.vault.sessions(), ())
        self.assertEqual(self.vault.backup_ids(), ())

    def test_upload_rejects_invalid_framing_filename_and_oversize_without_writing(self):
        self.assertEqual(self.upload(filename="../not-allowed.vcf")[0], 409)
        self.assertEqual(self.upload(filename="synthetic.csv")[0], 409)
        self.assertEqual(self.upload(intent="lookup")[0], 409)
        meta = {"filename": "synthetic.vcf", "name": "Synthetic", "source": "generic",
                "destination": "generic", "intent": "cleanup"}
        headers = {**self.mutation, "Content-Type": "application/octet-stream",
                   "X-Contact-Import": quote(json.dumps(meta), safe="")}
        status, _, _ = self.request("POST", "/api/import", {**headers, "Content-Length": str(MAX_FILE_BYTES + 1)})
        self.assertEqual(status, 413)
        self.assertEqual(self.request("POST", "/api/import", {**headers, "Transfer-Encoding": "chunked"})[0], 400)
        self.assertEqual(self.vault.backup_ids(), ())

    def test_verified_import_reopen_search_sort_filter_and_exact_download(self):
        status, result = self.upload()
        self.assertEqual(status, 201)
        session = result["id"]
        self.assertEqual(result["contacts"], 2)
        self.assertEqual(result["setup"]["source"], "icloud")
        self.assertEqual(self.upload()[0], 409)
        self.assertEqual(self.get("/api/workspace")[1]["sessions"][0]["setup"]["destination"], "generic")
        for query in ("avery", "keyword", "EXAMPLE WAY", "avery@example.invalid", "+1 306", "Logistics"):
            with self.subTest(query=query):
                self.assertEqual(self.get("/api/contacts", session=session, search=query)[1]["total"], 1)
        listing = self.get("/api/contacts", session=session, direction="desc")[1]["contacts"]
        self.assertEqual([row["kind"] for row in listing], ["business", "person"])
        self.assertEqual(self.get("/api/contacts", session=session, filter="missing-phone")[1]["total"], 1)
        contact = listing[1]["id"]
        details = self.get("/api/contact", session=session, id=contact)[1]
        self.assertTrue(details["basis"])
        labels = [field["label"] for field in details["fields"] if field["name"] == "TEL"]
        self.assertEqual(labels, ["WORK, Dispatch", "HOME"])
        protected = next(field for field in details["fields"] if field["name"] == "X-SYNTHETIC")
        self.assertFalse(protected["editable"])
        self.assertEqual(protected["original"], "Keep extended data")
        status, headers, original = self.request("GET", f"/api/session/backup?session={session}", self.auth)
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(original, self.synthetic)
        self.assertEqual(self.post("/api/session/close", {"session": session})[0], 200)
        self.assertEqual(self.get("/api/contacts", session=session)[0], 409)
        self.assertEqual(self.post("/api/session/open", {"session": session})[1]["name"], "Synthetic contacts")

    def test_drafts_do_not_change_encrypted_catalog_backup_or_export(self):
        _, active = self.upload()
        session = active["id"]
        contact = self.get("/api/contacts", session=session)[1]["contacts"][0]["id"]
        details = self.get("/api/contact", session=session, id=contact)[1]
        files = (self.vault.catalog, self.vault._archive_path(session))
        before = tuple(path.read_bytes() for path in files)
        payload = {"session": session, "contact": contact, "basis": details["basis"], "edits": [
            {"name": "EMAIL", "index": None, "parts": ["invalid address"], "label": "Project"},
            {"name": "ADR", "index": None, "parts": ["", "Unit 8", "19 Sample St", "Regina", "SK", "S4P 1A1", "CA"],
             "label": None},
        ]}
        status, response = self.post("/api/contact/validate", payload)
        self.assertEqual(status, 200)
        self.assertEqual(response["state"], "staged")
        self.assertIn("R038", [warning["rule"] for warning in response["warnings"]])
        self.assertEqual(self.post("/api/contact/validate", {**payload, "basis": "stale"})[0], 409)
        uid = next(field for field in details["fields"] if field["name"] == "UID")
        bad_edit = {"index": uid["index"], "name": "UID", "parts": ["replacement"], "label": None}
        status, result = self.post("/api/contact/validate", {**payload, "edits": [bad_edit]})
        self.assertEqual(status, 422, result)
        linked = next(field for field in details["fields"] if field["group"] and field["name"] == "TEL")
        removal = {"index": linked["index"], "name": "TEL", "parts": None, "label": None}
        self.assertEqual(self.post("/api/contact/validate", {**payload, "edits": [removal]})[0], 422)
        self.assertEqual(self.get("/api/contact", session=session, id=contact)[1], details)
        self.assertEqual(tuple(path.read_bytes() for path in files), before)
        self.assertEqual(self.vault.export(session, selected=None, acknowledge_warnings=True).payload, self.synthetic)

    def test_quarantined_original_remains_downloadable_but_drafts_are_blocked(self):
        data = self.synthetic + b"BEGIN:VCARD\r\nVERSION:3.0\r\n"
        status, active = self.upload(data)
        self.assertEqual(status, 201)
        self.assertTrue(any(issue["blocking"] for issue in active["issues"]))
        session = active["id"]
        contact = self.get("/api/contacts", session=session)[1]["contacts"][0]["id"]
        status, _ = self.post("/api/contact/validate", {"session": session, "contact": contact,
                                                       "basis": active["basis"], "edits": []})
        self.assertEqual(status, 409)
        self.assertEqual(self.request("GET", f"/api/session/backup?session={session}", self.auth)[2], data)

    def test_migration_only_skips_optional_draft_analysis(self):
        _, active = self.upload(intent="migration")
        session = active["id"]
        contact = self.get("/api/contacts", session=session)[1]["contacts"][0]["id"]
        payload = {"session": session, "contact": contact, "basis": active["basis"],
                   "edits": [{"index": None, "name": "EMAIL", "parts": ["review later"], "label": None}]}
        self.assertEqual(self.post("/api/contact/validate", payload), (200, {"state": "staged", "warnings": []}))

    def _review_fixture(self, *, intent="combined", duplicate=False):
        first = ["EMAIL:avery@EXAMPLE.INVALID", "NOTE:Synthetic note   ", "UID:synthetic-a"]
        if duplicate:
            first.append("EMAIL:avery@example.invalid")
        data = vcard("North;Avery;;;", "Avery North", *first) + vcard(
            "South;Taylor;;;", "Taylor South", "EMAIL:taylor@EXAMPLE.INVALID", "UID:synthetic-b")
        status, session = self.upload(data, intent=intent)
        self.assertEqual(status, 201)
        return session, data

    def _action(self, session, rows, status, choice=None):
        return self.post("/api/review/decide", {
            "session": session["id"], "basis": session["basis"], "epoch": session["epoch"],
            "ids": [row["id"] for row in rows], "status": status, "choice": choice,
            "revisions": {row["contact"]: row["revision"] for row in rows},
        })

    def test_bulk_approval_persists_and_reanalyses_then_undoes_as_one_action(self):
        session, original = self._review_fixture()
        identifier = session["id"]
        archive = self.vault._archive_path(identifier)
        sealed = archive.read_bytes()
        rows = self.get("/api/review", session=identifier, category="Email", rule="R027")[1]["rows"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["eligible"] for row in rows))
        status, edited = self._action(session, rows, "accepted")
        self.assertEqual(status, 200, edited)
        self.assertTrue(edited["modified"])
        self.assertEqual(edited["review"]["accepted"], 2)
        self.assertEqual(self._action(session, rows, "accepted")[0], 409)
        self.assertEqual(self.get("/api/review", session=identifier, rule="R027")[1]["total"], 0)
        exported = self.vault.export(identifier, selected=None).payload
        self.assertIn(b"EMAIL:avery@example.invalid", exported)
        self.assertNotIn(b"EMAIL:avery@EXAMPLE.INVALID", exported)
        self.post("/api/session/close", {"session": identifier})
        reopened = self.post("/api/session/open", {"session": identifier})[1]
        self.assertEqual(reopened["epoch"], edited["epoch"])
        accepted = self.get("/api/review", session=identifier, status="accepted")[1]["rows"]
        self.assertEqual(len(accepted), 2)
        details = self.get("/api/contact", session=identifier, id=rows[0]["contact"])[1]
        self.assertEqual(details["revision"], 1)
        self.assertIn("avery@example.invalid", [field["original"] for field in details["fields"]])
        restored = self.post("/api/session/undo", {"session": identifier, "basis": session["basis"],
                                                   "epoch": reopened["epoch"]})[1]
        self.assertFalse(restored["modified"])
        self.assertEqual(restored["review"]["accepted"], 0)
        self.assertEqual(self.vault.export(identifier, selected=None).payload, original)
        self.assertEqual(archive.read_bytes(), sealed)

    def test_rejection_survives_unrelated_editor_save_and_skips_are_filterable(self):
        session, _ = self._review_fixture()
        identifier = session["id"]
        rows = self.get("/api/review", session=identifier, rule="R027")[1]["rows"]
        row = rows[0]
        status, session = self._action(session, [row], "rejected")
        self.assertEqual(status, 200)
        status, session = self._action(session, [rows[1]], "skipped")
        self.assertEqual(status, 200)
        self.assertEqual(self.get("/api/review", session=identifier, status="skipped")[1]["total"], 1)
        contact = self.get("/api/contact", session=identifier, id=row["contact"])[1]
        note = next(f for f in contact["fields"] if f["name"] == "NOTE")
        draft = {"session": identifier, "contact": row["contact"], "basis": contact["basis"],
                 "revision": contact["revision"], "edits": [
                     {"name": "NOTE", "index": note["index"], "parts": ["Edited synthetic note"], "label": None},
                 ]}
        token = self.post("/api/contact/validate", draft)[1]["token"]
        self.assertEqual(self.post("/api/contact/save", draft)[0], 409)
        self.assertEqual(self.post("/api/contact/save", {**draft, "token": token, "edits": []})[0], 409)
        self.assertEqual(self.post("/api/contact/save", {**draft, "token": token})[0], 200)
        self.assertEqual(self.post("/api/contact/save", {**draft, "token": token})[0], 409)
        self.assertEqual(self.get("/api/review", session=identifier, status="rejected")[1]["rows"][0]["id"], row["id"])
        after = self.get("/api/contact", session=identifier, id=row["contact"])[1]
        self.assertEqual(after["revision"], contact["revision"] + 1)
        self.assertIn("Edited synthetic note", [prop["original"] for prop in after["fields"]])

    def test_overlapping_suggestions_and_migration_do_not_apply(self):
        session, payload = self._review_fixture(duplicate=True)
        identifier = session["id"]
        rows = self.get("/api/review", session=identifier, rule="R027")[1]["rows"]
        held = next(row for row in rows if row["blockedBy"])
        self.assertFalse(held["eligible"])
        self.assertEqual(self._action(session, rows, "accepted")[0], 409)
        self.assertEqual(self.vault.export(identifier, selected=None).payload, payload)
        self.post("/api/session/close", {"session": identifier})
        migration, _ = self._review_fixture(intent="migration")
        identifier = migration["id"]
        self.assertEqual(self.get("/api/review", session=identifier)[1]["total"], 0)
        self.assertEqual(self.post("/api/session/undo", {"session": identifier, "basis": migration["basis"], "epoch": 0})[0], 409)
        for path in ("/api/contact/save", "/api/review/decide", "/api/session/undo"):
            self.assertEqual(self.request("POST", path, {**self.mutation, "X-Contact-CSRF": "wrong"})[0], 403)

    def test_note_extraction_needs_explicit_retention_choice(self):
        data = vcard("North;Avery;;;", "Avery North", "NOTE:Email: synthetic@example.invalid")
        status, session = self.upload(data)
        self.assertEqual(status, 201)
        row, = self.get("/api/review", session=session["id"], rule="R036")[1]["rows"]
        self.assertTrue(row["eligible"])
        self.assertEqual(self._action(session, [row], "accepted")[0], 409)
        self.assertEqual(self._action(session, [row], "accepted", "keep-note")[0], 200)
        card = self.get("/api/contact", session=session["id"], id=row["contact"])[1]
        self.assertEqual([(field["name"], field["original"]) for field in card["fields"][-2:]],
                         [("NOTE", "Email: synthetic@example.invalid"), ("EMAIL", "synthetic@example.invalid")])

    def test_recurring_approval_is_actionable_and_undo_restores_each_occurrence(self):
        session, original = self._review_fixture()
        identifier = session["id"]
        archive = self.vault._archive_path(identifier)
        encrypted_original = archive.read_bytes()

        def queue(rule, status, contact=None):
            filters = {"rule": rule, "status": status}
            if contact is not None:
                filters["contact"] = contact
            code, result = self.get("/api/review", session=identifier, **filters)
            self.assertEqual(code, 200, result)
            return result["rows"]

        def decide(active, finding, status):
            code, result = self._action(active, [finding], status)
            self.assertEqual(code, 200, result)
            return result

        def reopen():
            self.assertEqual(self.post("/api/session/close", {"session": identifier})[0], 200)
            code, active = self.post("/api/session/open", {"session": identifier})
            self.assertEqual(code, 200, active)
            return active

        first, other = queue("R027", "pending")
        contact = first["contact"]
        note, = queue("R123", "pending", contact)
        session = decide(session, note, "rejected")
        session = decide(session, other, "skipped")
        session = decide(session, first, "accepted")
        self.assertEqual(queue("R027", "pending", contact), [])

        code, details = self.get("/api/contact", session=identifier, id=contact)
        self.assertEqual(code, 200, details)
        email = next(field for field in details["fields"] if field["name"] == "EMAIL")
        self.assertEqual(email["original"], "avery@example.invalid")
        draft = {"session": identifier, "contact": contact, "basis": details["basis"], "revision": details["revision"],
                 "edits": [{"name": "EMAIL", "index": email["index"], "parts": ["avery@EXAMPLE.INVALID"], "label": None}]}
        code, staged = self.post("/api/contact/validate", draft)
        self.assertEqual(code, 200, staged)
        code, saved = self.post("/api/contact/save", {**draft, "token": staged["token"]})
        self.assertEqual(code, 200, saved)
        session = reopen()
        self.assertEqual(session["epoch"], saved["epoch"])
        recurring, = queue("R027", "pending", contact)
        self.assertEqual(recurring["id"], first["id"])
        self.assertEqual(recurring["revision"], 2)
        self.assertTrue(recurring["eligible"])
        accepted, = queue("R027", "accepted", contact)
        self.assertNotEqual(recurring["id"], accepted["id"])

        session = decide(session, recurring, "accepted")
        session = reopen()
        approvals = queue("R027", "accepted", contact)
        self.assertEqual({entry["revision"] for entry in approvals}, {0, 2})
        self.assertEqual(len({entry["id"] for entry in approvals}), 2)
        self.assertEqual(queue("R027", "pending", contact), [])

        with storage._database(self.vault.catalog, self.vault.key, "ro") as conn:
            history = [json.loads(data) for data, in conn.execute(
                "SELECT changes FROM change_history WHERE session_id = ? ORDER BY id", (identifier,))]
        self.assertEqual(len(history), 5)
        self.assertEqual(history[2]["cards"][contact], history[4]["cards"][contact])
        self.assertEqual(history[3]["cards"][contact], list(reversed(history[2]["cards"][contact])))
        self.assertEqual([next(iter(history[i]["decisions"].values()))[1]["status"] for i in (2, 4)],
                         ["accepted", "accepted"])

        for pending, approvals_count in ((1, 1), (0, 1), (1, 0)):
            with self.subTest(pending=pending, approvals=approvals_count):
                code, session = self.post("/api/session/undo", {
                    "session": identifier, "basis": session["basis"], "epoch": session["epoch"],
                })
                self.assertEqual(code, 200, session)
                self.assertEqual(len(queue("R027", "pending", contact)), pending)
                self.assertEqual(len(queue("R027", "accepted", contact)), approvals_count)
                self.assertEqual([row["id"] for row in queue("R123", "rejected", contact)], [note["id"]])
                self.assertEqual([row["id"] for row in queue("R027", "skipped")], [other["id"]])
        self.assertFalse(session["modified"])
        self.assertEqual(self.vault.export(identifier, selected=None).payload, original)
        self.assertEqual(archive.read_bytes(), encrypted_original)

    def test_undo_approval_restores_prior_skip_for_the_same_evidence(self):
        session, _ = self._review_fixture()
        identifier = session["id"]
        first, _ = self.get("/api/review", session=identifier, rule="R027")[1]["rows"]
        code, skipped = self._action(session, [first], "skipped")
        self.assertEqual(code, 200, skipped)
        finding, = self.get("/api/review", session=identifier, rule="R027", status="skipped")[1]["rows"]
        code, approved = self._action(skipped, [finding], "accepted")
        self.assertEqual(code, 200, approved)
        self.assertEqual(self.get("/api/review", session=identifier, status="skipped")[1]["total"], 0)
        code, undone = self.post("/api/session/undo", {
            "session": identifier, "basis": approved["basis"], "epoch": approved["epoch"],
        })
        self.assertEqual(code, 200, undone)
        restored, = self.get("/api/review", session=identifier, status="skipped")[1]["rows"]
        self.assertEqual(restored["id"], first["id"])
        self.assertEqual(restored["revision"], 2)
        self.assertTrue(restored["eligible"])
        self.assertEqual(self.get("/api/review", session=identifier, status="accepted")[1]["total"], 0)

    def test_verified_merge_restore_history_and_selected_export_routes(self):
        from unittest.mock import patch
        from contact_manager import modified_export, vcf

        data = vcard("North;Avery;;;", "Avery North", "EMAIL:avery@example.invalid", "BDAY:2000-02-28",
                     "NOTE:Synthetic original note") + vcard(
            "North;Avery;;;", "Avery North", "EMAIL:avery@example.invalid", "BDAY:--0229", "X-SAMPLE:Protected source")
        code, active = self.upload(data)
        self.assertEqual(code, 201)
        session = active["id"]

        def base(value):
            return {"session": value["id"], "basis": value["basis"], "epoch": value["epoch"]}

        for path in ("/api/merge/preview", "/api/merge/apply", "/api/session/restore", "/api/session/export"):
            self.assertEqual(self.request("POST", path, {**self.mutation, "X-Contact-CSRF": "wrong"})[0], 403)
        pair, = self.get("/api/duplicates", session=session)[1]["items"]
        a, b = (row["id"] for row in pair["contacts"])
        request = {**base(active), "fingerprint": pair["fingerprint"], "survivor": a, "selections": {}}
        code, preview = self.post("/api/merge/preview", request)
        self.assertEqual(code, 200, preview)
        self.assertFalse(preview["ready"])
        conflict, = preview["conflicts"]
        request["selections"] = {conflict["id"]: next(str(i) for i in conflict["fields"]
                                                      if preview["fields"][i]["value"] == "--0229")}
        code, preview = self.post("/api/merge/preview", request)
        self.assertEqual(code, 200, preview)
        self.assertTrue(preview["ready"])
        payload = {**request, "confirmed": True, "revisions": preview["revisions"]}
        code, merged = self.post("/api/merge/apply", payload)
        self.assertEqual(code, 200, merged)
        self.assertEqual(merged["contacts"], 1)
        self.assertEqual(self.post("/api/merge/apply", payload)[0], 409)
        self.assertEqual(self.get("/api/duplicates", session=session)[1]["total"], 0)
        self.assertEqual(self.get("/api/workspace")[1]["sessions"][0]["contacts"], 1)
        event, = self.get("/api/history", session=session, kind="merge", search="Protected source")[1]["events"]
        detail = self.get("/api/history/event", session=session, id=event["id"])[1]
        self.assertEqual(detail["detail"]["survivor"], a)
        self.assertEqual({row["contact"] for row in detail["contacts"]}, {a, b})

        def export(selected):
            details = {**base(merged), "scope": "selected", "selected": selected, "filename": "verified.vcf"}
            return self.request("POST", "/api/session/export", {**self.mutation, "Content-Type": "application/json"},
                                json.dumps(details).encode())

        self.assertEqual(export([b])[0], 409)
        code, headers, body = export([a])
        self.assertEqual(code, 200, body)
        self.assertEqual(headers["X-Contact-Count"], "1")
        self.assertIn(b"BDAY:--0229", body)
        self.assertIn(b"X-SAMPLE:Protected source", body)
        with patch.object(modified_export, "verify", side_effect=vcf.VcfError("synthetic comparison error")):
            code, failed_headers, failed_body = export([a])
        self.assertEqual(code, 409)
        self.assertNotIn("Content-Disposition", failed_headers)
        self.assertNotIn(b"BEGIN:VCARD", failed_body)

        restore = {**base(merged), "scope": "all"}
        self.assertEqual(self.post("/api/session/restore", restore)[0], 400)
        code, restored = self.post("/api/session/restore", {**restore, "confirmed": True})
        self.assertEqual(code, 200, restored)
        self.assertFalse(restored["modified"])
        self.assertEqual(self.vault.export(session, selected=None).payload, data)
        self.assertEqual(self.request("GET", f"/api/session/backup?session={session}", self.auth)[2], data)

    def test_restore_original_contact_is_reversible_after_explicit_confirmation(self):
        session, _ = self._review_fixture()
        identifier = session["id"]
        finding, = [item for item in self.get("/api/review", session=identifier, rule="R027")[1]["rows"]
                    if item["contactName"] == "Avery North"]
        code, edited = self._action(session, [finding], "accepted")
        self.assertEqual(code, 200)
        request = {"session": identifier, "basis": session["basis"], "epoch": edited["epoch"],
                   "scope": "contact", "contact": finding["contact"], "confirmed": True}
        code, restored = self.post("/api/session/restore", request)
        self.assertEqual(code, 200, restored)
        self.assertFalse(restored["modified"])
        code, undone = self.post("/api/session/undo", {
            "session": identifier, "basis": session["basis"], "epoch": restored["epoch"],
        })
        self.assertEqual(code, 200, undone)
        self.assertTrue(undone["modified"])
