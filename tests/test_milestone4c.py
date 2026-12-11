import tempfile
import unittest
from pathlib import Path

from contact_manager import merge_actions, storage, working
from test_name_rules import vcard


def person(*properties, version="3.0"):
    return vcard("North;Avery;;;", "Avery North", *properties, version=version)


class MergeTransactions(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = storage.Vault.initialize(directory / "vault", confirm_key=lambda _: None)

    def load(self, *cards):
        data = b"".join(cards)
        original = self.vault.import_bytes("synthetic.vcf", data)
        self.ids = tuple(record.id for record in original.records)
        self.archive = self.vault._archive_path(original.id)
        self.sealed = self.archive.read_bytes()
        self.original = original
        self.data = data
        return working.read(self.vault, original.id)

    def apply(self, state, payload):
        return working.transact(self.vault, self.original.id, self.original.sha256, state.epoch, "merge",
                                lambda current: merge_actions.commit(current, payload))

    def preview(self, state, target, source):
        plan, = [item for item in merge_actions.analyze(state).pairs
                 if set(item.match.contacts) == {target, source}]
        return merge_actions.preview(state, plan, target, {})

    def restore(self, state, contact=None):
        kind = "restore_contact" if contact else "restore_session"
        return working.transact(self.vault, self.original.id, self.original.sha256, state.epoch, kind,
                                lambda current: working.restoration(current, contact))

    def undo(self, state):
        return working.undo(self.vault, self.original.id, self.original.sha256, state.epoch)

    def test_conflicting_merge_preserves_unique_values_and_restores_both_identities(self):
        state = self.load(
            person("EMAIL:synthetic@example.invalid", "BDAY:2000-02-28", "X-ORIGINAL:primary",
                   "PHOTO;ENCODING=b;TYPE=JPEG:/9j/2Q=="),
            person("EMAIL:synthetic@example.invalid", "BDAY:--0229", "NOTE:Source note",
                   "item2.TEL;TYPE=WORK:+1 306 555 0123", "item2.X-ABLABEL:Warehouse",
                   "PHOTO;ENCODING=b;TYPE=PNG:iVBORw0KGgo="),
        )
        target, source = self.ids
        draft = self.preview(state, target, source)
        payload = {**draft, "confirmed": True, "selections": {}}
        self.assertFalse(draft["ready"])
        with self.assertRaisesRegex(storage.StorageError, "Resolve"):
            self.apply(state, payload)
        for conflict in draft["conflicts"]:
            payload["selections"][conflict["id"]] = next(
                str(i) for i in conflict["fields"] if draft["fields"][i]["sources"][0]["contact"] == source)
        with self.assertRaisesRegex(storage.StorageError, "confirm"):
            self.apply(state, {**payload, "confirmed": False})
        with self.assertRaisesRegex(storage.StorageError, "revision"):
            self.apply(state, {**payload, "revisions": {target: 1, source: 0}})
        applied = self.apply(state, payload)
        self.assertEqual([record.id for record in applied.snapshot.records], [target])
        self.assertEqual(applied.merged, {source: target})
        props = applied.snapshot.records[0].card.properties
        self.assertIn(("BDAY", b"--0229"), [(prop.name, prop.value) for prop in props])
        self.assertEqual([prop.value for prop in props if prop.name == "PHOTO"], [b"iVBORw0KGgo="])
        self.assertIn("X-ORIGINAL", {prop.name for prop in props})
        self.assertEqual([(prop.name, prop.value) for prop in props if prop.group == "ITEM2"],
                         [("TEL", b"+1 306 555 0123"), ("X-ABLABEL", b"Warehouse")])
        self.assertEqual(self.archive.read_bytes(), self.sealed)
        with self.assertRaisesRegex(storage.StorageError, "workspace changed"):
            self.apply(state, payload)
        for identifier in self.ids:
            with self.assertRaisesRegex(storage.StorageError, "active merge"):
                self.restore(applied, identifier)
        restored = self.restore(applied)
        self.assertEqual(restored.snapshot, self.original)
        self.assertFalse(restored.modified)
        reverted_restore = self.undo(restored)
        self.assertEqual(reverted_restore.snapshot, applied.snapshot)
        self.assertEqual(reverted_restore.merged, applied.merged)
        undid_merge = self.undo(reverted_restore)
        self.assertEqual(undid_merge.snapshot, self.original)
        self.assertEqual(undid_merge.merged, {})
        self.assertTrue(all(undid_merge.revisions[key] > applied.revisions[key] for key in self.ids))
        self.assertEqual(self.vault.original(self.original.id)[1], self.data)

    def test_transitive_candidate_recomputed_but_cannot_merge(self):
        state = self.load(person("EMAIL:synthetic@example.invalid", "NOTE:A"),
                          person("EMAIL:synthetic@example.invalid", "TEL:+1 306 555 0123", "NOTE:B"),
                          person("TEL:+1 306 555 0123", "NOTE:C"))
        a, b, c = self.ids
        draft = self.preview(state, a, b)
        merged = self.apply(state, {**draft, "confirmed": True,
                                    "selections": {item["id"]: "all" for item in draft["conflicts"]}})
        pending = self.preview(merged, a, c)
        self.assertFalse(pending["ready"])
        self.assertIn("direct evidence", pending["blocked"])
        with self.assertRaisesRegex(storage.StorageError, "direct evidence"):
            self.apply(merged, {**pending, "confirmed": True, "selections": {}})
        self.assertEqual(self.vault.inspect(self.original.id), merged.snapshot)

    def test_merge_blocks_unresolved_provider_identity_and_group_collisions(self):
        for properties in (("UID:first", "UID:second"),
                           ("item1.X-ABLABEL:First", "item1.X-ABLABEL:Second")):
            with self.subTest(properties=properties):
                state = self.load(*(person("EMAIL:synthetic@example.invalid", prop) for prop in properties))
                draft = self.preview(state, *self.ids)
                self.assertIsNotNone(draft["blocked"])
                self.assertFalse(draft["ready"])

    def test_failed_history_write_rolls_back_retirement_and_working_records(self):
        state = self.load(person("EMAIL:synthetic@example.invalid"),
                          person("EMAIL:synthetic@example.invalid", "NOTE:Keep the source note"))
        payload = {**self.preview(state, *self.ids), "confirmed": True, "selections": {}}
        working.transact(self.vault, self.original.id, self.original.sha256, state.epoch,
                         "manual", lambda _: working.Update({}, {}, {}))
        with storage._database(self.vault.catalog, self.vault.key, "rw") as conn, conn:
            conn.execute("""CREATE TRIGGER fail_merge_history BEFORE INSERT ON change_history
                BEGIN SELECT RAISE(ABORT, 'synthetic merge failure'); END""")
        with self.assertRaises(storage.StorageError):
            self.apply(state, payload)
        self.assertEqual(working.read(self.vault, self.original.id), state)
        self.assertEqual(self.archive.read_bytes(), self.sealed)
