import unittest

from contact_manager import address_rules as postal
from contact_manager import email_rules as email
from contact_manager import phone_rules as phone
from contact_manager.cleanup import Engine, Mode
from contact_manager.vcf import inspect
from test_name_rules import vcard


def card(*fields, version="3.0"):
    result = inspect(vcard("Example;Avery;;;", "Avery Example", *fields, version=version))
    if not result.exportable:
        raise AssertionError(result.issues)
    return result.cards[0]


def scan(rules, rule_id, *fields, mode=None):
    rule = next(rule for rule in rules if rule.id == rule_id)
    if hasattr(rule, "keys"):
        raise AssertionError("Use scan_session for shared rules")
    return list(Engine((rule,), {rule_id: mode} if mode else None).scan(card(*fields)))


class FieldRulesTest(unittest.TestCase):
    def proposal(self, rules, rule_id, expected, *fields, mode=Mode.AUTOMATIC):
        findings = scan(rules, rule_id, *fields)
        self.assertEqual(len(findings), 1)
        item = findings[0]
        self.assertEqual(item.mode, mode)
        self.assertEqual([change.after for change in item.evidence.changes], expected)
        self.assertTrue(item.evidence.reason)

    def manual(self, rules, rule_id, *fields):
        found = scan(rules, rule_id, *fields)
        self.assertTrue(found)
        self.assertTrue(all(result.mode == Mode.MANUAL and not result.evidence.changes for result in found))

    def absent(self, rules, rule_id, *fields):
        self.assertEqual(scan(rules, rule_id, *fields), [])


