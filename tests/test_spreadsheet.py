"""Synthetic spreadsheet, reconciliation, persistence and boundary regressions."""

import csv
import json
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import load_workbook

from contact_manager import contact_links, history, merge_actions, review, spreadsheet, spreadsheet_io, storage, working
from contact_manager.server import FRONTEND, LocalServer
from contact_manager.workspace import Workspace, WorkspaceError
from test_name_rules import vcard


FIRST = vcard("Sample;Élise;;;", "Élise Sample", "TEL;TYPE=HOME:0015550100", "TEL;TYPE=WORK:+1 202 555 0101",
              "EMAIL:elise@EXAMPLE.INVALID", "ADR:;Apt 2;1 Example Path;Example;MA;00501;US",
              "ORG:Synthetic Lab;Research", "NOTE:=1+1", "item1.EMAIL;TYPE=WORK:linked@example.invalid",
              "item1.X-ABLABEL:Dispatch", "X-SAMPLE:Preserve,exactly", "UID:synthetic-provider",
              "PHOTO;ENCODING=b;TYPE=JPEG:/9j/2Q==")
SECOND = vcard("Example;Morgan;;;", "Morgan Example", "NOTE:Reference example", "UID:synthetic-other")


def book(data):
    return load_workbook(BytesIO(data))


def save(workbook):
    result = BytesIO()
    workbook.save(result)
    return result.getvalue()


def cell(sheet, header, row=2):
    column = next(item.column for item in sheet[1] if item.value == header)
    return sheet.cell(row, column)


def changed_zip(data, transform, *, extra=None):
    output = BytesIO()
    with ZipFile(BytesIO(data)) as source, ZipFile(output, "w", ZIP_DEFLATED) as result:
        for part in source.infolist():
            result.writestr(part.filename, transform(part.filename, source.read(part)))
        if extra:
            result.writestr(*extra)
    return output.getvalue()


