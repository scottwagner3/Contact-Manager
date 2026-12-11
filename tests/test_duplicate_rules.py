import unittest

from contact_manager import duplicate_rules
from contact_manager.cleanup import Mode
from contact_manager.vcf import inspect

from test_name_rules import vcard


def parsed(name="North;Avery;;;", display="Avery North", *properties, version="3.0"):
    result = inspect(vcard(name, display, *properties, version=version))
    if not result.exportable:
        raise AssertionError(result.issues)
    return result.cards[0]


class DuplicateDetectionTests(unittest.TestCase):
    def assert_match(self, first, second, rule, mode=Mode.APPROVAL):
        report = duplicate_rules.detect({"one": first, "two": second})
        match, = report.matches
        self.assertEqual(match.contacts, ("one", "two"))
        self.assertEqual(match.mode, mode)
        self.assertIn(rule, match.rules)
        return match

    def test_exact_duplicate_requires_every_ordered_property_and_metadata(self):
        fields = ("TEL;TYPE=home:+1 306 555 0123", "item1.X-SYNTHETIC;LANGUAGE=en:Original",
                  "UID:synthetic", "PHOTO;ENCODING=b;TYPE=PNG:iVBORw0KGgo=", "CATEGORIES:Sample", "REV:20200101T000000Z")
        base = parsed("North;Avery;;;", "Avery North", *fields)
        self.assert_match(base, parsed("North;Avery;;;", "Avery North", *fields), "R084", Mode.AUTOMATIC)
        variants = (
            (*fields[:1], fields[1].replace("LANGUAGE=en", "LANGUAGE=fr"), *fields[2:]),
            (*fields[:1], fields[1].replace("item1.", "item2."), *fields[2:]),
            (*fields[:2], "UID:different", *fields[3:]),
            (*fields[:3], "PHOTO;ENCODING=b;TYPE=PNG:QUJD", *fields[4:]),
            (*fields[:-1], "REV:20200102T000000Z"),
            tuple(reversed(fields)),
        )
        for properties in variants:
            with self.subTest(properties=properties):
                candidate = parsed("North;Avery;;;", "Avery North", *properties)
                self.assertNotIn("R084", self.assert_match(base, candidate, "R089", Mode.MANUAL).rules)
        self.assertEqual(duplicate_rules.detect({"one": base, "two": base}).identifier_collisions, ("one", "two"))

    def test_matching_names_need_a_direct_coordinate(self):
        first = parsed("North;Avery;;;", "Avery North", "TEL:+1 306 555 0123", "EMAIL:synthetic@example.invalid")
        second = parsed("North;Avery;;;", "Avery North", "TEL:306-555-0123", "EMAIL:synthetic@EXAMPLE.INVALID")
        self.assertEqual(self.assert_match(first, second, "R085").rules, ("R085", "R086"))
        self.assert_match(first, parsed("North;Avery;;;", "Avery North", "TEL:+1 306 555 0143"), "R087", Mode.MANUAL)
        self.assert_match(first, parsed("North;Avery;;;", "Avery North", "NOTE:Unrelated"), "R093", Mode.MANUAL)
        self.assert_match(first, parsed("North;Avery;;;", "Avery North", "TEL:+1 306 555 0123 x20"), "R087", Mode.MANUAL)
        change_alias = parsed("North;Avery;;;", "Avery North", "EMAIL:synthetic+alt@example.invalid")
        self.assert_match(first, change_alias, "R087", Mode.MANUAL)

    def test_nickname_typo_and_reversal_require_independent_evidence(self):
        first = parsed("North;Avery;;;", "Avery North", "EMAIL:synthetic@example.invalid", "NICKNAME:Ave")
        for rule, name, display in (("R090", "North;Ave;;;", "Ave North"), ("R091", "North;Avrey;;;", "Avrey North"),
                                    ("R092", "Avery;North;;;", "North Avery")):
            with self.subTest(rule=rule):
                self.assert_match(first, parsed(name, display, "EMAIL:synthetic@example.invalid"), rule)
                self.assertFalse(duplicate_rules.detect({"one": first, "two": parsed(name, display)}).matches)
        with_suffix = parsed("North;Avery;;;Jr.", "Avery North", "EMAIL:synthetic@example.invalid")
        self.assertFalse(duplicate_rules.detect({"one": first, "two": with_suffix}).matches)

    def test_household_and_mobile_context(self):
        home = "TEL;TYPE=HOME:+1 306 555 0123"
        cell = "TEL;TYPE=CELL:+1 306 555 0123"
        self.assert_match(parsed("North;Avery;;;", "Avery North", home),
                          parsed("North;Morgan;;;", "Morgan North", home), "R089", Mode.MANUAL)
        first = parsed("North;Avery;;;", "Avery North", cell, "EMAIL:synthetic@example.invalid", "BDAY:2000-02-29")
        second = parsed("Vale;Morgan;;;", "Morgan Vale", cell)
        self.assert_match(first, second, "R088", Mode.MANUAL)
        corroborated = parsed("Vale;Morgan;;;", "Morgan Vale", cell, "EMAIL:synthetic@example.invalid", "BDAY:2000-02-29")
        self.assert_match(first, corroborated, "R088")

    def test_business_branches_preserve_distinct_locations_and_person_records(self):
        phone = "TEL:+1 306 555 0123"
        address = "ADR:;Suite 1;17 Synthetic St;Regina;SK;S4P 1A1;CA"

        def business(location, note):
            return parsed(None, "Cedar Lantern Ltd.", "KIND:org", "ORG:Cedar Lantern Ltd.", phone,
                          location, "NOTE:" + note, version="4.0")

        first = business(address, "A")
        self.assert_match(first, business(address, "B"), "R100")
        branch = business(address.replace("Suite 1", "Suite 2"), "C")
        self.assertFalse(duplicate_rules.detect({"one": first, "two": branch}).matches)
        person = parsed("North;Avery;;;", "Avery North", "ORG:Cedar Lantern Ltd.", phone, address)
        self.assert_match(first, person, "R102", Mode.MANUAL)

    def test_direct_pairs_never_expand_transitively_and_common_keys_are_bounded(self):
        name = ("North;Avery;;;", "Avery North")
        phone, email = "TEL:+1 306 555 0123", "EMAIL:synthetic@example.invalid"
        report = duplicate_rules.detect({"a": parsed(*name, phone), "b": parsed(*name, phone, email),
                                         "c": parsed(*name, email)})
        self.assertEqual([(m.contacts, m.mode) for m in report.matches],
                         [(("a", "b"), Mode.APPROVAL), (("a", "c"), Mode.MANUAL), (("b", "c"), Mode.APPROVAL)])
        many = {str(i): parsed(None, f"Synthetic person {i}", phone, "UID:collision", version="4.0")
                for i in range(duplicate_rules.MAX_BUCKET + 1)}
        crowded = duplicate_rules.detect(many)
        self.assertEqual(crowded.compared_pairs, 0)
        self.assertEqual(crowded.crowded, tuple(sorted(many)))
        self.assertEqual(crowded.identifier_collisions, tuple(sorted(many)))
        self.assertEqual(crowded.matches, ())
