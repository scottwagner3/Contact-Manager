import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from contact_manager import storage, working

from test_name_rules import vcard


def changed(card, text, name="FN"):
    return replace(card, properties=tuple(
        replace(prop, value=text.encode(), text=text) if prop.name == name else prop for prop in card.properties))


class WorkingTransactions(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = storage.Vault.initialize(root / "vault", confirm_key=lambda _: None)
        self.payload = vcard("North;Avery;;;", "Avery North", "UID:s-am", "item1.X-SYNTHETIC;VALUE=text:A\\,B") + vcard(
            "South;Taylor;;;", "Taylor South", "UID:synthetic-t")
        self.original = self.vault.import_bytes("synthetic.vcf", self.payload)
        self.a, self.b = (record.id for record in self.original.records)

    def run_update(self, function, epoch=None):
        return working.transact(self.vault, self.original.id, self.original.sha256, epoch, "manual", function)

    def edit(self, text, revision):
        return self.run_update(lambda state: working.Update(
            {self.a: changed(state.snapshot.records[0].card, text)}, {}, {self.a: revision}))

    def test_edit_export_and_undo_preserve_ids_originals_and_history(self):
        archive = self.vault._archive_path(self.original.id)
        encrypted_backup = archive.read_bytes()
        first = self.edit("Avery Example Revision", 0)
        second = self.edit("Avery Second Revision", 1)
        self.assertEqual(second.revisions[self.a], 2)
        self.assertEqual(first.snapshot.records[0].id, self.a)
        self.assertEqual(first.snapshot.records[0].card.properties[-1],
                         self.original.records[0].card.properties[-1])
        reopened = storage.Vault(self.vault.directory, self.vault.key)
        self.assertEqual(working.read(reopened, self.original.id), second)
        self.assertNotIn(b"Avery Example Revision", self.vault.catalog.read_bytes())
        self.assertIn(b"FN:Avery Second Revision", reopened.export(self.original.id, selected=None).payload)
        untouched = reopened.export(self.original.id, selected=(self.b,)).payload
        card = self.original.records[1].card
        self.assertEqual(untouched, self.payload[card.start:card.end])
        with self.assertRaisesRegex(storage.StorageError, "revision changed"):
            self.edit("Stale overwrite", 1)
        with self.assertRaisesRegex(storage.StorageError, "workspace changed"):
            working.undo(reopened, self.original.id, self.original.sha256, first.epoch)
        restored = working.undo(reopened, self.original.id, self.original.sha256, second.epoch)
        self.assertEqual(restored.snapshot, first.snapshot)
        restored = working.undo(reopened, self.original.id, self.original.sha256, restored.epoch)
        self.assertEqual(restored.revisions[self.a], 4)
        self.assertFalse(restored.modified)
        self.assertEqual(reopened.export(self.original.id, selected=None).payload, self.payload)
        self.assertEqual(archive.read_bytes(), encrypted_backup)
        with storage._database(self.vault.catalog, self.vault.key, "ro") as conn:
            events = conn.execute("SELECT kind, changes FROM change_history ORDER BY id").fetchall()
        self.assertEqual([kind for kind, _ in events], ["manual", "manual", "undo", "undo"])
        self.assertIsNone(json.loads(events[0][1])["cards"][self.a][0])

    def test_sql_failure_rolls_back_every_card_and_decision(self):
        initial = self.edit("Avery Edit", 0)
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("""CREATE TRIGGER fail_history BEFORE INSERT ON change_history
                BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
        with self.assertRaises(storage.StorageError):
            self.run_update(lambda state: working.Update(
                {r.id: changed(r.card, "Synthetic updated") for r in state.snapshot.records},
                {"decision": {"status": "accepted"}}, {self.a: 1, self.b: 0}))
        self.assertEqual(working.read(self.vault, self.original.id), initial)

    def test_backup_verification_inside_write_blocks_changes(self):
        initial = self.edit("Avery Edit", 0)
        with storage._database(self.vault._archive_path(self.original.id), self.vault.key, "rw") as conn, conn:
            conn.execute("UPDATE original SET digest = ?", ("0" * 64,))
        called = []
        with self.assertRaisesRegex(storage.StorageError, "SHA-256"):
            self.run_update(lambda state: called.append(state))
        with self.assertRaisesRegex(storage.StorageError, "SHA-256"):
            working.undo(self.vault, self.original.id, self.original.sha256, initial.epoch)
        self.assertEqual(called, [])
        with storage._database(self.vault.catalog, self.vault.key, "ro") as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM change_history").fetchone()[0], 1)

    def test_immutable_properties_cannot_be_replaced(self):
        for name in ("UID", "X-SYNTHETIC", "VERSION"):
            with self.subTest(name=name), self.assertRaisesRegex(storage.StorageError, "protected"):
                self.run_update(lambda state: working.Update(
                    {self.a: changed(state.snapshot.records[0].card, "corrupt", name)}, {}, {self.a: 0}))
        self.assertEqual(self.vault.inspect(self.original.id), self.original)
