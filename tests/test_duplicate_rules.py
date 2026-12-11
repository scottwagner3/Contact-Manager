import unittest
from unittest.mock import patch

from contact_manager import duplicate_rules, merge_planning, repeated_fields
from contact_manager.cleanup import Change, CleanupError, Engine, Field, Mode, Rule
from contact_manager.contact_fields import finding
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
        grouped = ("item1.TEL:+1 306 555 0123", "item1.X-ABLABEL:_$!<Home>!$_")
        self.assert_match(parsed("North;Avery;;;", "Avery North", *grouped),
                          parsed("North;Morgan;;;", "Morgan North", *grouped), "R089", Mode.MANUAL)
        first = parsed("North;Avery;;;", "Avery North", cell, "EMAIL:synthetic@example.invalid", "BDAY:2000-02-29")
        second = parsed("Vale;Morgan;;;", "Morgan Vale", cell)
        self.assert_match(first, second, "R088", Mode.MANUAL)
        corroborated = parsed("Vale;Morgan;;;", "Morgan Vale", cell, "EMAIL:synthetic@example.invalid", "BDAY:2000-02-29")
        self.assert_match(first, corroborated, "R088")
        private = parsed("North;Avery;;;", "Avery North", "TEL;TYPE=Private:+1 306 555 0123")
        self.assert_match(private, parsed("North;Avery;;;", "Avery North", cell), "R093", Mode.MANUAL)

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


    def test_many_small_buckets_cannot_create_an_unbounded_star(self):
        parts = [f"EMAIL:synthetic{index}@example.invalid" for index in range(duplicate_rules.MAX_BUCKET + 5)]
        contacts = {f"leaf-{index:02}": parsed(None, f"Synthetic contact {index}", part, version="4.0")
                    for index, part in enumerate(parts)}
        contacts["center"] = parsed(None, "Synthetic hub", *parts, version="4.0")
        report = duplicate_rules.detect(contacts)
        self.assertEqual(report.crowded, ("center",))
        self.assertEqual(report.compared_pairs, 0)
        self.assertEqual(report.matches, ())


