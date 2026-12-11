import hashlib
import io
import json
import os
import secrets
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from contact_manager import __main__ as cli, keys, storage
from test_name_rules import vcard
from test_vcf_processing import FIXTURE, card


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = storage.Vault.initialize(self.directory / "vault", confirm_key=lambda _: None)
        self.key = self.vault.key
        self.source = self.directory / "synthetic.vcf"

    def import_data(self, data):
        self.source.write_bytes(data)
        return self.vault.import_file(self.source)

    def test_verified_original_and_exact_export_after_restart(self):
        data = b"\xef\xbb\xbf" + FIXTURE.read_bytes().replace(b"\n", b"\r\n")
        snapshot = self.import_data(data)
        reopened = storage.Vault(self.vault.directory, self.key)
        archive, original = reopened.original(snapshot.id)
        self.assertEqual(original, data)
        self.assertEqual(archive.sha256, hashlib.sha256(data).hexdigest())
        self.assertRegex(archive.backup_name, r"^synthetic-backup-\d{8}T\d{6}Z\.vcf$")
        self.assertEqual(reopened.inspect(snapshot.id), snapshot)
        with self.assertRaisesRegex(storage.StorageError, "compatibility warnings"):
            reopened.export(snapshot.id, selected=None)
        export = reopened.export(snapshot.id, selected=None, acknowledge_warnings=True)
        self.assertEqual(export.payload, data)
        self.assertEqual(export.sha256, archive.sha256)
        self.assertEqual(export.contact_ids, tuple(record.id for record in snapshot.records))

    def test_duplicate_provider_ids_never_define_internal_identity_and_selection(self):
        a = card(b"UID:duplicate", b"X-SYNTHETIC:one")
        b = card(b"UID:duplicate", b"X-SYNTHETIC:two")
        c = card(b"X-SYNTHETIC:three")
        snapshot = self.import_data(a + b + c)
        one, two, three = (record.id for record in snapshot.records)
        self.assertEqual(len({one, two, three}), 3)
        selected = self.vault.export(snapshot.id, selected=(three, one), acknowledge_warnings=True)
        self.assertEqual(selected.payload, a + c)
        self.assertEqual(selected.contact_ids, (one, three))
        independent = self.import_data(a + b + c)
        other = independent.records[0].id
        self.assertNotIn(other, {one, two, three})
        with self.assertRaisesRegex(storage.StorageError, "outside this import"):
            self.vault.export(snapshot.id, selected=(other,), acknowledge_warnings=True)

    def test_empty_selection_is_rejected_and_full_export_is_explicit(self):
        data = card(b"X-SYNTHETIC:one") + card(b"X-SYNTHETIC:two")
        snapshot = self.import_data(data)
        with self.assertRaisesRegex(storage.StorageError, "at least one contact"):
            self.vault.export(snapshot.id, selected=())
        self.assertEqual(self.vault.export(snapshot.id, selected=None).payload, data)

    def test_export_rejects_the_same_contact_with_alternate_uuid_spellings(self):
        snapshot = self.import_data(card(b"X-SYNTHETIC:one"))
        contact = snapshot.records[0].id
        with self.assertRaisesRegex(storage.StorageError, "each contact only once"):
            self.vault.export(snapshot.id, selected=(contact, "{" + contact + "}"))
        self.assertEqual(self.vault.export(snapshot.id, selected=(contact,)).contact_ids, (contact,))

    def test_cli_requires_a_single_explicit_export_scope(self):
        a, b = card(b"X-SYNTHETIC:one"), card(b"X-SYNTHETIC:two")
        snapshot = self.import_data(a + b)
        output = self.directory / "result.vcf"
        args = ["--vault", str(self.vault.directory), "--recovery", "export", snapshot.id, "--out", str(output)]
        contact = snapshot.records[1].id
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            for options in ([], ["--all", "--contact", contact]):
                with self.assertRaises(SystemExit) as error:
                    cli.main([*args, *options])
                self.assertEqual(error.exception.code, 2)
                self.assertFalse(output.exists())
            with patch.object(keys, "prompt_code", return_value=self.key):
                self.assertEqual(cli.main([*args, "--contact", contact]), 0)
        self.assertEqual(output.read_bytes(), b)

    def test_quarantined_input_can_be_recovered_but_never_exported(self):
        data = card(b"NOTE:\xff") + b"BEGIN:VCARD\r\nFN:Truncated"
        snapshot = self.import_data(data)
        self.assertTrue(snapshot.issues)
        self.assertEqual(self.vault.original(snapshot.id)[1], data)
        with self.assertRaisesRegex(storage.StorageError, "integrity issues"):
            self.vault.export(snapshot.id, selected=None, acknowledge_warnings=True)

    def test_verified_backup_survives_working_index_transaction_failure(self):
        data = card()
        self.source.write_bytes(data)
        real_index = self.vault._index

        def duplicate_records(session_id, report):
            return real_index(session_id, report) * 2

        with patch.object(self.vault, "_index", side_effect=duplicate_records):
            with self.assertRaises(storage.StorageError):
                self.vault.import_file(self.source)
        ids = self.vault.backup_ids()
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.vault.original(ids[0])[1], data)
        with storage._database(self.vault.catalog, self.key, "ro") as connection:
            self.assertEqual(connection.execute("SELECT * FROM imports").fetchall(), [])
            self.assertEqual(connection.execute("SELECT * FROM records").fetchall(), [])

    def test_failed_backup_verification_prevents_a_working_import(self):
        self.source.write_bytes(card())
        with patch.object(self.vault, "_read_archive", side_effect=storage.StorageError("verify failure")):
            with self.assertRaisesRegex(storage.StorageError, "verify failure"):
                self.vault.import_file(self.source)
        self.assertEqual(self.vault.backup_ids(), ())
        with storage._database(self.vault.catalog, self.key, "ro") as connection:
            self.assertEqual(connection.execute("SELECT * FROM imports").fetchall(), [])

    def test_disk_full_during_backup_and_export_does_not_publish_partial_file(self):
        self.source.write_bytes(card())
        with patch("contact_manager.storage._publish", side_effect=OSError(28, "full")):
            with self.assertRaises(OSError):
                self.vault.import_file(self.source)
            output = self.directory / "result.vcf"
            with self.assertRaises(storage.StorageError):
                storage.write_download(output, card())
        self.assertEqual(self.vault.backup_ids(), ())
        self.assertFalse(output.exists())
        self.assertFalse(list(self.directory.glob(".contact-export-*")))

    def test_backup_digest_mismatch_blocks_original_and_export(self):
        snapshot = self.import_data(card())
        with storage._database(self.vault._archive_path(snapshot.id), self.key, "rw") as connection, connection:
            connection.execute("UPDATE original SET payload = ?", (card(b"X-CUSTOM:changed"),))
        with self.assertRaisesRegex(storage.StorageError, "SHA-256"):
            self.vault.original(snapshot.id)
        with self.assertRaisesRegex(storage.StorageError, "SHA-256"):
            self.vault.export(snapshot.id, selected=None)

    def test_index_mismatch_blocks_export_and_backup_stays_available(self):
        snapshot = self.import_data(card())
        with storage._database(self.vault.catalog, self.key, "rw") as connection, connection:
            connection.execute("UPDATE records SET start = 5")
        with self.assertRaisesRegex(storage.StorageError, "index"):
            self.vault.export(snapshot.id, selected=None)
        self.assertEqual(self.vault.original(snapshot.id)[1], card())

    def test_archives_remain_readable_with_recovery_code_after_catalog_is_lost(self):
        snapshot = self.import_data(card())
        self.vault.catalog.unlink()
        with self.assertRaises(storage.StorageError):
            self.vault.verify_key()
        recovered = storage.Vault(self.vault.directory, keys.parse_code(self.key.hex()))
        self.assertEqual(recovered.backup_ids(), (snapshot.id,))
        self.assertEqual(recovered.original(snapshot.id)[1], card())
        self.assertFalse(self.vault.catalog.exists())

    def test_backup_is_ciphertext_and_wrong_key_never_overwrites_existing_vault(self):
        snapshot = self.import_data(card())
        archive = self.vault._archive_path(snapshot.id)
        self.assertFalse(archive.read_bytes().startswith(b"SQLite format 3\0"))
        self.assertNotIn(b"Synthetic Example", archive.read_bytes())
        with closing(sqlite3.connect(archive)) as plain, self.assertRaises(sqlite3.DatabaseError):
            plain.execute("SELECT payload FROM original").fetchone()
        wrong_key = storage.Vault(self.vault.directory, secrets.token_bytes(32))
        with self.assertRaises(storage.StorageError):
            wrong_key.original(snapshot.id)
        with self.assertRaises(storage.StorageError):
            storage.Vault.initialize(self.vault.directory, confirm_key=lambda _: self.fail("Existing vault"))
        self.assertEqual(self.vault.original(snapshot.id)[1], card())

    def test_cli_workflow_download_never_overwrites(self):
        self.source.write_bytes(card())
        output = self.directory / "result.vcf"
        arguments = ["--vault", str(self.vault.directory), "--recovery"]
        with patch("contact_manager.keys.prompt_code", return_value=self.key), redirect_stderr(io.StringIO()):
            with redirect_stdout(io.StringIO()) as summary:
                self.assertEqual(cli.main([*arguments, "import", str(self.source)]), 0)
            session = json.loads(summary.getvalue())["session"]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*arguments, "export", session, "--all", "--out", str(output)]), 0)
                self.assertEqual(cli.main([*arguments, "backup", session, "--out", str(output)]), 1)
        self.assertEqual(output.read_bytes(), card())

    def test_cleanup_scan_keeps_original_and_export_unchanged(self):
        data = vcard("NORTH;AVERY;;;", "AVERY NORTH", "NOTE:Synthetic untouched metadata", "UID:sample")
        snapshot = self.import_data(data)
        archive = self.vault._archive_path(snapshot.id)
        prior_files = (self.vault.catalog.read_bytes(), archive.read_bytes())
        args = ["--vault", str(self.vault.directory), "--recovery", "scan", snapshot.id]
        with patch.object(keys, "prompt_code", return_value=self.key):
            with redirect_stdout(io.StringIO()) as first:
                self.assertEqual(cli.main([*args, "--mode", "R001=P"]), 0)
            with redirect_stdout(io.StringIO()) as second:
                self.assertEqual(cli.main([*args, "--mode", "R001=P"]), 0)
            self.assertEqual(first.getvalue(), second.getvalue())
            self.assertNotIn("AVERY", first.getvalue())
            self.assertNotIn("untouched metadata", first.getvalue())
            header, *findings = [json.loads(line) for line in first.getvalue().splitlines()]
            self.assertEqual(header["sha256"], snapshot.sha256)
            self.assertEqual({item["mode"] for item in findings}, {"P"})
            self.assertEqual({item["rule"] for item in findings}, {"R001"})
            with redirect_stderr(io.StringIO()) as errors, redirect_stdout(io.StringIO()) as redirected:
                self.assertEqual(cli.main([*args, "--show-values"]), 1)
                self.assertIn("private terminal", errors.getvalue())
                self.assertFalse(redirected.getvalue())
            terminal = io.StringIO()
            with patch.object(terminal, "isatty", return_value=True), redirect_stdout(terminal):
                self.assertEqual(cli.main([*args, "--show-values"]), 0)
            self.assertIn('"after": "Avery North"', terminal.getvalue())
        self.assertEqual((self.vault.catalog.read_bytes(), archive.read_bytes()), prior_files)
        self.assertEqual(self.vault.original(snapshot.id)[1], data)
        self.assertEqual(self.vault.export(snapshot.id, selected=None).payload, data)

    def test_cleanup_scan_checks_quarantine_and_verified_digest(self):
        bad = self.import_data(vcard("North;Avery;;;", None))
        good = self.import_data(vcard("NORTH;AVERY;;;", "AVERY NORTH"))
        with storage._database(self.vault._archive_path(good.id), self.key, "rw") as connection, connection:
            connection.execute("UPDATE original SET digest = ?", ("0" * 64,))
        with patch.object(keys, "prompt_code", return_value=self.key):
            for snapshot, message in ((bad, "integrity issues"), (good, "SHA-256")):
                with self.subTest(message=message), redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
                    args = ["--vault", str(self.vault.directory), "--recovery", "scan", snapshot.id]
                    self.assertEqual(cli.main(args), 1)
                    self.assertIn(message, errors.getvalue())
                    self.assertFalse(output.getvalue())

    def test_combined_cleanup_scan_preserves_verified_files(self):
        data = vcard(
            "NORTH;AVERY;;;", "AVERY NORTH", "TEL;TYPE=HOME:306-555-0123",
            "EMAIL:Avery+Tag@EXAMPLE.INVALID", "ADR:;;12 Example St;Regina;SK;s4p1a1;CA",
            "EMAIL:synthetic@cedar-lantern-fixture.org", "NOTE:Website: https://example.org/synthetic",
            "PHOTO;ENCODING=b;TYPE=PNG:iVBORw0KGgo=", "item1.X-SYNTHETIC;TYPE=private:unchanged metadata",
        ) + vcard("South;Morgan;;;", "Morgan South", "TEL:+1 306 555 0123", "EMAIL:Avery+Tag@example.invalid",
                  "ORG:eCedar Labs Ltd.;Operations", "TITLE:Fabrication Lead", "BDAY:--0229")
        snapshot = self.import_data(data)
        original = self.vault._archive_path(snapshot.id)
        files = (self.vault.catalog, original)
        encrypted = tuple(path.read_bytes() for path in files)
        args = ["--vault", str(self.vault.directory), "--recovery", "scan", snapshot.id]
        with patch.object(keys, "prompt_code", return_value=self.key), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main([*args, "--phone-format", "e164"]), 0)
        text = output.getvalue()
        header, *findings = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(header["sha256"], snapshot.sha256)
        expected = {"R001", "R011", "R025", "R027", "R028", "R039", "R054", "R066", "R106", "R146"}
        self.assertTrue(expected <= {f["rule"] for f in findings})
        self.assertTrue(all(f["mode"] == "M" for f in findings if f["rule"] in {"R025", "R039"}))
        self.assertTrue(all(f["mode"] == "P" for f in findings if f["rule"] in {"R054", "R106", "R146"}))
        for raw in ("AVERY", "306-555-0123", "Avery+Tag", "12 Example", "cedar-lantern-fixture.org",
                    "https://example.org", "iVBORw0KGgo=", "unchanged metadata"):
            self.assertNotIn(raw, text)
        self.assertEqual(tuple(path.read_bytes() for path in files), encrypted)
        self.assertEqual(self.vault.original(snapshot.id)[1], data)
        self.assertEqual(self.vault.export(snapshot.id, selected=None).payload, data)


    def test_duplicate_scan_preserves_encrypted_files_and_independent_export(self):
        first = vcard("North;Avery;;;", "Avery North", "EMAIL:synthetic@example.invalid",
                      "BDAY:--0229", "NOTE:Synthetic original", "UID:synthetic-shared",
                      "URL:https://example.org", "URL:https://example.org", "X-SYNTHETIC:Keep this")
        second = vcard("North;Avery;;;", "Avery North", "EMAIL:synthetic@EXAMPLE.INVALID",
                       "BDAY:20000228", "NOTE:Synthetic additional", "UID:synthetic-shared",
                       "EMAIL:synthetic@example.invalid", "PHOTO;ENCODING=b;TYPE=PNG:iVBORw0KGgo=")
        data = first + second
        snapshot = self.import_data(data)
        files = (self.vault.catalog, self.vault._archive_path(snapshot.id))
        encrypted = tuple(path.read_bytes() for path in files)
        args = ["--vault", str(self.vault.directory), "--recovery", "scan", snapshot.id]
        with patch.object(keys, "prompt_code", return_value=self.key), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(args), 0)
        _, *findings = [json.loads(line) for line in output.getvalue().splitlines()]
        plan, = [finding for finding in findings if finding.get("other_contact")]
        self.assertEqual(plan["rules"], ["R086", "R094"])
        self.assertEqual(plan["mode"], "P")
        self.assertTrue(plan["has_proposal"])
        self.assertTrue(any(c["rule"] == "R097" and c["requires_resolution"] for c in plan["conflicts"]))
        self.assertEqual(sum(finding["rule"] == "R143" for finding in findings), 2)
        overlap, = [finding for finding in findings if finding["rule"] == "R027"]
        self.assertIn("R033", overlap["blocked_by"])
        self.assertEqual(overlap["mode"], "P")
        for value in ("synthetic@example.invalid", "Synthetic original", "Keep this", "iVBORw0KGgo="):
            self.assertNotIn(value, output.getvalue())
        self.assertEqual(tuple(path.read_bytes() for path in files), encrypted)
        self.assertEqual(self.vault.original(snapshot.id)[1], data)
        exported = self.vault.export(snapshot.id, selected=None, acknowledge_warnings=True)
        self.assertEqual(exported.payload, data)


