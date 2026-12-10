import unittest

from contact_manager.cleanup import CleanupError, Confidence, Engine, Mode, Rule
from contact_manager.name_rules import NameOrder, build_rules
from contact_manager.vcf import inspect


def vcard(name: str | None, display: str | None, *properties: str, version="3.0") -> bytes:
    lines = ["BEGIN:VCARD", f"VERSION:{version}"]
    if name is not None:
        lines.append(f"N:{name}")
    if display is not None:
        lines.append(f"FN:{display}")
    lines.extend((*properties, "END:VCARD", ""))
    return "\r\n".join(lines).encode()


class NameRuleTests(unittest.TestCase):
    def rule(self, rule_id, data, *, order=None, mode=None):
        inspected = inspect(data)
        self.assertTrue(inspected.exportable, inspected.issues)
        rule = next(rule for rule in build_rules(order) if rule.id == rule_id)
        engine = Engine((rule,), {rule_id: mode} if mode is not None else None)
        return list(engine.scan(inspected.cards[0]))

    def assert_proposal(self, rule_id, data, expected, mode, *, order=None):
        findings = self.rule(rule_id, data, order=order)
        changes = []
        for finding in findings:
            self.assertEqual(finding.mode, mode)
            self.assertTrue(finding.evidence.reason)
            self.assertIn(finding.evidence.confidence, (Confidence.HIGH, Confidence.MEDIUM))
            changes.extend((change.field.name, change.after) for change in finding.evidence.changes)
        self.assertEqual(changes, expected)

    def assert_manual(self, rule_id, data):
        finding, = self.rule(rule_id, data)
        self.assertEqual(finding.mode, Mode.MANUAL)
        self.assertFalse(finding.evidence.changes)
        self.assertTrue(finding.evidence.fields)

    def test_r001_clear_casing_and_localized_or_intentional_spelling(self):
        self.assert_proposal(
            "R001", vcard("NORTH;AVERY;;;", "AVERY NORTH"),
            [("N", "North;Avery;;;"), ("FN", "Avery North")], Mode.AUTOMATIC,
        )
        for name, display, params in (
            ("North;Avery;;;", "Avery North", ()),
            ("İnce;AYLİN;;;", "AYLİN İnce", ()),
            ("North;Avery;;;", None, ("FN;LANGUAGE=tr:AVERY NORTH",)),
            ("North;McKay;;;", "McKay North", ()),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.rule("R001", vcard(name, display, *params)), [])
        self.assert_manual("R001", vcard("NORTH;AVERY;;;", "aVery North"))

    def test_r002_spacing_only_and_special_whitespace_preservation(self):
        self.assert_proposal(
            "R002", vcard(" North ;Avery  Lee;;;", "  Avery  Lee North  "),
            [("FN", "Avery Lee North"), ("N", "North;Avery Lee;;;")], Mode.AUTOMATIC,
        )
        self.assertEqual(self.rule("R002", vcard("Nord;Åsa;;;", "Åsa\u00a0Nord")), [])
        self.assertEqual(self.rule("R002", vcard("North;Avery;;;", r"Avery\n  North")), [])

    def test_r003_and_r004_affix_proposals_and_existing_destinations(self):
        for rule, original, result, conflict in (
            ("R003", "North;Dr. Avery;;;", "North;Avery;;Dr.;", "North;Dr. Avery;;Prof.;"),
            ("R004", "North Jr.;Avery;;;", "North;Avery;;;Jr.", "North Jr.;Avery;;;III"),
        ):
            with self.subTest(rule=rule):
                self.assert_proposal(rule, vcard(original, "Avery North"), [("N", result)], Mode.APPROVAL)
                self.assert_manual(rule, vcard(conflict, "Avery North"))
                self.assertEqual(self.rule(rule, vcard("North;Avery;;;", "Avery North")), [])

    def test_r005_split_evidence_and_ambiguous_names(self):
        self.assert_proposal(
            "R005", vcard(";Avery North;;;", "Avery North"), [("N", "North;Avery;;;")], Mode.APPROVAL,
        )
        self.assert_manual("R005", vcard(";Avery Marie North;;;", "Avery Marie North"))
        self.assertEqual(self.rule("R005", vcard(";Avery;;;", "Avery")), [])

    def test_r006_comma_is_evidence_and_plain_order_is_preserved(self):
        self.assert_proposal(
            "R006", vcard("Avery;North;;;", r"North\, Avery"), [("N", "North;Avery;;;")], Mode.APPROVAL,
        )
        self.assertEqual(self.rule("R006", vcard("North;Avery;;;", r"North\, Avery")), [])
        self.assertEqual(self.rule("R006", vcard("Avery;North;;;", "North Avery")), [])

    def test_r007_extract_explicit_nickname_without_replacing_display_or_existing_nickname(self):
        self.assert_proposal(
            "R007", vcard('North;Avery "Ace";;;', 'Avery "Ace" North'),
            [("N", "North;Avery;;;"), ("NICKNAME", "Ace")], Mode.APPROVAL,
        )
        self.assert_proposal(
            "R007", vcard("North;Avery;;;", "Avery (Ace) North"),
            [("NICKNAME", "Ace")], Mode.APPROVAL,
        )
        self.assert_manual("R007", vcard("North;Avery (Ace);;;", "Avery North", "NICKNAME:Existing"))
        self.assert_manual("R007", vcard("North;Avery (Ace);;;", 'Avery "Other" North'))
        self.assert_manual("R007", vcard("North;Avery (Ace);;;", "Avery North", version="2.1"))
        self.assertEqual(self.rule("R007", vcard("North;Avery;;;", "Avery North")), [])

    def test_r008_special_casing_requires_approval_or_review(self):
        examples = (
            ("MCDONALD", "Avery MCDONALD", ("N", "McDonald;Avery;;;")),
            ("O’BRIEN", "Avery O’BRIEN", ("N", "O’Brien;Avery;;;")),
            ("de Vries", "Avery DE VRIES", ("FN", "Avery de Vries")),
        )
        for family, full, expected in examples:
            with self.subTest(family=family):
                self.assert_proposal(
                    "R008", vcard(f"{family};Avery;;;", full), [expected], Mode.APPROVAL,
                )
        self.assert_manual("R008", vcard("DE VRIES;Avery;;;", "Avery DE VRIES"))
        self.assertEqual(self.rule("R008", vcard("O'Brien;Avery;;;", "Avery O'Brien")), [])

    def test_r009_family_name_review_exempts_mononyms_and_organizations(self):
        self.assert_manual("R009", vcard(";Avery;;;", "Avery North"))
        self.assertEqual(self.rule("R009", vcard(";Avery;;;", "Avery")), [])
        self.assertEqual(self.rule("R009", vcard(";;;;", "Example Studio", "ORG:Example Studio")), [])
        self.assertEqual(self.rule("R009", vcard("North;Avery;;;", "Avery North")), [])

    def test_r010_only_offers_safe_decorations_for_approval(self):
        self.assert_proposal(
            "R010", vcard("Nord;Åsa;;;", "Åsa Nord 🌟"),
            [("FN", "Åsa Nord")], Mode.APPROVAL,
        )
        self.assert_manual("R010", vcard("Nord;Åsa;;;", "Å🌟sa Nord"))
        self.assertEqual(self.rule("R010", vcard("D’Arcy-Nord;Åsa;;;", "Åsa D’Arcy-Nord")), [])

    def test_display_mismatch_and_explicit_order_are_separate(self):
        self.assert_proposal(
            "R127", vcard("North;Avery;;;", "Avery West"), [("FN", "Avery North")], Mode.APPROVAL,
        )
        data = vcard("North;Avery;;;", "North Avery")
        self.assertEqual(self.rule("R127", data), [])
        self.assertEqual(self.rule("R128", data), [])
        self.assert_proposal(
            "R128", data, [("FN", "Avery North")], Mode.APPROVAL, order=NameOrder.GIVEN_FAMILY,
        )
        self.assert_proposal(
            "R128", vcard("North;Avery;;;", "Avery North"),
            [("FN", "North Avery")], Mode.APPROVAL, order=NameOrder.FAMILY_GIVEN,
        )
        self.assertEqual(self.rule("R128", vcard("North;Avery;;;", "Avery West"), order=NameOrder.FAMILY_GIVEN), [])

    def test_placeholder_or_repeated_punctuation_needs_specific_evidence(self):
        self.assert_manual("R135", vcard("Unknown;;;;", "Unknown"))
        self.assertEqual(self.rule("R135", vcard("Test;Avery;;;", "Avery Test")), [])
        self.assert_proposal(
            "R136", vcard("North;Avery;;;", "Avery North.."), [("FN", "Avery North")], Mode.AUTOMATIC,
        )
        self.assertEqual(self.rule("R136", vcard("North;Avery;;;", "Avery Other..")), [])
        self.assertEqual(self.rule("R136", vcard("North;Avery;;;Jr.", "Avery North Jr.")), [])

    def test_leading_bom_only_with_a_matching_structured_name(self):
        self.assert_proposal(
            "R137", vcard("Nord;Åsa;;;", "\ufeffÅsa Nord"), [("FN", "Åsa Nord")], Mode.AUTOMATIC,
        )
        self.assertEqual(self.rule("R137", vcard("Nord;Åsa;;;", "\ufeffOther Nord")), [])
        self.assertEqual(self.rule("R137", vcard("نور;آر\u200dا;;;", "آر\u200dا نور")), [])

    def test_missing_display_in_inspectable_record_has_definite_source(self):
        self.assert_proposal(
            "R145", vcard("North;Avery;;;", None, version="2.1"),
            [("FN", "Avery North")], Mode.AUTOMATIC,
        )
        self.assert_proposal(
            "R145", vcard(";;;;", " ", "ORG:Example Studio"),
            [("FN", "Example Studio")], Mode.AUTOMATIC,
        )
        self.assertEqual(self.rule("R145", vcard(";;;;", None, version="2.1")), [])
        self.assertFalse(inspect(vcard("North;Avery;;;", None)).exportable)

    def test_modes_never_bypass_approval_or_manual_review(self):
        data = vcard("NORTH;AVERY;;;", "AVERY NORTH")
        self.assertEqual(self.rule("R001", data, mode=Mode.IGNORE), [])
        self.assertTrue(all(finding.mode == Mode.APPROVAL for finding in self.rule("R001", data, mode=Mode.APPROVAL)))
        self.assertTrue(all(not finding.evidence.changes for finding in self.rule("R001", data, mode=Mode.MANUAL)))
        for rule_id, mode in (("R003", Mode.AUTOMATIC), ("R009", Mode.APPROVAL), ("R011", Mode.IGNORE)):
            with self.subTest(rule=rule_id), self.assertRaises(CleanupError):
                Engine(build_rules(), {rule_id: mode})

    def test_deterministic_results_preserve_grouped_and_unrelated_properties(self):
        source = vcard(
            "NORTH;AVERY;;;", "AVERY NORTH", "item1.X-LABEL:Preserve",
            "TEL:+1-202-555-0100", "EMAIL:test@example.invalid", "NOTE:  Preserve  ",
            "PHOTO;ENCODING=b:YWJj", "UID:fixture-only",
        )
        card, = inspect(source).cards
        engine = Engine(build_rules())
        first = tuple(engine.scan(card))
        self.assertTrue(first)
        self.assertEqual(first, tuple(engine.scan(card)))
        self.assertEqual(card, inspect(source).cards[0])
        self.assertTrue(all(edit.field.name in {"N", "FN"} for f in first for edit in f.evidence.changes))
        grouped = vcard(None, "Avery North", "item1.N:NORTH;AVERY;;;", version="4.0")
        self.assertEqual(self.rule("R001", grouped), [])
        self.assertEqual(self.rule("R002", vcard("North;Avery,Lee;;;", "Avery North")), [])

    def test_batches_can_supply_an_independent_rule(self):
        card, = inspect(vcard("North;Avery;;;", "Avery North")).cards
        def evaluate(candidate):
            self.assertIs(candidate, card)
            return ()
        engine = Engine((*build_rules(), Rule("X-TEST", Mode.MANUAL, evaluate)))
        self.assertEqual(list(engine.scan(card)), [])