class SpreadsheetTransactions(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = storage.Vault.initialize(directory / "vault", confirm_key=lambda _: None)
        self.workspace = Workspace(self.vault)

    def open(self, source=FIRST + SECOND, intent="cleanup"):
        snapshot = self.vault.import_bytes("synthetic.vcf", source,
                                           setup=storage.ImportSetup("Synthetic", "generic", "generic", intent))
        active = self.workspace.open(snapshot.id)
        self.session = active["id"]
        self.data = source
        self.original = self.state().original
        self.archive = self.vault._archive_path(self.session)
        self.encrypted_original = self.archive.read_bytes()
        return active

    def state(self):
        return working.read(self.vault, self.session)

    def download(self, active=None, **options):
        active = active or self.workspace.public()
        return self.workspace.spreadsheet_download({"session": self.session, "basis": active["basis"],
                                                   "epoch": active["epoch"], "format": "xlsx", **options})[2]

    def preview(self, data):
        return self.workspace.spreadsheet_import({"session": self.session}, data, apply=False)

    def apply(self, data, preview=None, **options):
        return self.workspace.spreadsheet_import({"session": self.session, "confirmed": True,
                                                "token": (preview or self.preview(data))["token"], **options}, data, apply=True)

    def edit_book(self, data=None):
        workbook = book(data or self.download())
        return workbook, workbook["Contacts"]

    def test_round_trip_reordered_missing_cleared_and_deleted_with_undo_and_vcf_validation(self):
        active = self.open()
        first, second = self.original.records
        reject = next(item.row for item in review.candidates(self.state()).values()
                      if item.row["rule"] == "R027" and item.row["contact"] == first.id)
        self.workspace.decide({"session": self.session, "basis": active["basis"], "epoch": active["epoch"],
                               "ids": [reject["id"]], "status": "rejected", "revisions": {first.id: 0}})
        before = self.state()
        workbook, sheet = self.edit_book()
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertTrue(sheet.tables and sheet.protection.sheet)
        self.assertTrue(cell(sheet, "Contact ID").protection.locked)
        self.assertTrue(sheet.column_dimensions["B"].hidden)
        self.assertEqual(cell(sheet, "Address Postal Code").value, "00501")
        self.assertEqual(cell(sheet, "Phone").value, "0015550100")
        self.assertEqual(cell(sheet, "Notes").data_type, "s")
        self.assertEqual(cell(sheet, "Notes").value, "=1+1")
        self.assertIn("R027", cell(sheet, "Email").comment.text)
        self.assertIn("PHOTO", cell(sheet, "Protected properties").value)
        self.assertIn("Instructions", workbook.sheetnames)
        self.assertEqual(self.preview(save(workbook))["rows"], [])

        cell(sheet, "Notes").value = ""
        cell(sheet, "Display Name").value = "Élise Synthetic"
        cell(sheet, "Phone 2 Label").value = "Night-Desk"
        cell(sheet, "Address City").value = "Example Borough"
        sheet.delete_cols(cell(sheet, "Organization").column)
        # Reorder existing rows and interchange two columns including their recognized headers.
        for row in (1, 2, 3):
            a, b = sheet.cell(row, 3), sheet.cell(row, 7)
            a.value, b.value = b.value, a.value
            a.data_type = b.data_type = "s"
        for column in range(1, sheet.max_column + 1):
            a, b = sheet.cell(2, column), sheet.cell(3, column)
            a.value, b.value = b.value, a.value
            a.data_type = b.data_type = "s"
        sheet.delete_rows(2)
        cell(sheet, "Row action", 3).value = "Add"
        cell(sheet, "First Name", 3).value = "Zoë"
        cell(sheet, "Phone", 3).value = "001234"
        data = save(workbook)
        preview = self.preview(data)
        self.assertEqual((preview["edited"], preview["cleared"], preview["deleted"], preview["added"]), (1, 1, 1, 1))
        self.assertEqual(preview["missing"], ["Organization"])
        self.assertEqual(preview["rows"][-1]["id"], second.id)
        self.assertEqual(self.state(), before)
        with self.assertRaisesRegex(WorkspaceError, "preview"):
            self.apply(data, preview, confirmed=False)
        updated = self.apply(data, preview)
        state = self.state()
        self.assertEqual(state.epoch, updated["epoch"])
        actual = state.snapshot.records[0]
        self.assertEqual(actual.id, first.id)
        self.assertIn(second.id, state.removed)
        new = state.snapshot.records[1]
        self.assertNotIn(new.id, {first.id, second.id})
        self.assertEqual(updated["review"]["rejected"], 1)
        self.assertGreater(updated["review"]["pending"], 0)
        for prop in first.card.properties:
            if working._protected(prop) or prop.name == "ORG":
                self.assertIn(prop, actual.card.properties)
        self.assertIn(("TYPE", b"Night-Desk"), next(prop for prop in actual.card.properties if prop.text == "+1 202 555 0101").parameters)
        self.assertEqual(self.vault.sessions()[0].contacts, 2)
        exported = self.vault.export(self.session, selected=None, expected_epoch=state.epoch)
        self.assertEqual(exported.contact_ids, (first.id, new.id))
        for line in (b"PHOTO;ENCODING=b;TYPE=JPEG:/9j/2Q==\r\n", b"item1.X-ABLABEL:Dispatch\r\n",
                     b"X-SAMPLE:Preserve,exactly\r\n", b"ORG:Synthetic Lab;Research\r\n", b"TEL:001234\r\n"):
            self.assertIn(line, exported.payload)
        self.assertNotIn(b"Morgan Example", exported.payload)
        event = history.event(self.vault, self.session, {"id": str(state.epoch)})
        events = {row["contact"]: row for row in event["contacts"]}
        self.assertEqual(events[second.id]["after"], [])
        self.assertEqual(events[new.id]["before"], [])
        self.workspace.close(self.session)
        self.workspace.open(self.session)
        self.assertEqual(state, self.state())
        restored = working.undo(self.vault, self.session, self.original.sha256, state.epoch)
        self.assertEqual(restored.snapshot, before.snapshot)
        self.assertEqual(restored.decisions, before.decisions)
        self.assertIn(new.id, restored.removed)
        self.assertFalse(restored.modified)
        self.assertEqual(self.vault.original(self.session)[1], self.data)
        self.assertEqual(self.archive.read_bytes(), self.encrypted_original)

    def test_stale_or_changed_file_rejected_and_selected_missing_row_has_limited_scope(self):
        active = self.open()
        first, second = self.original.records
        workbook, sheet = self.edit_book(self.download(selected=[first.id]))
        cell(sheet, "First Name").value = "Elise"
        data = save(workbook)
        preview = self.preview(data)
        cell(sheet, "First Name").value = "Other"
        with self.assertRaisesRegex(WorkspaceError, "workbook or session changed"):
            self.apply(save(workbook), preview)
        self.apply(data, preview)
        with self.assertRaisesRegex(storage.StorageError, "stale"):
            self.preview(data)
        with self.assertRaisesRegex(WorkspaceError, "workspace changed|workbook or session changed"):
            self.apply(data, preview)
        workbook, sheet = self.edit_book(self.download(selected=[first.id]))
        sheet.delete_rows(2)
        data = save(workbook)
        self.assertEqual(self.preview(data)["deleted"], 1)
        self.apply(data)
        self.assertEqual([record.id for record in self.state().snapshot.records], [second.id])
        with self.assertRaisesRegex(storage.StorageError, "nonempty"):
            self.download(selected=[])
        with self.assertRaisesRegex(WorkspaceError, "session changed"):
            self.download(active)

    def test_invalid_and_missing_id_protected_field_and_header_validation(self):
        self.open()
        original = self.download()
        for header, value, diagnostic in (
            ("Contact ID", self.original.records[1].id, "invalid contact identity"),
            ("Row proof", "invalid", "invalid contact identity"),
            ("Email 2", "injected@example.invalid", "protected cell"),
            ("vCard version", "4.0", "protected version"),
            ("Phone", 15550100, "non-text value"),
            ("Notes", "=1+1", "unsupported formula"),
        ):
            with self.subTest(header=header):
                workbook, sheet = self.edit_book(original)
                cell(sheet, header).value = value
                with self.assertRaisesRegex(storage.StorageError, diagnostic):
                    self.preview(save(workbook))
        workbook, sheet = self.edit_book(original)
        cell(sheet, "Contact ID").value = None
        self.assertEqual(self.preview(save(workbook))["recovered"], 1)
        cell(sheet, "Row proof").value = None
        with self.assertRaisesRegex(storage.StorageError, "no contact ID"):
            self.preview(save(workbook))
        workbook, sheet = self.edit_book(original)
        cell(sheet, "Phone", 1).value = "Unmapped phone"
        with self.assertRaisesRegex(storage.StorageError, "unrecognized header"):
            self.preview(save(workbook))
        workbook, sheet = self.edit_book(original)
        for index in range(1, sheet.max_column + 1):
            source = sheet.cell(2, index)
            target = sheet.cell(3, index)
            target.value = source.value
            target.data_type = source.data_type
        with self.assertRaisesRegex(storage.StorageError, "duplicates a contact identity"):
            self.preview(save(workbook))
        self.assertFalse(self.state().modified)

    def test_transaction_rollback_and_restore_spreadsheet_membership(self):
        self.open()
        workbook, sheet = self.edit_book()
        sheet.delete_rows(3)
        cell(sheet, "Row action", 3).value = "Add"
        cell(sheet, "Organization", 3).value = "Synthetic New Lab"
        data = save(workbook)
        preview = self.preview(data)
        initial = self.state()
        working.transact(self.vault, self.session, self.original.sha256, initial.epoch, "manual", lambda _: working.Update({}, {}, {}))
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("""CREATE TRIGGER fail_sheet_history BEFORE INSERT ON change_history
                BEGIN SELECT RAISE(ABORT, 'synthetic spreadsheet failure'); END""")
        with self.assertRaisesRegex(storage.StorageError, "encrypted database"):
            self.apply(data, preview)
        self.assertEqual(self.state(), initial)
        self.assertEqual(self.vault.sessions()[0].contacts, 2)
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM spreadsheet_membership").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT count(*) FROM records").fetchone(), (2,))
            conn.execute("DROP TRIGGER fail_sheet_history")
        self.apply(data, preview)
        updated = self.state()
        restored = working.transact(self.vault, self.session, self.original.sha256, updated.epoch, "restore_session",
                                    lambda current: working.restoration(current, None))
        self.assertEqual(restored.snapshot, self.original)
        self.assertFalse(restored.modified)
        undone = working.undo(self.vault, self.session, self.original.sha256, restored.epoch)
        self.assertEqual(undone.snapshot, updated.snapshot)

    def test_merge_dependencies_include_spreadsheet_added_contact(self):
        self.open(vcard("Example;Morgan;;;", "Morgan Example", "EMAIL:morgan@example.invalid"))
        first = self.original.records[0].id
        workbook, sheet = self.edit_book()
        cell(sheet, "Row action", 3).value = "Add"
        cell(sheet, "First Name", 3).value = "Morgan"
        cell(sheet, "Last Name", 3).value = "Example"
        cell(sheet, "Email", 3).value = "morgan@example.invalid"
        self.apply(save(workbook))
        state = self.state()
        source = state.snapshot.records[1].id
        pair, = merge_actions.analyze(state).pairs
        preview = merge_actions.preview(state, pair, first, {})
        self.workspace.merge({"session": self.session, "basis": self.original.sha256, "epoch": state.epoch, **preview,
                              "confirmed": True, "selections": {}})
        self.assertEqual(self.state().merged, {source: first})
        workbook, sheet = self.edit_book()
        sheet.delete_rows(2)
        with self.assertRaisesRegex(storage.StorageError, "surviving merge"):
            self.preview(save(workbook))
        self.assertEqual(self.vault.export(self.session, selected=None).contact_ids, (first,))

    def test_workbook_deletion_checks_apple_membership_outside_selected_scope_and_on_apply(self):
        member = vcard("North;Avery;;;", "Avery North", "UID:synthetic-member")
        group = vcard("Group;Synthetic;;;", "Synthetic group", "X-ADDRESSBOOKSERVER-KIND:group",
                      "X-ADDRESSBOOKSERVER-MEMBER:urn:uuid:synthetic-member")
        self.open(member + group + SECOND)
        member_id, _, independent_id = (record.id for record in self.original.records)
        saved = self.state()
        workbook = book(self.download(selected=[member_id]))
        workbook["Contacts"].delete_rows(2)
        selected = save(workbook)
        with self.assertRaisesRegex(storage.StorageError, "references a contact"):
            self.preview(selected)
        # A previously approved preview cannot bypass validation in the write transaction.
        with patch.object(contact_links, "check_deletions"):
            prior = self.preview(selected)
        with self.assertRaisesRegex(storage.StorageError, "references a contact"):
            self.apply(selected, prior)
        self.assertEqual(self.state(), saved)

        workbook, sheet = self.edit_book()
        for row in range(sheet.max_row, 1, -1):
            if cell(sheet, "Contact ID", row).value != independent_id:
                sheet.delete_rows(row)
        jointly_removed = save(workbook)
        preview = self.preview(jointly_removed)
        self.assertEqual(preview["deleted"], 2)
        self.apply(jointly_removed, preview)
        self.assertEqual(self.vault.export(self.session, selected=None).contact_ids, (independent_id,))
        changed = self.state()
        restored = working.undo(self.vault, self.session, self.original.sha256, changed.epoch)
        self.assertEqual(restored.snapshot, saved.snapshot)
        self.assertEqual(self.vault.export(self.session, selected=None).payload, member + group + SECOND)
        self.assertEqual(self.archive.read_bytes(), self.encrypted_original)

    def test_csv_uses_original_values_and_migration_only_rejects_reconciliation(self):
        active = self.open(intent="migration")
        workbook, sheet = self.edit_book()
        self.assertIsNone(cell(sheet, "Email").comment)
        with self.assertRaisesRegex(storage.StorageError, "Migration-only"):
            self.preview(save(workbook))
        with self.assertRaisesRegex(WorkspaceError, "Acknowledge"):
            self.download(format="csv")
        data = self.workspace.spreadsheet_download({"session": self.session, "epoch": active["epoch"],
            "basis": active["basis"], "format": "csv", "acknowledged": True})[2]
        rows = list(csv.DictReader(StringIO(data.decode("utf-8-sig"))))
        self.assertIn("=1+1", [row["Original value"] for row in rows])
        self.assertIn("elise@EXAMPLE.INVALID", [row["Original value"] for row in rows])
        self.assertIn("Élise Sample", [row["Original value"] for row in rows])

    def test_template_standalone_requires_approval_and_creates_verified_source(self):
        workbook = book(self.workspace.spreadsheet_template()[2])
        sheet = workbook["Contacts"]
        cell(sheet, "First Name").value = "Zoë"
        cell(sheet, "Last Name").value = "Example"
        cell(sheet, "Phone").value = "000123"
        data = save(workbook)
        result = self.workspace.spreadsheet_import({}, data, apply=False)
        self.assertTrue(result["standalone"])
        self.assertEqual(result["added"], 1)
        self.assertEqual(self.vault.sessions(), ())
        active = self.workspace.spreadsheet_import({"confirmed": True, "token": result["token"]}, data, apply=True)
        self.assertEqual(active["contacts"], 1)
        self.assertIn(b"TEL:000123\r\n", self.vault.original(active["id"])[1])
        self.assertEqual(self.vault.export(active["id"], selected=None).payload, self.vault.original(active["id"])[1])