class KeyTests(unittest.TestCase):
    def test_init_generates_key_and_requires_matching_confirmation(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "new-vault"
        generated = secrets.token_bytes(32)
        args = ["--vault", str(root), "--recovery", "init"]
        terminal = Terminal()
        stdout = io.StringIO()
        with (
            patch.object(keys.sys, "stdin", Terminal()),
            patch.object(storage.secrets, "token_bytes", return_value=generated) as generate,
            redirect_stderr(terminal),
            redirect_stdout(stdout),
        ):
            with patch.object(keys.getpass, "getpass", return_value="0" * 64):
                self.assertEqual(cli.main(args), 1)
                self.assertFalse(root.exists())
            generate.assert_called_once_with(32)
            generate.reset_mock()
            with patch.object(keys.getpass, "getpass", return_value=generated.hex()):
                self.assertEqual(cli.main(args), 0)
            generate.assert_called_once_with(32)
        self.assertIn(generated.hex(), terminal.getvalue())
        self.assertNotIn(generated.hex(), stdout.getvalue())
        storage.Vault(root, keys.parse_code(generated.hex())).verify_key()

    def test_recovery_code_requires_exact_hex_length(self):
        key = secrets.token_bytes(32)
        self.assertEqual(keys.parse_code(key.hex()), key)
        for invalid in (key.hex()[:-1], " " + key.hex(), "@" * 64):
            with self.assertRaises(keys.KeyError):
                keys.parse_code(invalid)

    def test_storage_gate_refuses_the_milestone_one_engine(self):
        from sqlcipher3 import dbapi2

        class PriorEngine:
            def execute(self, sql):
                return self

            def fetchone(self):
                return ("4.20.0 community",)

            def close(self):
                pass

        storage._engine.cache_clear()
        with patch.object(dbapi2, "connect", return_value=PriorEngine()):
            with self.assertRaisesRegex(storage.StorageError, "4.21.0"):
                storage._engine()

    def test_native_backend_persists_and_retrieves_key_when_available(self):
        if not keys.native_available():
            self.skipTest("macOS Keychain or Windows Credential Manager required")
        # Probe native API in CI only with an isolated macOS keychain set up by the workflow.
        if os.name != "nt" and not os.environ.get("CONTACT_MANAGER_TEST_KEYCHAIN"):
            self.skipTest("No isolated test Keychain was supplied")
        backend = keys._backend()
        path = Path(tempfile.gettempdir()) / str(secrets.token_hex(12))
        self.addCleanup(backend.delete_password, keys._SERVICE, keys._account(path))
        key = secrets.token_bytes(32)
        keys.enroll(path, key)
        self.assertEqual(keys.load(path), key)