class PhoneTests(FieldRulesTest):
    def setUp(self):
        self.rules = phone.build_rules()

    def test_r011_canadian_nanp_inference_and_conflicts(self):
        self.proposal(self.rules, "R011", ["+1 306 555 0123"], "TEL:(306) 555-0123")
        self.proposal(self.rules, "R011", ["+1 202 555 0123"], "TEL:1 (202) 555-0123")
        self.manual(self.rules, "R011", "TEL:3065550123", "ADR:;;1 Example St;Seattle;WA;98101;US")
        self.manual(self.rules, "R011", "TEL:3065550123", "ADR:;;1 Example St;Seattle;WA;98101;Canada")
        self.manual(self.rules, "R011", "TEL:800-555-0123")  # Shared non-geographic code.
        self.manual(self.rules, "R011", "TEL:555-0123")
        self.absent(self.rules, "R011", "TEL:+1 306 555 0123")
        uk = phone.build_rules(region="GB")
        self.proposal(uk, "R011", ["+44 20 7946 0958"], "TEL:020 7946 0958", mode=Mode.APPROVAL)
        self.manual(uk, "R011", "TEL:020 7946 0958", "ADR:;;;;;;Canada")
        self.proposal(phone.build_rules(region="GB"), "R011", ["+44 20 7946 0958"],
                      "TEL:020 7946 0958", "ADR:;;12 Sample St;Synthetic Town;;12345;United Kingdom",
                      mode=Mode.APPROVAL)

    def test_r011_checks_trunk_prefixes_and_retains_extensions(self):
        # UK drama range and the Australian fictional landline range.
        uk = phone.build_rules(region="GB")
        self.proposal(uk, "R011", ["+44 20 7946 0958 ext. 004"],
                      "TEL:020 7946 0958 ext. 004", mode=Mode.APPROVAL)
        self.proposal(uk, "R011", ["+44 20 7946 0958"], "TEL:44 20 7946 0958", mode=Mode.APPROVAL)
        self.manual(uk, "R011", "TEL:18002 020 7946 0958 x004")
        au = phone.build_rules(region="AU")
        self.proposal(au, "R011", ["+61 2 5550 0123 x004"], "TEL:02 5550 0123 x004", mode=Mode.APPROVAL)
        self.manual(au, "R011", "TEL:1831 2 5550 0123 x004")

    def test_r012_international_format_preserves_code_digits_and_uri(self):
        self.proposal(self.rules, "R012", ["+1 306 555 0123"], "TEL:+1-(306)-555-0123")
        self.proposal(self.rules, "R012", ["+44 20 7946 0958"], "TEL:+442079460958")
        self.proposal(phone.build_rules(phone.Format.E164), "R012", ["+442079460958"], "TEL:+44 20 7946 0958")
        self.proposal(self.rules, "R012", ["tel:+1-202-555-0123;ext=004"], "TEL:tel:+12025550123;ext=004")
        self.absent(self.rules, "R012", "TEL:+44 (0)20 7946 0958")
        self.absent(self.rules, "R012", "TEL:tel:+12025550123;isub=4")
        self.absent(self.rules, "R012", "TEL:+1 306 555 0123")

    def test_r013_r015_and_r023_distinguish_review_reasons(self):
        for number in ("011 44 20 7946 0958", "00442079460958"):
            self.manual(self.rules, "R013", "TEL:" + number)
            self.absent(self.rules, "R012", "TEL:" + number)
        self.manual(phone.build_rules(region="JP"), "R013", "TEL:010442079460958")
        self.manual(self.rules, "R015", "TEL:+1202555")
        self.manual(phone.build_rules(region="CA"), "R015", "TEL:555-0123")
        self.manual(self.rules, "R023", "TEL:call after six")
        self.absent(self.rules, "R015", "TEL:+1 202 555 0123")
        self.absent(self.rules, "R023", "TEL:+1 202 555 0123")

    def test_r016_r017_compare_extension_and_metadata(self):
        a = "TEL;TYPE=HOME:+1 202 555 0123"
        b = "TEL;TYPE=HOME:+12025550123"
        self.proposal(self.rules, "R016", [None], a, b)
        decision, = scan(self.rules, "R017", a, b.replace("HOME", "WORK"))
        self.assertEqual(decision.mode, Mode.APPROVAL)
        self.assertIn("retain-both", decision.evidence.choices)
        self.absent(self.rules, "R016", a, b + " x004")
        self.absent(self.rules, "R016", a, b.replace("HOME", "HOME;PREF=1"))
        self.absent(self.rules, "R016", a, "item1." + b)
        self.absent(self.rules, "R017", a, b)

    def test_r018_r019_r020_and_r022(self):
        self.proposal(self.rules, "R018", ["+1 202 555 0123 ext. 004"], "TEL:+1 202 555 0123 x004")
        self.absent(self.rules, "R018", "TEL:202 555 0123 x004")
        self.proposal(self.rules, "R019", ["+1 202 555 0123", "+1 202 555 0145"],
                      r"TEL;TYPE=WORK:+1 202 555 0123\,+1 202 555 0145", mode=Mode.APPROVAL)
        self.manual(self.rules, "R019", r"item1.TEL:+1 202 555 0123\,+1 202 555 0145")
        self.proposal(self.rules, "R020", ["+1 202 555 0123"],
                      r"NOTE:Keep details\nPhone: +1 202 555 0123", mode=Mode.APPROVAL)
        self.absent(self.rules, "R020", "NOTE:Number from an unrelated discussion")
        self.proposal(self.rules, "R022", ["+1 202 555-0165"], "TEL:+1 202 555-01OK", mode=Mode.APPROVAL)
        self.proposal(self.rules, "R022", ["+44 20 7946 0364"], "TEL:+44 20 7946 0DOG", mode=Mode.APPROVAL)
        self.absent(self.rules, "R022", "TEL:phone on weekends")
        self.absent(self.rules, "R022", "TEL:1" + "A" * 4000 + "!")

    def test_r022_preserves_extensions_and_reviews_dialing_modifiers(self):
        self.proposal(self.rules, "R022", ["+1 202 555-0165 x004"], "TEL:+1 202 555-01OK x004",
                      mode=Mode.APPROVAL)
        uk = phone.build_rules(region="GB")
        self.proposal(uk, "R022", ["020 7946 0364;ext=004"], "TEL:020 7946 0DOG;ext=004",
                      mode=Mode.APPROVAL)
        self.manual(uk, "R022", "TEL:18002 020 7946 0DOG")
        self.manual(phone.build_rules(region="AU"), "R022", "TEL:1831 2 5550 01OK")
        for text in ("+1 202 555-01OKx004", "+1 202 555-01OK#004",
                     r"+1 202 555-01OK\,21", "tel:+1-202-555-01OK;isub=004"):
            with self.subTest(text=text):
                self.manual(self.rules, "R022", "TEL:" + text)

    def test_r021_r120_labels_and_r024_empty_contact(self):
        change, = scan(self.rules, "R021", "TEL;TYPE=mobile,Custom:+12025550123")[0].evidence.changes
        self.assertEqual(change.parameters, (("TYPE", "CELL,Custom"),))
        change, = scan(self.rules, "R120", "TEL;TYPE=VOICE:+12025550123")[0].evidence.changes
        self.assertEqual(change.parameters, (("TYPE", "VOICE,CELL"),))
        self.absent(self.rules, "R120", "item1.TEL:+12025550123")
        self.absent(self.rules, "R120", "TEL;TYPE=Custom:+12025550123")
        self.assertEqual(list(Engine(self.rules).scan(card())), [])

    def test_r025_shared_phone_is_review_without_merging(self):
        a = card("TEL:+12025550123", "TEL:+12025550123")
        b = card("TEL:+1 202 555 0123")
        extension = card("TEL:+12025550123 x2")
        rule = next(rule for rule in self.rules if rule.id == "R025")
        first, second, third = list(Engine((rule,)).scan_session((a, b, extension)))
        self.assertEqual([len(first), len(second), len(third)], [1, 1, 0])
        self.assertEqual(first[0].mode, Mode.MANUAL)
        self.assertFalse(first[0].evidence.changes)
        self.assertEqual(list(Engine((rule,), {"R025": Mode.IGNORE}).scan_session((a, b))), [(), ()])


