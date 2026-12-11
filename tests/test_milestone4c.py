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


class ModifiedExportTests(unittest.TestCase):
    def setUp(self):
        from dataclasses import replace
        self.replace = replace
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = storage.Vault.initialize(directory / "vault", confirm_key=lambda _: None)
        self.legacy = (
            b"BEGIN:VCARD\r\nVERSION:2.1\r\nN:North;Avery;;;\r\nFN;CHARSET=ISO-8859-1;"
            b"ENCODING=QUOTED-PRINTABLE:Andr=E9 North\r\n"
            b"item1.TEL;HOME;VOICE:3065550101\r\nitem1.X-ABLabel:Original\r\n"
            b"X-SAMPLE;CHARSET=ISO-8859-1:caf\xe9\r\n"
            b"PHOTO;ENCODING=BASE64;TYPE=JPEG:/9j/\r\n 2Q==\r\n"
            b"NOTE:Old note\r\nEND:VCARD\r\n"
        )
        self.other = vcard("South;Taylor;;;", "Taylor South", "X-FOLD:One ", " two")
        self.data = self.legacy + self.other
        self.original = self.vault.import_bytes("synthetic.vcf", self.data)
        self.original_bytes = self.vault._archive_path(self.original.id).read_bytes()
        self.note = "Révisé " * 14 + "synthetic"
        first = self.original.records[0]

        def plan(state):
            card = state.snapshot.records[0].card
            props = tuple(replace(prop, value=self.note.encode(), text=self.note) if prop.name == "NOTE" else prop
                          for prop in card.properties)
            return working.Update({first.id: replace(card, properties=props)}, {}, {first.id: 0})

        self.edited = working.transact(self.vault, self.original.id, self.original.sha256, 0, "manual", plan)

    def test_full_and_selected_modified_export_preserve_legacy_metadata_and_attachment_bytes(self):
        from contact_manager import vcf
        with self.assertRaisesRegex(storage.StorageError, "compatibility warnings"):
            self.vault.export(self.original.id, selected=None)
        first, second = self.original.records
        all_ = self.vault.export(self.original.id, selected=None, acknowledge_warnings=True)
        selected = self.vault.export(self.original.id, selected=(first.id,), acknowledge_warnings=True)
        self.assertEqual(all_.payload, selected.payload + self.other)
        self.assertEqual(all_.contact_ids, (first.id, second.id))
        self.assertEqual(selected.contact_ids, (first.id,))
        self.assertEqual(vcf.inspect(selected.payload).cards[0].properties, self.edited.snapshot.records[0].card.properties)
        for line in (b"X-SAMPLE;CHARSET=ISO-8859-1:caf\xe9\r\n", b"ENCODING=QUOTED-PRINTABLE:Andr=E9 North\r\n",
                     b"item1.X-ABLabel:Original\r\n", b"PHOTO;ENCODING=BASE64;TYPE=JPEG:/9j/\r\n 2Q==\r\n"):
            self.assertIn(line, selected.payload)
        self.assertEqual(self.vault._archive_path(self.original.id).read_bytes(), self.original_bytes)
        self.assertEqual(self.vault.original(self.original.id)[1], self.data)
        with self.assertRaisesRegex(storage.StorageError, "session changed"):
            self.vault.export(self.original.id, selected=None, acknowledge_warnings=True, expected_epoch=0)

    def test_independent_value_metadata_and_attachment_mismatches_block_export(self):
        from unittest.mock import patch
        import vobject
        from contact_manager import vcf

        original_reader = vobject.readComponents
        mutations = (
            lambda card: setattr(card.note, "value", "Synthetic wrong edited value"),
            lambda card: card.contents["tel"][0].singletonparams.append("FAX"),
            lambda card: setattr(card.photo, "value", b"wrong binary payload"),
            lambda card: setattr(card.contents["x-sample"][0], "value", "Wrong custom field"),
        )
        for change in mutations:
            def altered(*args, **kwargs):
                for card in original_reader(*args, **kwargs):
                    change(card)
                    yield card
            with self.subTest(change=change), patch.object(vobject, "readComponents", side_effect=altered):
                with self.assertRaisesRegex(vcf.VcfError, "independent-value-or-metadata"):
                    self.vault.export(self.original.id, selected=(self.original.records[0].id,),
                                      acknowledge_warnings=True)
        self.assertEqual(self.vault.original(self.original.id)[1], self.data)

    def test_renderer_cannot_silently_rewrite_unaffected_property_folding(self):
        from unittest.mock import patch
        from contact_manager import modified_export, vcf

        render = modified_export.render

        def damaged(*args):
            return render(*args).replace(b"item1.X-ABLabel:Original\r\n", b"ITEM1.X-ABLABEL:Original\r\n")

        with patch.object(modified_export, "render", side_effect=damaged), self.assertRaisesRegex(
            vcf.VcfError, "untouched-property-byte"
        ):
            self.vault.export(self.original.id, selected=(self.original.records[0].id,), acknowledge_warnings=True)

    def test_incompatible_legacy_reimport_fails_closed(self):
        # vObject rejects unindented continuation on these legacy attachments.
        # The verified original remains downloadable even when edited export fails.
        from dataclasses import replace
        from contact_manager import vcf

        data = self.legacy.replace(b"\r\n 2Q==", b"\r\n2Q==")
        snapshot = self.vault.import_bytes("legacy.vcf", data)
        def plan(state):
            record, = state.snapshot.records
            props = tuple(replace(prop, value=b"Synthetic edited", text="Synthetic edited") if prop.name == "NOTE" else prop
                          for prop in record.card.properties)
            return working.Update({record.id: replace(record.card, properties=props)}, {}, {record.id: 0})

        working.transact(self.vault, snapshot.id, snapshot.sha256, 0, "manual", plan)
        with self.assertRaisesRegex(vcf.VcfError, "independent-reimport-failed"):
            self.vault.export(snapshot.id, selected=None)
        self.assertEqual(self.vault.original(snapshot.id)[1], data)
