"""Offline phone cleanup backed by libphonenumber numbering-plan metadata."""

import re
from dataclasses import dataclass
from enum import StrEnum

import phonenumbers as phone

from .address_rules import phone_country_evidence
from .cleanup import Confidence, Mode, Rule, SharedRule
from .contact_fields import Entry, duplicates, entries, finding, labeled_notes, labels, split_finding, unescape
from .vcf import Card

_MAIN = re.compile(r"\+?(?:[0-9]|[0-9(][0-9 .()\-]*[0-9)])")
_VANITY = re.compile(r"\+?[0-9(][0-9 .()\-]*[A-Za-z]{2}[A-Za-z0-9-]*")
_EXTENSION = re.compile(r"(?:[ ]*(?:ext\.?|x|#)[ ]*|;ext=)([0-9]{1,20})$", re.I)
_SEPARATOR = re.compile(r"\s*[,;\n]\s*| +/ +")
_FOREIGN_ALIASES = {"UNITED KINGDOM": "GB", "UK": "GB", "FRANCE": "FR", "GERMANY": "DE",
                    "AUSTRALIA": "AU", "MEXICO": "MX", "JAPAN": "JP", "INDIA": "IN"}
_GEOGRAPHIC = {phone.PhoneNumberType.FIXED_LINE, phone.PhoneNumberType.MOBILE,
               phone.PhoneNumberType.FIXED_LINE_OR_MOBILE}


class Format(StrEnum):
    INTERNATIONAL = "international"
    E164 = "e164"


def scan_region(value: str) -> str:
    code = value.upper()
    if code not in phone.SUPPORTED_REGIONS:
        raise ValueError("Use a supported two-letter phone region code.")
    return code

@dataclass(frozen=True, slots=True)
class DialString:
    body: str
    extension: str
    suffix: str
    uri: bool

    @property
    def digits(self) -> str:
        return re.sub(r"[^0-9]", "", self.body)

    @property
    def dialing_prefix(self) -> bool:
        return not self.body.startswith("+") and self.digits.startswith(("00", "011"))


def dial_string(text: str) -> DialString | None:
    text = text.strip(" ")
    if not text or len(text) > 250:
        return None
    uri = text[:4].lower() == "tel:"
    value = text[4:] if uri else text
    match = _EXTENSION.search(value)
    body = value[:match.start()] if match else value
    if not _MAIN.fullmatch(body) or (uri and match and not match[0].lower().startswith(";ext=")):
        return None
    # Reject malformed parentheses instead of letting the parser discard them.
    if not re.fullmatch(r"\+?(?:[0-9 .-]|\([0-9]+\))+", body):
        return None
    return DialString(body, match[1] if match else "", match[0] if match else "", uri)


def _parse(value: str, region: str | None = None, *, keep_raw_input: bool = False):
    try:
        return phone.parse(value, region, keep_raw_input=keep_raw_input)
    except phone.NumberParseException:
        return None


def _identity(number, dial: DialString) -> str:
    return phone.format_number(number, phone.PhoneNumberFormat.E164) + (
        f";ext={dial.extension}" if dial.extension else ""
    )


def _explicit(dial: DialString):
    if not dial.body.startswith("+"):
        return None
    number = _parse(dial.body)
    if (number and phone.is_valid_number(number)
            and phone.format_number(number, phone.PhoneNumberFormat.E164)[1:] == dial.digits):
        return number
    return None