class EmailTests(FieldRulesTest):
    def setUp(self):
        self.rules = email.build_rules()

    def test_r026_r027_r028_only_safe_syntax_and_provider_case(self):
        self.proposal(self.rules, "R026", ["Avery+Tag@GMAIL.COM"], "EMAIL:  Avery+Tag@GMAIL.COM ")
        self.proposal(self.rules, "R027", ["Avery+Tag@gmail.com"], "EMAIL:Avery+Tag@GMAIL.COM")
        self.proposal(self.rules, "R028", ["avery+Tag@gmail.com"], "EMAIL:Avery+Tag@gmail.com")
        self.proposal(self.rules, "R028", ["avery+Tag@example.invalid"], "EMAIL:Avery+Tag@example.invalid",
                      mode=Mode.APPROVAL)
        self.absent(self.rules, "R028", "EMAIL:avery+Tag@gmail.com")
        self.absent(self.rules, "R027", 'EMAIL:"Avery Example"@Example.INVALID')

    def test_r029_domain_corrections_stay_within_safe_confidence(self):
        for name in ("hotmail", "gmail", "outlook", "icloud"):
            with self.subTest(name=name):
                self.proposal(self.rules, "R029", [f"Avery+Tag@{name}.com"], f"EMAIL:Avery+Tag@{name}.con")
        self.proposal(self.rules, "R029", ["avery@gmail.com"], "EMAIL:avery@gmial.com", mode=Mode.APPROVAL)
        self.proposal(self.rules, "R029", ["avery@example.invalid"], "EMAIL:avery@exampel.invalid",
                      "EMAIL:avery@example.invalid", "EMAIL:second@example.invalid", mode=Mode.APPROVAL)
        for domain in ("gmail.co", "hotmail.co.uk", "outlook.fr", "googlemail.com", "exampel.invalid"):
            self.absent(self.rules, "R029", f"EMAIL:avery@{domain}")

    def test_r030_r031_and_r032_require_corroboration_or_clear_spacing(self):
        self.proposal(self.rules, "R030", ["avery@example.invalid"],
                      "EMAIL:averyexample.invalid", "EMAIL:avery@example.invalid", mode=Mode.APPROVAL)
        self.absent(self.rules, "R030", "EMAIL:averyexample.invalid")
        self.proposal(self.rules, "R031", ["avery@gmail.com"], "EMAIL:avery@gmail", mode=Mode.APPROVAL)
        self.absent(self.rules, "R031", "EMAIL:avery@unknown")
        self.proposal(self.rules, "R032", ["Avery+Tag@example.invalid"], "EMAIL:Avery+Tag @ example . invalid")
        self.absent(self.rules, "R032", "EMAIL:Avery Example@example.invalid")
        self.absent(self.rules, "R032", "EMAIL:Avery@exa mple.invalid")

    def test_r033_r034_duplicate_labels_and_alias_preservation(self):
        a = "EMAIL;TYPE=HOME:Avery+Tag@gmail.com"
        b = "EMAIL;TYPE=HOME:avery+Tag@GMAIL.COM"
        self.proposal(self.rules, "R033", [None], a, b)
        self.absent(self.rules, "R033", a, b.replace("+Tag", "+tag"))
        self.absent(self.rules, "R033", a.replace("gmail.com", "example.invalid"), b.replace("GMAIL.COM", "EXAMPLE.INVALID"))
        self.absent(self.rules, "R033", a, b.replace("HOME", "HOME;PREF=1"))
        decision, = scan(self.rules, "R034", a, b.replace("HOME", "WORK"))
        self.assertEqual(decision.mode, Mode.APPROVAL)
        self.assertIn("retain-both", decision.evidence.choices)

    def test_r035_r036_r037_r038_and_r040(self):
        self.proposal(self.rules, "R035", ["avery@example.invalid", "north@example.invalid"],
                      r"EMAIL:avery@example.invalid\,north@example.invalid", mode=Mode.APPROVAL)
        self.manual(self.rules, "R035", r"item1.EMAIL:avery@example.invalid\,north@example.invalid")
        self.proposal(self.rules, "R036", ["avery@example.invalid"],
                      r"NOTE:Keep context\nEmail: avery@example.invalid", mode=Mode.APPROVAL)
        self.absent(self.rules, "R036", "NOTE:Keep avery@example.invalid for later")
        change, = scan(self.rules, "R037", "EMAIL;TYPE=business,Custom:avery@example.invalid")[0].evidence.changes
        self.assertEqual(change.parameters, (("TYPE", "WORK,Custom"),))
        self.manual(self.rules, "R038", "EMAIL:avery@@example.invalid")
        self.manual(self.rules, "R038", 'EMAIL:"Avery Example"@example.invalid')
        self.manual(self.rules, "R038", "EMAIL:Åsa@example.invalid")
        self.assertEqual(list(Engine(self.rules).scan(card("EMAIL:"))), [])

    def test_r039_shared_email_never_ignores_custom_case_or_aliases(self):
        rule = next(rule for rule in self.rules if rule.id == "R039")
        a = card("EMAIL:Avery+Tag@GMAIL.COM")
        b = card("EMAIL:avery+Tag@gmail.com")
        c = card("EMAIL:avery+tag@gmail.com")
        self.assertEqual([len(items) for items in Engine((rule,)).scan_session((a, b, c))], [1, 1, 0])
        a = card("EMAIL:Avery@example.invalid")
        b = card("EMAIL:avery@example.invalid")
        self.assertEqual(list(Engine((rule,)).scan_session((a, b))), [(), ()])


