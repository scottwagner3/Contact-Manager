"""Measure vObject behavior against independently specified synthetic values."""

import base64
import unittest
from pathlib import Path

import vobject

MIXED_FIXTURE = Path(__file__).parent / "fixtures/synthetic/mixed.vcf"
PHOTO = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNQCnUBAAFYALwPfVu4AAAAAElFTkSuQmCC"
)


class VCardFeasibilityTests(unittest.TestCase):
    def setUp(self):
        self.original = MIXED_FIXTURE.read_bytes().replace(b"\n", b"\r\n")
        self.cards = list(vobject.readComponents(self.original.decode("utf-8")))

    def test_mixed_versions_and_duplicate_uids_remain_separate(self):
        self.assertEqual([card.version.value for card in self.cards], ["2.1", "3.0", "4.0"])
        self.assertEqual([card.uid.value for card in self.cards[:2]], ["fixture-duplicate"] * 2)

    def test_legacy_parameters_and_quoted_printable_are_partial(self):
        legacy_fixture = self.original.split(b"END:VCARD", 1)[0] + b"END:VCARD\r\n"
        legacy_bytes = legacy_fixture.decode("utf-8").encode("iso-8859-1")
        with self.assertRaises(UnicodeDecodeError):
            legacy_bytes.decode("utf-8")

        card = vobject.readOne(legacy_bytes.decode("iso-8859-1"))
        self.assertEqual(card.n.value.given, "René")
        self.assertEqual(card.fn.value, "René Example")
        self.assertEqual(card.tel.singletonparams, ["HOME", "VOICE"])
        # The serializer emits literal text under the legacy charset label and drops QP.
        serialized = card.serialize()
        self.assertIn("FN;CHARSET=ISO-8859-1:René Example", serialized)
        self.assertNotIn("ENCODING=QUOTED-PRINTABLE", serialized)

    def test_v3_metadata_and_binary_photo(self):
        card = self.cards[1]
        self.assertEqual(card.email.group, "item1")
        self.assertEqual(card.contents["x-ablabel"][0].group, "item1")
        self.assertEqual(card.contents["x-ablabel"][0].value, "Synthetic label")
        self.assertEqual([line.params["TYPE"] for line in card.tel_list], [["HOME", "VOICE"], ["WORK"]])
        self.assertEqual([line.value for line in card.tel_list], ["+1-202-555-0104", "+1-202-555-0105"])
        self.assertEqual(
            card.note.value, "Line one\nLine two, with a comma; and a semicolon.This continuation is folded."
        )
        custom = card.contents["x-fixture"][0]
        self.assertEqual((custom.params, custom.value), ({"X-ORIGIN": ["test;data"]}, "opaque"))
        self.assertEqual(card.categories.value, ["Fixtures", "Test Group"])
        self.assertEqual(card.photo.value, PHOTO)
        self.assertEqual(vobject.readOne(card.serialize()).photo.value, PHOTO)

    def test_v4_group_partial_date_and_external_reference(self):
        card = self.cards[2]
        self.assertEqual(card.kind.value, "group")
        self.assertEqual(card.member.value, "urn:uuid:00000000-0000-4000-8000-000000000001")
        self.assertEqual(card.bday.value, "--0425")
        self.assertEqual(card.photo.value, "https://example.invalid/photo.png")

    def test_serialization_changes_original_bytes_and_property_order(self):
        serialized = "".join(card.serialize() for card in self.cards).encode("utf-8")
        self.assertNotEqual(serialized, self.original)
        original_v3 = self.original.split(b"VERSION:3.0", 1)[1].split(b"END:VCARD", 1)[0]
        serialized_v3 = self.cards[1].serialize()
        self.assertLess(original_v3.index(b"\r\nN:"), original_v3.index(b"\r\nFN:"))
        self.assertLess(serialized_v3.index("\r\nFN:"), serialized_v3.index("\r\nN:"))

    def test_missing_version_is_accepted_and_synthesized_by_candidate(self):
        original = "BEGIN:VCARD\r\nFN:Synthetic Example\r\nEND:VCARD\r\n"
        card = vobject.readOne(original)
        self.assertNotIn("version", card.contents)
        self.assertIn("\r\nVERSION:3.0\r\n", card.serialize())

    def test_open_record_and_invalid_content_line_are_rejected_by_candidate(self):
        for original in (
            "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Synthetic Example\r\n",
            "BEGIN:VCARD\r\nVERSION:3.0\r\nNOT A PROPERTY\r\nEND:VCARD\r\n",
        ):
            with self.subTest(original=original), self.assertRaises(vobject.base.ParseError):
                vobject.readOne(original)