def _national(dial: DialString, region: str | None):
    if not region:
        return None
    number = _parse(dial.body, region, keep_raw_input=True)
    if (not number or not phone.is_valid_number_for_region(number, region)
            or number.extension or number.preferred_domestic_carrier_code):
        return None
    source = number.country_code_source
    if source == phone.CountryCodeSource.FROM_NUMBER_WITHOUT_PLUS_SIGN:
        if phone.format_number(number, phone.PhoneNumberFormat.E164)[1:] == dial.digits:
            return number
        return None
    if source != phone.CountryCodeSource.FROM_DEFAULT_COUNTRY:
        return None
    significant = phone.national_significant_number(number)
    if dial.digits == significant:
        return number
    metadata = phone.PhoneMetadata.metadata_for_region(region)
    trunk = metadata.national_prefix if metadata else None
    # Parsing can strip more than a trunk prefix. Only accept a literal trunk
    # plus the unchanged significant digits, confirmed by national formatting.
    if trunk and re.fullmatch(r"[0-9]+", trunk) and dial.digits == trunk + significant:
        formatted = phone.format_number(number, phone.PhoneNumberFormat.NATIONAL)
        if re.sub(r"[^0-9]", "", formatted) == dial.digits:
            return number
    return None


def _nanp(dial: DialString, *, geographic: bool = True):
    digits = dial.digits
    if len(digits) == 10:
        digits = "1" + digits
    elif len(digits) != 11 or not digits.startswith("1"):
        return None
    number = _parse("+" + digits)
    if (not number or not phone.is_valid_number(number)
            or phone.format_number(number, phone.PhoneNumberFormat.E164)[1:] != digits):
        return None
    if not geographic:
        return number
    if phone.number_type(number) not in _GEOGRAPHIC:
        return None
    region = phone.region_code_for_number(number)
    if region and phone.is_valid_number_for_region(number, region):
        return number


def _format(number, dial: DialString, style: Format) -> str:
    if dial.uri:
        return phone.format_number(number, phone.PhoneNumberFormat.RFC3966) + dial.suffix
    if style == Format.E164:
        return phone.format_number(number, phone.PhoneNumberFormat.E164) + dial.suffix
    return phone.format_number(number, phone.PhoneNumberFormat.INTERNATIONAL).replace("-", " ") + dial.suffix


@dataclass(frozen=True, slots=True)
class PhoneEntry:
    entry: Entry
    dial: DialString | None
    explicit: phone.PhoneNumber | None
    inferred: phone.PhoneNumber | None
    recommended: phone.PhoneNumber | None
    combined: tuple[str, ...]
    vanity: str | None
    vanity_like: bool
    dialing_prefix: bool
    has_region: bool

    @property
    def identity(self) -> str | None:
        number = self.explicit or self.inferred
        return _identity(number, self.dial) if number else None


def _segments(raw: str) -> tuple[str, ...]:
    text = unescape(raw)
    if text.lower().startswith("tel:") or not _SEPARATOR.search(text):
        return ()
    parts = tuple(part.strip(" ") for part in _SEPARATOR.split(text))
    if len(parts) <= 20 and all(
        (dial := dial_string(part)) and len(dial.digits) >= 7 for part in parts
    ):
        return parts
    return ()


def _has_dialing_prefix(dial: DialString, international_prefix: re.Pattern[str] | None) -> bool:
    return not dial.body.startswith("+") and (
        dial.dialing_prefix or bool(international_prefix and international_prefix.match(dial.digits))
    )


def _vanity(raw: str, regions: set[str], region: str | None,
            international_prefix: re.Pattern[str] | None) -> tuple[bool, str | None]:
    text = raw.strip(" ")
    if len(text) > 250:
        return False, None
    uri = text[:4].lower() == "tel:"
    value = text[4:] if uri else text
    extension = _EXTENSION.search(value)
    body, suffix = (value[:extension.start()], extension[0]) if extension else (value, "")
    if not _VANITY.match(body):
        return False, None
    if uri or not _VANITY.fullmatch(body) or (
        suffix and (suffix.lstrip().startswith("#") or (body[-1].isalpha() and suffix[0].isalpha()))
    ):
        return True, None
    converted = phone.convert_alpha_characters_in_number(body)
    # Conversion may change only ASCII letters, one keypad digit per letter.
    if len(converted) != len(body) or any(
        after not in "0123456789" if before.isalpha() else after != before
        for before, after in zip(body, converted, strict=True)
    ):
        return True, None
    candidate = converted + suffix
    dial = dial_string(candidate)
    if (not dial or dial.body != converted or dial.suffix != suffix
            or dial.extension != (extension[1] if extension else "") or _has_dialing_prefix(dial, international_prefix)):
        return True, None
    if dial.body.startswith("+"):
        valid = _explicit(dial)
    elif region:
        valid = _national(dial, region)
    else:
        valid = _nanp(dial, geographic=False) if not regions else None
    return True, candidate if valid else None