class PostalTests(FieldRulesTest):
    def setUp(self):
        self.rules = postal.build_rules()

    def test_r060_r061_r062_r063_spacing_casing_suffix_and_direction(self):
        self.proposal(self.rules, "R060", [";;12 Example Street;Victoria;BC;V8V 1A1;Canada"],
                      "ADR:;;12  Example Street; Victoria ;BC;V8V 1A1;Canada")
        self.manual(self.rules, "R061", "ADR:;;12 EXAMPLE ST;Victoria;BC;V8V 1A1;Canada")
        self.absent(self.rules, "R061", "ADR:;;12 ÉRABLE;MONTRÉAL;QC;H2X 1A1;Canada")
        self.proposal(self.rules, "R062", [";;12 Example CRT NW;Regina;SK;S4P 1A1;Canada"],
                      "ADR:;;12 Example Court NW;Regina;SK;S4P 1A1;Canada")
        self.proposal(self.rules, "R062", [";;12 Example CT;Boston;MA;02139;US"],
                      "ADR:;;12 Example Court;Boston;MA;02139;US")
        self.proposal(self.rules, "R063", [";;12 Example St NW;Boston;MA;02139;US"],
                      "ADR:;;12 Example St Northwest;Boston;MA;02139;US")
        self.absent(self.rules, "R063", "ADR:;;12 North St;Boston;MA;02139;US")

    def test_r061_does_not_guess_acronyms_or_proper_name_casing(self):
        self.manual(self.rules, "R061", "ADR:;;12 MCDONALD ST;NYC;NY;10001;US")
        self.manual(self.rules, "R061", "ADR:;;12 NASA ST;UPPER EXAMPLE;MA;02139;US")
        for address in (
            "ADR:;;12 NYC ST;NYC;NY;10001;US",
            "ADR:;;12 McDonald St;Example Town;ON;M5V 2T6;Canada",
            "ADR:;;12 ÉRABLE ST;TŁĮCHǪ;NT;X0E 1A1;Canada",
            "ADR;LANGUAGE=fr:;;12 EXEMPLE ST;EXEMPLE NORD;NB;E1A 1A1;Canada",
        ):
            with self.subTest(address=address):
                self.absent(self.rules, "R061", address)

    def test_r064_r065_r066_r067_and_format_preferences(self):
        self.proposal(self.rules, "R064", [";;12 Example St;Victoria;BC;V8V 1A1;Canada"],
                      "ADR:;;12 Example St;Victoria;British Columbia;V8V 1A1;Canada")
        self.proposal(self.rules, "R065", [";;12 Example St;Boston;MA;02139;US"],
                      "ADR:;;12 Example St;Boston;Massachusetts;02139;US")
        self.proposal(self.rules, "R066", [";;12 Example St;Victoria;BC;V8V 1A1;CA"],
                      "ADR:;;12 Example St;Victoria;BC;v8v1a1;CA")
        self.proposal(self.rules, "R067", [";;12 Example St;Boston;MA;02139-0123;US"],
                      "ADR:;;12 Example St;Boston;MA;021390123;US")
        full = postal.build_rules(postal.Style.FULL, postal.Style.FULL)
        self.proposal(full, "R065", [";;12 Example St;Boston;Massachusetts;02139;US"],
                      "ADR:;;12 Example St;Boston;MA;02139;US")
        self.proposal(full, "R062", [";;12 Example Street;Boston;MA;02139;US"],
                      "ADR:;;12 Example ST;Boston;MA;02139;US")
        self.absent(self.rules, "R067", "ADR:;;12 Example St;Boston;MA;2139;US")

    def test_r068_r069_r070_and_r071_country_and_postal_evidence(self):
        self.proposal(self.rules, "R068", [";;12 Example St;Victoria;BC;V8V 1A1;Canada"],
                      "ADR:;;12 Example St;Victoria;BC;V8V 1A1;")
        self.proposal(self.rules, "R069", [";;12 Example St;Boston;MA;02139;United States"],
                      "ADR:;;12 Example St;Boston;MA;02139;USA")
        self.manual(self.rules, "R070", "ADR:;;12 Example St;Victoria;BC;H2X 1A1;Canada")
        self.manual(self.rules, "R070", "ADR:;;12 Example St;Victoria;BC;02139;US")
        self.manual(self.rules, "R071", "ADR:;;12 Example St;Boston;MA;2139;US")
        self.absent(self.rules, "R071", "ADR:;;12 Example St;Toronto;ON;m5v2t6;CA")
        self.absent(self.rules, "R068", "ADR:;;12 Example St;Victoria;BC;;")
        self.absent(self.rules, "R068", "ADR:;;12 Example St;Victoria;BC;H2X 1A1;")

    def test_r072_r073_r074_and_r075_only_move_known_values(self):
        self.proposal(self.rules, "R072", [";;12 Example Street;Boston;MA;02139;US"],
                      r"ADR:;;12 Example Street\, Boston\, MA 02139;;;;US")
        self.manual(self.rules, "R072", r"ADR:;;12 Example St\, Springfield;;;;US")
        self.proposal(self.rules, "R073", [";Apt 04;12 Example St;Boston;MA;02139;US"],
                      "ADR:;;12 Example St Apt 04;Boston;MA;02139;US", mode=Mode.APPROVAL)
        self.manual(self.rules, "R073", "ADR:;Unit 05;12 Example St Apt 04;Boston;MA;02139;US")
        self.proposal(self.rules, "R074", [";;12 Example St;Boston;MA;02139;US"],
                      "ADR:;;12 Example St;Boston;02139;MA;US")
        self.manual(self.rules, "R074", "ADR:;;12 Example St;Springfield;;02139;US")
        self.proposal(self.rules, "R075", [";;12 Example St;Boston;MA;02139;US"],
                      r"NOTE:Retain source\nAddress: 12 Example St\, Boston\, MA 02139\, US", mode=Mode.APPROVAL)
        self.absent(self.rules, "R075", "NOTE:See Avery at the station")

    def test_r076_r077_r078_r082_and_preservation_rules(self):
        a = "ADR;TYPE=HOME:;;12 Example St;Victoria;BC;V8V 1A1;CA"
        b = "ADR;TYPE=HOME:;;12 Example St;Victoria;British Columbia;V8V1A1;Canada"
        self.proposal(self.rules, "R076", [None], a, b)
        choice, = scan(self.rules, "R077", a, b.replace("HOME", "WORK"))
        self.assertEqual(choice.mode, Mode.APPROVAL)
        self.assertFalse(choice.evidence.changes)
        self.absent(self.rules, "R076", a, "item1." + b)
        self.absent(self.rules, "R076", a, b.replace(";;12", ";Apt 04;12"))
        self.manual(self.rules, "R078", "ADR:;;12 Example St;Victoria;BC;;CA")
        change, = scan(self.rules, "R082", a.replace("HOME", "business,Custom"))[0].evidence.changes
        self.assertEqual(change.parameters, (("TYPE", "WORK,Custom"),))
        for value in ("ADR:; ;PO Box 10;Victoria;BC;V8V1A1;CA",
                      "ADR:;;RR 2;Victoria;BC;V8V1A1;CA",
                      "ADR:;; 12 Rue Exemple ;Paris;;75001;France"):
            self.assertEqual(list(Engine(self.rules).scan(card(value))), [])
        self.assertEqual(list(Engine(self.rules).scan(card())), [])

    def test_r083_shared_postal_address_is_not_a_contact_warning(self):
        a = card("ADR:;;12 Example ST;Boston;MA;02139;United States")
        self.assertEqual(list(Engine(self.rules).scan_session((a, a))), [(), ()])


class ModeRegressionTests(unittest.TestCase):
    def test_approval_escalation_and_manual_or_ignore_overrides(self):
        rules = email.build_rules()
        a = "EMAIL:Avery@example.invalid"
        self.assertEqual(scan(rules, "R028", a, mode=Mode.AUTOMATIC)[0].mode, Mode.APPROVAL)
        self.assertFalse(scan(rules, "R028", a, mode=Mode.MANUAL)[0].evidence.changes)
        self.assertEqual(scan(rules, "R028", a, mode=Mode.IGNORE), [])