class MergePlanningTests(unittest.TestCase):
    def setUp(self):
        shared = "EMAIL:synthetic@example.invalid"
        name = ("North;Avery;;;", "Avery North")
        self.cards = {
            "original-a": parsed(*name, shared, "TEL;TYPE=HOME:+1 306 555 0123", "UID:source-one",
                                 "ADR:;;12 Synthetic Way;Regina;SK;S4P 1A1;CA",
                                 "NOTE:Keep A", "BDAY:--0229", "PHOTO;ENCODING=b;TYPE=PNG:iVBORw0KGgo=",
                                 "item1.TEL;TYPE=WORK:+1 306 555 0140", "item1.X-ABLABEL:Front desk",
                                 "X-SYNTHETIC;LANGUAGE=en:Original A", "X-ONLY-A:Unique", "CATEGORIES:Sample"),
            "original-b": parsed(*name, shared, "TEL;TYPE=WORK:+1 306 555 0123", "UID:source-two",
                                 "ADR:;;13 Synthetic Way;Regina;SK;S4P 1A1;CA",
                                 "NOTE:Keep B", "BDAY:20000228", "PHOTO;VALUE=uri:https://example.org/fake.png",
                                 "item1.TEL;TYPE=WORK:+1 306 555 0140", "item1.X-ABLABEL:Private",
                                 "X-SYNTHETIC;LANGUAGE=fr:Original B", "X-ONLY-B:Unique"),
        }

    def test_merge_retains_all_input_properties_and_marks_conflicts(self):
        plan, = merge_planning.analyze(self.cards).pairs
        self.assertEqual(plan.match.rules, ("R086", "R094"))
        self.assertEqual(plan.match.mode, Mode.APPROVAL)
        seen = [(source.contact, source.field.index) for item in plan.retained for source in item.sources]
        self.assertCountEqual(seen, [(key, index) for key, card in self.cards.items()
                                    for index in range(len(card.properties))])
        both = [item for item in plan.retained if len(item.sources) == 2]
        self.assertEqual({item.sources[0].field.name for item in both}, {"VERSION", "N", "FN", "EMAIL"})
        conflicts = {item.rule for item in plan.conflicts}
        self.assertEqual(conflicts, {"R096", "R097", "R098", "R099", "R104", "R143"})
        self.assertTrue(all(c.requires_resolution for c in plan.conflicts if c.rule != "R098"))
        note, = [c for c in plan.conflicts if c.rule == "R098"]
        self.assertEqual(note.choices, ("keep-distinct-notes",))
        self.assertIsNotNone(plan.fingerprint)
        same = merge_planning.analyze(dict(reversed(tuple(self.cards.items()))))
        self.assertEqual(same.pairs, (plan,))

    def test_distinct_phones_and_existing_conflicting_singletons(self):
        name = ("North;Avery;;;", "Avery North")
        shared = "EMAIL:synthetic@example.invalid"
        a = parsed(*name, shared, "TEL:+1 306 555 0123")
        b = parsed(*name, shared, "TEL:+1 306 555 0199", "BDAY:--0229", "BDAY:20000228")
        plan, = merge_planning.analyze({"a": a, "b": b}).pairs
        by_rule = {c.rule: c for c in plan.conflicts}
        self.assertEqual(by_rule["R095"].choices[0], "keep-both")
        self.assertTrue(by_rule["R097"].requires_resolution)
        self.assertEqual([ref.contact for ref in by_rule["R097"].alternatives], ["b", "b"])

    def test_compatible_repeated_fields_keep_unique_and_shared_occurrences(self):
        name = ("North;Avery;;;", "Avery North")
        shared = "EMAIL;TYPE=WORK:synthetic@example.invalid"
        a = parsed(*name, shared)
        b = parsed(*name, shared, "EMAIL;TYPE=HOME:other@example.invalid")
        plan, = merge_planning.analyze({"a": a, "b": b}).pairs
        self.assertEqual(plan.conflicts, ())
        emails = [item for item in plan.retained if item.sources[0].field.name == "EMAIL"]
        self.assertEqual([len(item.sources) for item in emails], [2, 1])

    def test_exact_group_duplicates_keep_all_provenance_and_original_order(self):
        a = parsed("North;Avery;;;", "Avery North", "item1.EMAIL:synthetic@example.invalid",
                   "X-SYNTHETIC:Keep Place", "item1.X-ABLABEL:Private")
        plan, = merge_planning.analyze({"a": a, "b": a}).pairs
        self.assertEqual(plan.match.rules, ("R084",))
        self.assertEqual(plan.match.mode, Mode.AUTOMATIC)
        self.assertEqual(plan.conflicts, ())
        for i, item in enumerate(plan.retained):
            self.assertEqual([(ref.contact, ref.field.index) for ref in item.sources], [("a", i), ("b", i)])

    def test_business_spelling_requires_same_location_and_phone(self):
        def business(org, address):
            return parsed(None, org, "KIND:org", f"ORG:{org};Operations", "TEL:+1 306 555 0123",
                          "ADR:" + address, version="4.0")

        addr = ";Suite 1;51 Synthetic St;Regina;SK;S4P 1A1;CA"
        a, b = business("Cedar Lantern Ltd.", addr), business("CEDAR LANTERN LTD.", addr)
        plan, = merge_planning.analyze({"a": a, "b": b}).pairs
        self.assertIn("R052", {item.rule for item in plan.conflicts})
        branch = business("CEDAR LANTERN LTD.", addr.replace("Suite 1", "Suite 2"))
        self.assertEqual(merge_planning.analyze({"a": a, "b": branch}).pairs, ())

    def test_decline_and_revalidate_are_scoped_to_input_and_direct_evidence(self):
        plan, = merge_planning.analyze(self.cards).pairs
        self.assertEqual(merge_planning.revalidate(plan, self.cards), plan)
        self.assertEqual(merge_planning.analyze(self.cards, declined={plan.fingerprint}).pairs, ())
        independent = parsed("Oak;Taylor;;;", "Taylor Oak", "EMAIL:other@example.invalid")
        self.assertEqual(merge_planning.revalidate(plan, self.cards | {"unrelated": independent}), plan)
        changed = self.cards | {"original-b": parsed("North;Avery;;;", "Avery North",
                                                     "EMAIL:synthetic@example.invalid", "NOTE:Updated synthetic note")}
        self.assertIsNone(merge_planning.revalidate(plan, changed))
        fresh, = merge_planning.analyze(changed, declined={plan.fingerprint}).pairs
        self.assertNotEqual(fresh.fingerprint, plan.fingerprint)
        self.assertIsNone(merge_planning.revalidate(plan, {"original-a": self.cards["original-a"]}))
        self.assertEqual(merge_planning.analyze(self.cards, overrides={"R086": Mode.IGNORE}).pairs, ())
        with self.assertRaises(CleanupError):
            merge_planning.analyze(self.cards, overrides={"R086": Mode.AUTOMATIC})

    def test_overlap_requires_reanalysis_of_each_pair(self):
        name = ("North;Avery;;;", "Avery North")
        phone, email = "TEL:+1 306 555 0123", "EMAIL:synthetic@example.invalid"
        a, b, c = parsed(*name, phone), parsed(*name, phone, email), parsed(*name, email)
        initial, = merge_planning.analyze({"a": a, "b": b}).pairs
        analysis = merge_planning.analyze({"a": a, "b": b, "c": c})
        self.assertEqual([p.match.contacts for p in analysis.pairs if p.retained], [("a", "b"), ("b", "c")])
        self.assertTrue(all(p.review_next_pair for p in analysis.pairs if p.retained))
        self.assertIsNone(merge_planning.revalidate(initial, {"a": a, "b": b, "c": c}))
        preview = next(p for p in analysis.pairs if p.match.contacts == ("a", "b"))
        self.assertIn("R103", preview.match.rules)
        self.assertIsNone(merge_planning.revalidate(preview, {"a": a, "c": c}))

    def test_session_budgets_report_omitted_pairs_and_previews(self):
        cards = {}
        for pair in ("North", "South", "West"):
            for side in ("a", "b"):
                cards[f"{pair}-{side}"] = parsed(f"{pair};Avery;;;", f"Avery {pair}",
                                                  f"EMAIL:{pair}@example.invalid", f"NOTE:Synthetic {side}")
        with patch.object(duplicate_rules, "MAX_COMPARED_PAIRS", 1):
            result = merge_planning.analyze(cards)
        self.assertEqual(result.compared_pairs, 1)
        self.assertEqual([item.match.contacts for item in result.pairs], [("North-a", "North-b")])
        self.assertEqual([notice.contact for notice in result.notices],
                         ["South-a", "South-b", "West-a", "West-b"])
        with patch.object(merge_planning, "MAX_PREVIEW_PROPERTIES", 10):
            preview = merge_planning.analyze(cards)
        self.assertEqual(preview.compared_pairs, 3)
        self.assertEqual([item.match.contacts for item in preview.pairs], [("North-a", "North-b")])
        self.assertEqual([notice.contact for notice in preview.notices],
                         ["South-a", "South-b", "West-a", "West-b"])

    def test_distinct_dial_extensions_are_never_direct_evidence(self):
        first = parsed("North;Avery;;;", "Avery North", "TEL;TYPE=CELL:+1 306 555 0123 x123")
        second = parsed("North;Avrey;;;", "Avrey North", "TEL;TYPE=CELL:+1 306 555 0123 x321")
        self.assertEqual(merge_planning.analyze({"one": first, "two": second}).pairs, ())