def _fallback_number(dial, alternate_regions):
    matches = {}
    for region in alternate_regions:
        metadata = phone.PhoneMetadata.metadata_for_region(region)
        prefix = re.compile(metadata.international_prefix) if metadata and metadata.international_prefix else None
        if _has_dialing_prefix(dial, prefix):
            return None
        if number := _national(dial, region):
            matches[phone.format_number(number, phone.PhoneNumberFormat.E164)] = number
    return next(iter(matches.values())) if len(matches) == 1 else None


def _context(card: Card, preferred_region: str | None, alternate_regions=()) -> tuple[PhoneEntry, ...]:
    regions = {_FOREIGN_ALIASES.get(code, code) for code in phone_country_evidence(card)}
    has_card_region = bool(regions)
    rows = []
    if preferred_region:
        regions.add(preferred_region)
    region = next(iter(regions)) if len(regions) == 1 else None
    metadata = phone.PhoneMetadata.metadata_for_region(region) if region else None
    international_prefix = re.compile(metadata.international_prefix) if metadata and metadata.international_prefix else None
    for entry in entries(card, "TEL"):
        if not entry.text.strip():
            continue
        dial = dial_string(entry.text)
        explicit = _explicit(dial) if dial else None
        dialing_prefix = bool(dial and _has_dialing_prefix(dial, international_prefix))
        inferred = recommended = None
        if dial and not dial.body.startswith("+") and not dialing_prefix and not dial.uri:
            candidate = _nanp(dial)
            if candidate and (not regions or regions == {phone.region_code_for_number(candidate)}):
                inferred = candidate
            elif not candidate:
                recommended = _national(dial, region)
                if recommended is None and not has_card_region:
                    recommended = _fallback_number(dial, alternate_regions)
        combined = _segments(entry.text) if not dial else ()
        vanity_like, vanity = (_vanity(entry.text, regions, region, international_prefix)
                               if not dial and not combined else (False, None))
        rows.append(PhoneEntry(entry, dial, explicit, inferred, recommended, combined, vanity, vanity_like,
                              dialing_prefix, bool(metadata)))
    return tuple(rows)


def _missing_code(rows, style):
    for row in rows:
        if not row.dial or row.dial.body.startswith("+") or row.dialing_prefix:
            continue
        number = row.inferred or row.recommended
        formatted = _format(number, row.dial, style) if number else None
        checked = dial_string(formatted) if formatted else None
        preserves_dialing = (
            checked and checked.body.startswith("+")
            and checked.digits == phone.format_number(number, phone.PhoneNumberFormat.E164)[1:]
            and checked.extension == row.dial.extension and checked.suffix == row.dial.suffix
        )
        if not preserves_dialing:
            yield finding("A country code cannot be added without resolving the dialed digits or country evidence.",
                          fields=(row.entry.field,), confidence=Confidence.LOW)
        elif row.inferred:
            yield finding(
                "Bundled numbering metadata identifies a valid geographic NANP number with no conflicting country evidence.",
                row.entry.edit(formatted),
            )
        else:
            yield finding("A single local country context supports an international number. Confirm the country code.",
                          row.entry.edit(formatted),
                          minimum=Mode.APPROVAL, confidence=Confidence.MEDIUM)


def _formatting(rows, style):
    for row in rows:
        if row.explicit:
            candidate = _format(row.explicit, row.dial, style)
            if candidate != row.entry.text:
                yield finding("International formatting preserves the calling code, digits, and extension.",
                              row.entry.edit(candidate))