class WorkbookBoundaries(unittest.TestCase):
    def test_bounded_archive_and_external_or_active_content_rejected(self):
        original = spreadsheet.workbook(bytes(32))
        copy = lambda _, data: data
        for extra in (("xl/vbaProject.bin", b"synthetic"), ("../xl/invalid.xml", b"<hello/>")):
            with self.subTest(extra=extra[0]), self.assertRaisesRegex(storage.StorageError, "Unsupported workbook contents"):
                spreadsheet_io.read(changed_zip(original, copy, extra=extra))
        with patch.object(spreadsheet_io, "MAX_PART", 256), self.assertRaisesRegex(storage.StorageError, "safety limits"):
            spreadsheet_io.read(original)
        rels = "<Relationships><Relationship TargetMode='External' Target='https://example.invalid'/></Relationships>"
        with self.assertRaisesRegex(storage.StorageError, "external workbook links"):
            spreadsheet_io.read(changed_zip(original, lambda part, data: rels.encode() if part == "_rels/.rels" else data))
        xml = b'<!DOCTYPE workbook><workbook/>'
        with self.assertRaisesRegex(storage.StorageError, "unsafe XML"):
            spreadsheet_io.read(changed_zip(original, lambda part, data: xml if part == "xl/workbook.xml" else data))

    def test_cached_text_read_without_evaluation_unsupported_formula_rejected(self):
        key = bytes(32)
        workbook = book(spreadsheet.workbook(key))
        cell(workbook["Contacts"], "Display Name").value = "=G2"
        data = save(workbook)
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

        def cache(part, value):
            if part != "xl/worksheets/sheet1.xml":
                return value
            root = ET.fromstring(value)
            for item in root.iter(ns + "c"):
                if (formula := item.find(ns + "f")) is not None:
                    self.assertEqual(formula.text, "G2")
                    item.set("t", "str")
                    item.find(ns + "v").text = "Synthetic cached result"
            return ET.tostring(root)

        with self.assertRaisesRegex(storage.StorageError, "no cached text"):
            spreadsheet.parse(data, key)
        parsed = spreadsheet.parse(changed_zip(data, cache), key)
        summary = spreadsheet.plan(parsed, key).summary()
        self.assertEqual(summary["cached"], 1)
        self.assertEqual(summary["rows"][0]["contact"], "Synthetic cached result")

    def test_excel_escaped_text_preserves_literal_markers_and_supplementary_characters(self):
        key = bytes(32)
        template = spreadsheet.workbook(key)
        workbook = book(template)
        cell(workbook["Contacts"], "Display Name").value = "_x005F_x0041_ _xD83C__xDF31_"
        parsed = spreadsheet.parse(save(workbook), key)
        self.assertEqual(spreadsheet.plan(parsed, key).summary()["rows"][0]["contact"], "_x0041_ 🌱")
        with tempfile.TemporaryDirectory() as directory:
            vault = storage.Vault.initialize(Path(directory) / "vault", confirm_key=lambda _: None)
            original = vault.import_bytes("synthetic.vcf", vcard("Example;Taylor;;;", "Taylor _x0041_ 🌱"))
            state = working.read(vault, original.id)
            emitted = spreadsheet.workbook(key, state)
            self.assertEqual(spreadsheet.plan(spreadsheet.parse(emitted, key), key, state).summary()["rows"], [])

    def test_workbook_posts_require_csrf_and_template_requires_auth(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        vault = storage.Vault.initialize(directory / "vault", confirm_key=lambda _: None)
        server = self.enterContext(LocalServer(0, FRONTEND, vault))
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(method, endpoint, headers=None, body=None):
            with closing(HTTPConnection(*server.server_address, timeout=7)) as conn:
                conn.request(method, "/api/spreadsheet/" + endpoint, body=body, headers=headers or {})
                response = conn.getresponse()
                return response.status, response.read()

        self.assertEqual(request("GET", "template")[0], 403)
        auth = {"X-Contact-Session": server.session}
        status, template = request("GET", "template", auth)
        self.assertEqual(status, 200)
        headers = {**auth, "Origin": server.origin, "Content-Type": "application/octet-stream",
                   "X-Contact-Spreadsheet": "{}"}
        for endpoint in ("preview", "apply"):
            self.assertEqual(request("POST", endpoint, headers, template)[0], 403)
            self.assertEqual(request("POST", endpoint, {**headers, "X-Contact-CSRF": server.csrf,
                                                        "Origin": "http://example.invalid"}, template)[0], 403)
        allowed = {**headers, "X-Contact-CSRF": server.csrf}
        status, body = request("POST", "preview", allowed, template)
        self.assertEqual(status, 200)
        self.assertIsNone(json.loads(body)["token"])
        self.assertEqual(request("POST", "apply", allowed, template)[0], 409)
        self.assertEqual(vault.sessions(), ())
