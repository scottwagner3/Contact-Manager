import unittest
from pathlib import Path

from contact_manager import vcf

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic" / "mixed.vcf"


def card(*properties: bytes, version: bytes = b"3.0", newline: bytes = b"\r\n") -> bytes:
    return newline.join((
        b"BEGIN:VCARD", b"VERSION:" + version, b"N:Example;Synthetic;;;",
        b"FN:Synthetic Example", *properties, b"END:VCARD", b"",
    ))


class VcfProcessingTests(unittest.TestCase):
    def test_mixed_file_preserves_raw_spans_and_structured_properties(self):
        data = b"\xef\xbb\xbf" + FIXTURE.read_bytes().replace(b"\n", b"\r\n")
        result = vcf.inspect(data)
        self.assertTrue(result.exportable)
        self.assertEqual([entry.version for entry in result.cards], ["2.1", "3.0", "4.0"])
        self.assertEqual({issue.code for issue in result.issues}, {"duplicate-provider-uid", "mixed-versions"})
        self.assertEqual(b"".join(data[item.start:item.end] for item in result.cards), data)
        fields = result.cards[1].properties
        by_name = {field.name: field for field in fields}
        self.assertEqual(by_name["EMAIL"].group, by_name["X-ABLABEL"].group)
        self.assertEqual(by_name["X-FIXTURE"].parameters, (("X-ORIGIN", b'"test;data"'),))
        self.assertEqual([p.parameters for p in fields if p.name == "TEL"], [
            (("TYPE", b"HOME,VOICE"),), (("TYPE", b"WORK"),),
        ])
        self.assertIn(b"\\nLine two\\,", by_name["NOTE"].value)
        self.assertIn(b"folded.", by_name["NOTE"].value)
        self.assertTrue(by_name["PHOTO"].value.startswith(b"iVBOR"))
        self.assertIsNone(by_name["PHOTO"].text)
        vcf.verify_reimport(data, (data,), result.cards)

    def test_supported_legacy_charsets_and_quoted_printable(self):
        data = card(
            b"NOTE;CHARSET=WINDOWS-1252:Legacy \x80",
            b"X-LEGACY;CHARSET=ISO-8859-1;ENCODING=QUOTED-PRINTABLE:Ren=E9=",
            b" Example",
            version=b"2.1",
        )
        result = vcf.inspect(data)
        self.assertTrue(result.exportable, result.issues)
        fields = {prop.name: prop for prop in result.cards[0].properties}
        self.assertEqual(fields["NOTE"].text, "Legacy €")
        self.assertEqual(fields["X-LEGACY"].text, "RenéExample")
        vcf.verify_reimport(data, (data,), result.cards)

    def test_v4_photo_data_and_remote_uri_are_never_rewritten(self):
        data = card(
            b"PHOTO:data:image/png;base64,YWJj",
            b"PHOTO:https://example.invalid/image.png",
            b"BDAY:--0425", version=b"4.0", newline=b"\r",
        )
        result = vcf.inspect(data)
        self.assertTrue(result.exportable)
        self.assertEqual([p.value for p in result.cards[0].properties if p.name == "PHOTO"], [
            b"data:image/png;base64,YWJj", b"https://example.invalid/image.png",
        ])
        vcf.verify_reimport(data, (data,), result.cards)

    def test_bad_framing_and_encoding_block_export(self):
        proper = card()
        cases = {
            "unclosed-record": proper.split(b"END:VCARD")[0],
            "nested-or-unclosed-record": b"BEGIN:VCARD\r\n" + proper,
            "content-outside-record": proper + b"UNEXPECTED",
            "missing-version": proper.replace(b"VERSION:3.0\r\n", b""),
            "duplicate-version": proper.replace(b"VERSION:3.0", b"VERSION:3.0\r\nVERSION:2.1"),
            "invalid-property": card(b"not a property"),
            "orphan-continuation": proper.replace(b"VERSION:3.0", b" VERSION:3.0"),
            "ambiguous-encoding": card(b"NOTE:Legacy \x80"),
            "invalid-quoted-printable": card(b"NOTE;ENCODING=QUOTED-PRINTABLE:=QZ"),
            "invalid-binary-value": card(b"PHOTO;ENCODING=b:!!!"),
            "missing-required-property": proper.replace(b"FN:Synthetic Example\r\n", b""),
        }
        for code, data in cases.items():
            with self.subTest(code=code):
                result = vcf.inspect(data)
                self.assertFalse(result.exportable)
                self.assertIn(code, {issue.code for issue in result.issues})

    def test_export_verification_rejects_absent_modified_or_reordered_records(self):
        a, b = card(b"X-CUSTOM:first"), card(b"X-CUSTOM:second")
        entries = vcf.inspect(a + b).cards
        for candidate in (a, b + a, a.replace(b"first", b"other") + b, a.replace(b"X-CUSTOM", b"NOTE") + b):
            with self.subTest(candidate=candidate), self.assertRaises(vcf.VcfError):
                vcf.verify_reimport(candidate, (a, b), entries)