class RuleInteractionTests(unittest.TestCase):
    def test_exact_repeat_removal_preserves_grouped_and_different_metadata(self):
        card = parsed("North;Avery;;;", "Avery North", "URL:https://example.org", "URL:https://example.org",
                      "URL;TYPE=WORK:https://example.org", "NOTE:Repeat", "NOTE:Repeat",
                      "item1.NOTE:Repeat", "item1.NOTE:Repeat", "NOTE:Repeat\\nRepeat")
        findings = list(Engine(repeated_fields.build_rules()).scan(card))
        self.assertEqual([(item.rule_id, item.mode) for item in findings],
                         [("R109", Mode.AUTOMATIC), ("R122", Mode.APPROVAL)])
        self.assertEqual([item.evidence.changes[0].field.index for item in findings], [4, 7])
        self.assertTrue(all(item.evidence.changes[0].after is None for item in findings))

    def test_single_value_review_preserves_alternatives_including_metadata(self):
        card = parsed("North;Avery;;;", "Avery North", "BDAY:--0229", "BDAY;VALUE=text:Early Spring",
                      "UID:synthetic-1", "UID:synthetic-2", "FN:A. North", version="4.0")
        findings = list(Engine(repeated_fields.build_rules()).scan(card))
        self.assertEqual([item.evidence.fields[0].name for item in findings], ["BDAY", "UID"])
        self.assertTrue(all(item.rule_id == "R154" and item.mode == Mode.APPROVAL for item in findings))
        self.assertTrue(all(item.evidence.choices and not item.evidence.changes for item in findings))

    def test_overlapping_writes_and_evidence_reads_are_held_and_revalidated(self):
        field = Field("FN", 2)
        source = Field("N", 1)

        def display(card):
            yield finding("Proposed display.", Change(field, card.properties[2].text, "Taylor North"), fields=(source,))

        def edit_name(card):
            yield finding("Proposed structured name.", Change(source, card.properties[1].text, "North;Taylor;;;"))

        def alternate(card):
            yield finding("Another display.", Change(field, card.properties[2].text, "A. North"))

        def unrelated(card):
            yield finding("Independent addition.", Change(Field("TITLE", None), None, "Synthetic lead"))

        engine = Engine((Rule("R001", Mode.AUTOMATIC, display), Rule("R002", Mode.AUTOMATIC, edit_name),
                         Rule("R003", Mode.APPROVAL, alternate), Rule("R004", Mode.AUTOMATIC, unrelated)))
        card = parsed()
        first, second, third, fourth = list(engine.scan(card))
        self.assertEqual(first.blocked_by, ("R002", "R003"))
        self.assertEqual(second.blocked_by, ("R001",))
        self.assertEqual(third.blocked_by, ("R001",))
        self.assertFalse(fourth.blocked_by)
        self.assertEqual([item.mode for item in (first, second, third, fourth)],
                         [Mode.APPROVAL, Mode.APPROVAL, Mode.APPROVAL, Mode.AUTOMATIC])
        self.assertEqual(engine.revalidate(first, card, parsed()), first)
        changed = parsed("North;Taylor;;;", "Avery North")
        self.assertIsNone(engine.revalidate(first, card, changed))
