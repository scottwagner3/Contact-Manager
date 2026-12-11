import base64
import unittest

from contact_manager import name_rules, organization_rules, remaining_rules
from contact_manager.cleanup import CleanupError, Engine, Mode
from contact_manager.vcf import inspect

from test_name_rules import vcard


class Batch3CTests(unittest.TestCase):
    rules = name_rules.build_rules() + organization_rules.build_rules() + remaining_rules.build_rules()

    def findings(self, source, *ids, overrides=None):
        parsed = inspect(source)
        self.assertTrue(parsed.exportable, parsed.issues)
        selected = [rule for rule in self.rules if rule.id in ids] if ids else self.rules
        return list(Engine(selected, overrides).scan(parsed.cards[0]))

    def assert_changes(self, rule_id, source, expected, mode=Mode.APPROVAL):
        findings = self.findings(source, rule_id)
        self.assertEqual(len(findings), 1, findings)
        result, = findings
        self.assertEqual(result.mode, mode)
        self.assertTrue(result.evidence.reason)
        self.assertEqual([(change.field.name, change.after) for change in result.evidence.changes], expected)
        return result.evidence

    def test_explicit_business_names_preserve_display_and_person_components(self):
        cases = (
            ("R042", "Cedar Lantern;;;;", "Cedar Lantern", ["KIND:org"], "Cedar Lantern", ";;;;"),
            ("R042", "Organization: Cedar Lantern;;;;", "Organization: Cedar Lantern", [], "Cedar Lantern", ";;;;"),
            ("R043", "Cedar Lantern Ltd.;;;;", "Cedar Lantern Ltd.", [], "Cedar Lantern Ltd.", ";;;;"),
            ("R044", "Lantern LLC;Cedar;;;", "Cedar Lantern LLC", ["KIND:org"], "Cedar Lantern LLC", ";;;;"),
            ("R045", ";Avery North at Cedar Lantern Inc.;;;", "Avery North", [], "Cedar Lantern Inc.", ";Avery North;;;"),
            ("R046", "Cedar Lantern Ltd.;Avery;;;", "Avery", [], "Cedar Lantern Ltd.", ";Avery;;;"),
        )
        for rule, name, fn, properties, org, personal in cases:
            with self.subTest(rule=rule, name=name):
                self.assert_changes(rule, vcard(name, fn, *properties, version="4.0"), [("ORG", org), ("N", personal)])

    def test_conflicts_and_ambiguous_business_markers_do_not_move_names(self):
        cases = (
            vcard("Lantern LLC;Cedar;;;", "Cedar Lantern LLC"),
            vcard("Cedar Lantern Ltd.;;;;", "Cedar Lantern Ltd.", "KIND:individual", version="4.0"),
            vcard(";Dr. Avery at Cedar Lantern Inc.;;;", "Dr. Avery at Cedar Lantern Inc."),
            vcard("Cedar Lantern Ltd.;;Middle;;", "Cedar Lantern Ltd."),
        )
        for source in cases:
            findings = self.findings(source, "R042", "R043", "R044", "R045", "R046", "R056")
            self.assertEqual([(result.rule_id, result.mode) for result in findings], [("R056", Mode.MANUAL)])
            self.assertFalse(findings[0].evidence.changes)
        for prop in ("ORG:Existing;Department", "ORG:;Department", "ORG;TYPE=work:", "item1.ORG:"):
            source = vcard("Cedar Lantern Ltd.;;;;", "Cedar Lantern Ltd.", prop)
            self.assert_changes("R043", source, [], Mode.MANUAL)
        person = vcard("North;Avery;;;", "Avery North", "ORG:North")
        self.assertFalse(self.findings(person, "R042", "R043", "R044", "R045", "R046", "R056"))

    def test_organization_only_exemption_and_existing_name_preservation(self):
        source = vcard(";;;;", "Cedar Lantern", "ORG:Cedar Lantern;Operations")
        self.assertFalse(self.findings(source, "R009"))
        explicit = vcard("Cedar Lantern Inc.;;;;", "Cedar Lantern Inc.", "KIND:org",
                         "ORG:Cedar Lantern Inc.;Operations", version="4.0")
        self.assertFalse(self.findings(explicit, "R043"))
        self.assert_changes("R047", explicit, [("N", ";;;;")])
        person = vcard("North;Avery;;;", "Avery North", "ORG:Avery North")
        self.assertFalse(self.findings(person, "R047"))

    def test_title_department_and_location_proposals_are_bounded(self):
        name = "North;Avery — Title: Lead Engineer;;;"
        self.assert_changes("R048", vcard(name, "Avery North"), [("TITLE", "Lead Engineer"), ("N", "North;Avery;;;")])
        self.assert_changes("R048", vcard(name, "Avery North", "TITLE:Existing Title"), [], Mode.MANUAL)
        self.assertFalse(self.findings(vcard("North;Avery;;Dr.;", "Dr. Avery North"), "R048"))
        org = "ORG:Cedar Lantern;Division;Department: Fabrication"
        self.assert_changes("R049", vcard("North;Avery;;;", "Avery North", org),
                            [("ORG", "Cedar Lantern;Division;Fabrication")])
        self.assert_changes("R049", vcard("North;Avery;;;", "Avery North", "item1." + org), [], Mode.MANUAL)
        self.assertFalse(self.findings(vcard("North;Avery;;;", "Avery North", "ORG:Cedar Lantern;Operations"), "R049"))
        branch = "ORG:Cedar Lantern (Location: Syntheticville);Operations"
        source = vcard(";;;;", "Cedar Lantern", branch, "ADR:;;1 Example St;Syntheticville;SK;S4P 1A1;CA")
        self.assert_changes("R053", source, [("ORG", "Cedar Lantern;Operations")])
        self.assert_changes("R053", vcard(";;;;", "Cedar Lantern", branch), [], Mode.MANUAL)
        self.assertFalse(self.findings(vcard(";;;;", "Cedar Lantern North", "ORG:Cedar Lantern North"), "R053"))

    def test_capitalization_and_spacing_preserve_brand_acronym_legal_spelling_and_units(self):
        source = vcard(";;;;", "eCedar Labs Engineering ltd.", "ORG:eCedar Labs engineering ltd.;ACME")
        self.assert_changes("R050", source, [("ORG", "eCedar Labs Engineering ltd.;ACME")], Mode.AUTOMATIC)
        protected = vcard(";;;;", "Icedar Labs Inc", "ORG:iCedar LABS INC")
        self.assertFalse(self.findings(protected, "R050", "R058"))
        suffix = vcard(";;;;", "Cedar Lantern Company", "ORG:Cedar Lantern company")
        self.assertFalse(self.findings(suffix, "R050"))
        spaced = vcard(";;;;", "eCedar Labs Ltd.", "ORG: eCedar  Labs Ltd.  ")
        self.assert_changes("R058", spaced, [("ORG", "eCedar Labs Ltd.")], Mode.AUTOMATIC)
        for org in ("ORG:eCedar  Labs Ltd.", "ORG: Cedar Lantern; Research ", "item1.ORG: Cedar Lantern "):
            self.assertFalse(self.findings(vcard(";;;;", "Cedar Lantern", org), "R058"))

    def test_domain_inference_is_deterministic_approval_only_and_never_overwrites(self):
        domain = "cedar-lantern-synthetic-fixture.org"
        source = vcard("North;Avery;;;", "Avery North", f"EMAIL:synthetic@{domain.upper()}",
                       f"EMAIL;TYPE=WORK:other@{domain}", "EMAIL:synthetic@proton.me")
        evidence = self.assert_changes("R054", source, [("ORG", "Cedar Lantern Synthetic Fixture")])
        self.assertEqual([(field.name, field.index) for field in evidence.fields], [("EMAIL", 3), ("EMAIL", 4)])
        self.assertEqual(self.findings(source, "R054"), self.findings(source, "R054"))
        with self.assertRaises(CleanupError):
            self.findings(source, "R054", overrides={"R054": Mode.AUTOMATIC})
        self.assertEqual(self.findings(source, "R054", overrides={"R054": Mode.IGNORE}), [])
        conflicts = vcard("North;Avery;;;", "Avery North", f"EMAIL:synthetic@{domain}",
                          "EMAIL:synthetic@maple-synthetic-fixture.net")
        self.assert_changes("R054", conflicts, [], Mode.MANUAL)
        unresolved = vcard("North;Avery;;;", "Avery North", f"EMAIL:synthetic@{domain}",
                           'EMAIL:"display mailbox"@example.org')
        self.assert_changes("R054", unresolved, [], Mode.MANUAL)
        personal = vcard("North;Avery;;;", "Avery N.", "EMAIL:sample@avery-north.org")
        self.assert_changes("R054", personal, [], Mode.MANUAL)
        for prop in ("ORG:Existing;Operations", "ORG:;Operations", "ORG;TYPE=work:",
                     "item1.ORG:", "NOTE:Company: Explicit Synthetic Co."):
            self.assertFalse(self.findings(vcard("North;Avery;;;", "Avery North", f"EMAIL:sample@{domain}", prop), "R054"))

    def test_consumer_isp_and_relay_domains_never_infer(self):
        for domain in ("gmail.com", "yahoo.co.uk", "mail.yahoo.co.uk", "outlook.fr", "icloud.com", "proton.me",
                       "Fastmail.com", "shaw.ca", "t-online.de", "google-mail.com", "inbox-alias.com",
                       "yopmail.com", "bigpond.com", "privaterelay.appleid.com", "simplelogin.com",
                       "zz123-example.org", "mail.cedar-lantern-synthetic-fixture.org", "example.invalid"):
            with self.subTest(domain=domain):
                self.assertFalse(self.findings(vcard("North;Avery;;;", "Avery North", f"EMAIL:sample@{domain}"), "R054"))

    def test_single_word_and_acronym_domain_suggestions_keep_the_whole_token(self):
        for domain, candidate in (("CEDARGROVE.org", "Cedargrove"), ("clover.co.uk", "Clover"),
                                  ("vqr.org", "VQR"), ("avq.ca", "AVQ")):
            with self.subTest(domain=domain):
                source = vcard("North;Avery;;;", "Avery North", f"EMAIL:synthetic@{domain}",
                               "EMAIL:synthetic@bigpond.com", "EMAIL:synthetic@privaterelay.appleid.com")
                evidence = self.assert_changes("R054", source, [("ORG", candidate)])
                self.assertEqual([field.name for field in evidence.fields], ["EMAIL"])
                original = inspect(source).cards[0]
                self.assertFalse(any(prop.name == "ORG" for prop in original.properties))
                self.assertEqual(original.properties[3].text, f"synthetic@{domain}")

    def test_ambiguous_domain_tokens_get_manual_review(self):
        for domain in ("zz.org", "aaa.org", "qvzlm.org", "flint42.org", "xn--clver-qxa.org",
                       "team.clover.org", "clover.invalid", "averynorth.org"):
            with self.subTest(domain=domain):
                source = vcard("North;Avery;;;", "Avery N.", f"EMAIL:synthetic@{domain}")
                self.assert_changes("R054", source, [], Mode.MANUAL)
        conflicting = vcard("North;Avery;;;", "Avery North", "EMAIL:synthetic@cedargrove.org",
                          "EMAIL:synthetic@vqr.org")
        self.assert_changes("R054", conflicting, [], Mode.MANUAL)
        existing = vcard("North;Avery;;;", "Avery North", "EMAIL:synthetic@vqr.org", "ORG:Cedar;Research")
        self.assertFalse(self.findings(existing, "R054"))

    def test_company_note_extraction_requires_explicit_evidence_and_preserves_note(self):
        source = vcard("North;Avery;;;", "Avery North", r"NOTE:Retain this\nCompany: Cedar Lantern\nOriginal detail")
        result = self.assert_changes("R055", source, [("ORG", "Cedar Lantern")])
        self.assertIn("keep-note", result.choices)
        conflicting = vcard("North;Avery;;;", "Avery North", r"NOTE:Company: Cedar Lantern\nOrganization: Maple Lantern")
        self.assert_changes("R055", conflicting, [], Mode.MANUAL)
        prose = vcard("North;Avery;;;", "Avery North", "NOTE:Worked at Cedar Lantern for years")
        self.assertFalse(self.findings(prose, "R055"))

    def test_web_and_social_suggestions_keep_url_exact_and_protect_metadata(self):
        website = "https://example.org/fake?q=%20#part"
        notes = vcard("North;Avery;;;", "Avery North", f"NOTE:Website: {website}\\nSocial profile: {website}/social")
        for rule, url in (("R106", website), ("R117", website + "/social")):
            evidence = self.assert_changes(rule, notes, [("URL", url)])
            self.assertIn("keep-note", evidence.choices)
        source = vcard("North;Avery;;;", "Avery North", f'EMAIL;TYPE="WORK,PREF":{website}')
        evidence = self.assert_changes("R107", source, [("URL", website), ("EMAIL", None)], Mode.AUTOMATIC)
        self.assertEqual(evidence.changes[0].parameters, (("TYPE", '"WORK,PREF"'),))
        for key in ("item1.EMAIL", "EMAIL;TYPE=INTERNET", "EMAIL;ALTID=1"):
            self.assert_changes("R107", vcard("North;Avery;;;", "Avery North", f"{key}:{website}"), [], Mode.MANUAL)
        for value in ("example.org/fake", "https://sample@example.org/fake", "https://example.org:99999/fake", "https://example.org/q%bad%"):
            self.assertFalse(self.findings(vcard("North;Avery;;;", "Avery North", f"EMAIL:{value}", f"NOTE:Website: {value}"),
                                           "R106", "R107"))

    def test_date_validation_preserves_partial_text_and_relationship_properties(self):
        for properties in (("BDAY:--0229", "ANNIVERSARY:20000229T091500Z"),
                           ("BDAY;VALUE=text:early spring", "RELATED:urn:uuid:synthetic", "NOTE:Anniversary: 2000-02-29"),
                           ("BDAY:2000-02", "ANNIVERSARY:---15")):
            source = vcard("North;Avery;;;", "Avery North", *properties, version="4.0")
            self.assertFalse(self.findings(source, "R112", "R113", "R126"))
        for rule, prop in (("R112", "BDAY:03/04/2000"), ("R113", "ANNIVERSARY:20230229"),
                           ("R113", "BDAY:--0230"), ("R113", "BDAY:20200229T2561"),
                           ("R126", "BDAY:20000229,20000301")):
            self.assert_changes(rule, vcard("North;Avery;;;", "Avery North", prop), [], Mode.MANUAL)

    def test_standard_labels_and_conflicts_preserve_custom_metadata(self):
        source = vcard("North;Avery;;;", "Avery North", 'URL;TYPE="office,custom";PREF=1:https://example.org',
                       "item1.URL;TYPE=WORK:https://example.org/second", "item1.X-ABLabel:_$!<Home>!$_")
        normalized = self.assert_changes("R118", source, [("URL", "https://example.org")], Mode.AUTOMATIC)
        self.assertEqual(normalized.changes[0].parameters, (("TYPE", '"WORK,custom"'), ("PREF", "1")))
        self.assert_changes("R121", source, [])
        for standard, label in (("HOME,WORK", "_$!<Home>!$_"), ("WORK", "Private"), ("WORK", "_$!<Work>!$_")):
            mixed = vcard("North;Avery;;;", "Avery North", f"item1.URL;TYPE={standard}:https://example.org",
                           f"item1.X-ABLabel:{label}")
            self.assertFalse(self.findings(mixed, "R118", "R121"))

    def test_optional_and_notes_edits_preserve_meaningful_whitespace_and_empty_metadata(self):
        plain = vcard("North;Avery;;;", "Avery North", "NOTE:Synthetic sentence.   ", "TITLE:",
                      "item1.URL:", "ROLE;TYPE=work:", "X-SYNTHETIC:", r"NOTE:Section\n\n  Indented text  ")
        self.assert_changes("R123", plain, [("NOTE", "Synthetic sentence.")], Mode.AUTOMATIC)
        self.assert_changes("R125", plain, [("TITLE", None)], Mode.AUTOMATIC)
        self.assertFalse(self.findings(vcard("North;Avery;;;", "Avery North", "NOTE:  Indented sample  "), "R123"))

    def test_sparse_records_are_review_only_and_unknown_properties_prevent_empty_classification(self):
        for rule, field in (("R131", "UID:synthetic"), ("R132", "TEL:306-555-0168"),
                            ("R133", "EMAIL:synthetic@example.invalid"), ("R134", "NOTE:Synthetic note")):
            with self.subTest(rule=rule):
                self.assert_changes(rule, vcard(";;;;", None, field, version="2.1"), [], Mode.MANUAL)
                self.assertFalse(self.findings(vcard(";;;;", None, field, "X-SYNTHETIC:", version="2.1"), rule))

    def test_corrupted_text_and_custom_value_review_keep_accents_unknowns_and_lengths(self):
        normal = vcard("Leblanc;Éloïse;;;", "Éloïse Leblanc", "X-SYNTHETIC;LANGUAGE=fr:préservé")
        self.assertFalse(self.findings(normal, "R138", "R152", "R153"))
        corrupted = vcard("North;Avery;;;", "Avery North", "NOTE:Synthetic CafÃ©", "X-SYNTHETIC;TYPE=ONE;TYPE=TWO:keep")
        self.assert_changes("R138", corrupted, [], Mode.MANUAL)
        self.assert_changes("R152", corrupted, [], Mode.MANUAL)
        self.assert_changes("R153", vcard("North;Avery;;;", "Avery North", f'X-SYNTHETIC:{"x" * 4097}'), [], Mode.MANUAL)

    def test_embedded_photo_header_review_preserves_bytes_and_never_fetches_remote(self):
        short = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
        source = vcard("North;Avery;;;", "Avery North", f"PHOTO;ENCODING=b;TYPE=PNG:{short}",
                       "PHOTO;VALUE=URI:https://example.org/synthetic.png")
        evidence = self.assert_changes("R146", source, [])
        self.assertIn("remove-photo-only", evidence.choices)
        self.assertEqual(len(evidence.fields), 1)
        data_uri = vcard("North;Avery;;;", "Avery North", f"PHOTO:data:image/png;base64,{short}", version="4.0")
        self.assert_changes("R146", data_uri, [])
        mismatch = vcard("North;Avery;;;", "Avery North", f"PHOTO;ENCODING=b;TYPE=JPEG:{short}")
        self.assert_changes("R146", mismatch, [], Mode.MANUAL)
        valid = "R0lGODlhAQABAAAAACwAAAAAAQABAAA="
        original = vcard("North;Avery;;;", "Avery North", f"PHOTO;ENCODING=b;TYPE=GIF:{valid}")
        self.assertFalse(self.findings(original, "R146"))
        bad_base64 = inspect(vcard("North;Avery;;;", "Avery North", "PHOTO;ENCODING=b;TYPE=PNG:???"))
        self.assertFalse(bad_base64.exportable)
        self.assertEqual(bad_base64.issues[0].code, "invalid-binary-value")