def _prefix(rows):
    for row in rows:
        if row.dialing_prefix:
            yield finding("A dialing prefix needs the originating country to interpret it safely.", fields=(row.entry.field,))


def _invalid_length(rows):
    for row in rows:
        d = row.dial
        if not d or row.dialing_prefix or row.explicit or row.inferred or row.recommended:
            continue
        if d.body.startswith("+") or row.has_region or len(d.digits) < 7 or len(d.digits) > 15:
            yield finding("The complete number cannot be validated without changing digits or confirming the country.",
                          fields=(row.entry.field,), confidence=Confidence.MEDIUM)


def _extensions(rows):
    for row in rows:
        if not row.explicit or not row.dial.extension or row.dial.uri:
            continue
        match = _EXTENSION.search(row.entry.text.rstrip(" "))
        if match and match[0] != " ext. " + row.dial.extension:
            candidate = row.entry.text[:match.start()] + " ext. " + row.dial.extension
            yield finding("The validated calling code supports consistent extension notation while preserving its digits.",
                          row.entry.edit(candidate))


def _split(rows):
    for row in rows:
        if row.combined:
            yield split_finding(row.entry, list(row.combined),
                                "Explicit delimiters separate several telephone values. Approve each resulting field.")


def _note_value(value: str) -> str | None:
    dial = dial_string(value)
    return value if dial and (_explicit(dial) or (not dial.dialing_prefix and _nanp(dial))) else None


def _alpha(rows):
    for row in rows:
        if row.vanity:
            yield finding("A vanity pattern can be converted with the standard telephone keypad mapping.",
                          row.entry.edit(row.vanity), confidence=Confidence.MEDIUM)
        elif row.vanity_like:
            yield finding("The vanity dialing sequence or extension cannot be verified safely.",
                          fields=(row.entry.field,), confidence=Confidence.LOW)


def _invalid(rows):
    for row in rows:
        if not row.dial and not row.combined and not row.vanity_like:
            yield finding("The phone field contains unsupported or non-telephone text.", fields=(row.entry.field,))


def build_rules(style=Format.INTERNATIONAL, region: str | None = None, alternate_regions=()) -> tuple[Rule | SharedRule, ...]:
    def prepare(card):
        return _context(card, region, alternate_regions)

    def rule(id, mode, evaluate):
        return Rule(id, mode, evaluate, prepare=prepare)

    def keyed(card):
        for row in prepare(card):
            if row.identity:
                yield row.identity, row.entry.field

    return (
        # R011 approves inferred non-NANP cases even though unambiguous NANP is eligible for A.
        rule("R011", Mode.AUTOMATIC, lambda rows: _missing_code(rows, style)),
        rule("R012", Mode.AUTOMATIC, lambda rows: _formatting(rows, style)),
        rule("R013", Mode.MANUAL, _prefix),
        rule("R015", Mode.MANUAL, _invalid_length),
        rule("R016", Mode.AUTOMATIC, lambda rows: duplicates((row.entry, row.identity) for row in rows)),
        rule("R017", Mode.APPROVAL, lambda rows: duplicates(
            ((row.entry, row.identity) for row in rows), labels_differ=True)),
        rule("R018", Mode.AUTOMATIC, _extensions),
        rule("R019", Mode.APPROVAL, _split),
        Rule("R020", Mode.APPROVAL, lambda card: labeled_notes(card, r"(?:phone(?: number)?|tel(?:ephone)?)", "TEL", _note_value)),
        Rule("R021", Mode.AUTOMATIC, lambda card: labels(entries(card, "TEL"))),
        rule("R022", Mode.APPROVAL, _alpha),
        rule("R023", Mode.MANUAL, _invalid),
        SharedRule("R025", Mode.MANUAL, keyed,
                   "An equivalent phone and extension occur on another contact. Keep the records independent."),
        Rule("R120", Mode.AUTOMATIC, lambda card: labels(
            (row.entry for row in prepare(card) if row.explicit or row.inferred or row.recommended),
            mobile_default=True, legacy=card.version == "2.1")),
    )
