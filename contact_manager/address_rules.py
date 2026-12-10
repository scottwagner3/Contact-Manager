"""Canadian and US postal findings using local syntax and region evidence."""

import re
from dataclasses import dataclass
from enum import StrEnum

from .cleanup import Confidence, Mode, Rule
from .contact_fields import Entry, duplicates, entries, finding, labeled_notes, labels, split_value
from .vcf import Card

BOX, UNIT, STREET, CITY, REGION, POSTAL, COUNTRY = range(7)
_CA = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "NT": "Northwest Territories",
    "NU": "Nunavut", "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Quebec",
    "SK": "Saskatchewan", "YT": "Yukon",
}
_US = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}
_REGIONS = {"CA": _CA, "US": _US}
_COUNTRIES = {"US": "United States", "CA": "Canada"}
_COUNTRY_NAMES = {
    "us": "US", "usa": "US", "u.s.": "US", "u.s.a.": "US", "united states": "US",
    "united states of america": "US", "ca": "CA", "can": "CA", "canada": "CA",
}
_REGION_NAMES = {
    country: {variant.casefold(): code for code, name in regions.items() for variant in (code, name)}
    for country, regions in _REGIONS.items()
}
_REGION_NAMES["CA"]["québec"] = "QC"
_FSA = {
    "A": {"NL"}, "B": {"NS"}, "C": {"PE"}, "E": {"NB"}, "GHJ": {"QC"}, "KLMNP": {"ON"},
    "R": {"MB"}, "S": {"SK"}, "T": {"AB"}, "V": {"BC"}, "X": {"NT", "NU"}, "Y": {"YT"},
}
_CA_POSTAL = re.compile(r"([ABCEGHJKLMNPRSTVXY][0-9][ABCEGHJKLMNPRSTVWXYZ])[ ]*([0-9][ABCEGHJKLMNPRSTVWXYZ][0-9])")
_US_POSTAL = re.compile(r"([0-9]{5})(?:[- ]?([0-9]{4}))?")
_RURAL = re.compile(
    r"\b(?:p[. ]?o[. ]? box|post office box|rural route|r[.]?r[.]?(?: *\d+)?|pmb|"
    r"general delivery|site \d+|lot \d+|case postale|hc \d+|apo|fpo|dpo)\b", re.I
)
_CIVIC = re.compile(r"[0-9]+[A-Za-z]?[ ]+\S.+")
_UNIT = re.compile(r"(.+?) +((?:apt\.?|suite|unit) +[A-Za-z0-9-]+|# *[A-Za-z0-9-]+)", re.I)
_US_SUFFIX = {"street": "ST", "avenue": "AVE", "road": "RD", "boulevard": "BLVD", "lane": "LN",
              "drive": "DR", "court": "CT", "place": "PL", "crescent": "CRES", "way": "WAY", "circle": "CIR"}
_CA_SUFFIX = {**_US_SUFFIX, "court": "CRT", "circle": "CIR"}
_DIRECTIONS = {"north": "N", "south": "S", "east": "E", "west": "W",
               "northeast": "NE", "northwest": "NW", "southeast": "SE", "southwest": "SW"}


class Style(StrEnum):
    ABBREVIATED = "abbreviated"
    FULL = "full"


def trim(value: str) -> str:
    if "\\" in value or any(char in value for char in "\t\n\r"):
        return value
    return " ".join(part for part in value.split(" ") if part)


def country_code(value: str) -> str | None:
    return _COUNTRY_NAMES.get(trim(value).casefold())


def region_code(value: str, country: str) -> str | None:
    return _REGION_NAMES[country].get(trim(value).casefold())


def postal(value: str, country: str) -> str | None:
    pattern = _CA_POSTAL if country == "CA" else _US_POSTAL
    match = pattern.fullmatch(trim(value).upper())
    if not match:
        return None
    parts = [piece for piece in match.groups() if piece is not None]
    return (" " if country == "CA" else "-").join(parts)


def _compatible(code: str, zip_code: str, country: str) -> bool:
    return country == "US" or any(zip_code[0] in letters and code in provinces
                                  for letters, provinces in _FSA.items())


def _infer(region: str, zip_code: str) -> str | None:
    for country in _COUNTRIES:
        if (code := region_code(region, country)) and (code_postal := postal(zip_code, country)):
            if _compatible(code, code_postal, country):
                return country
    return None


@dataclass(frozen=True, slots=True)
class PostalEntry:
    entry: Entry
    parts: tuple[str, ...]
    country: str | None
    local_hint: str | None
    conflict: bool
    protected: bool

    @property
    def local(self) -> bool:
        return bool(self.country and not self.conflict and not self.protected)

    def edit(self, position: int, new: str):
        return self.entry.edit(";".join(self.parts[:position] + (new,) + self.parts[position + 1:]))


def context(card: Card) -> tuple[PostalEntry, ...]:
    result = []
    for item in entries(card, "ADR"):
        parts = tuple(split_value(item.text, ";"))
        if len(parts) != 7 or any(len(split_value(part, ",")) != 1 for part in parts):
            continue
        raw_country = trim(parts[COUNTRY])
        declared = country_code(raw_country)
        if raw_country and not declared:
            continue  # Preserve international and unknown conventions.
        region, zip_code = parts[REGION], parts[POSTAL]
        recognized = next((country for country in _COUNTRIES if region_code(region, country)), None)
        resolved = declared or _infer(region, zip_code)
        postal_country = next((country for country in _COUNTRIES if postal(zip_code, country)), None)
        hint = resolved or recognized or postal_country
        code = region_code(region, hint) if hint else None
        conflict = bool(
            (hint and recognized and recognized != hint)
            or (hint and postal_country and postal_country != hint)
            or (hint and code and postal_country == hint and not _compatible(code, postal(zip_code, hint), hint))
        )
        result.append(PostalEntry(item, parts, resolved, hint, conflict,
                                  bool(parts[BOX].strip() or _RURAL.search(parts[STREET]))))
    return tuple(result)


def phone_country_evidence(card: Card) -> set[str]:
    """Use explicit ADR countries and corroborated local region plus postal evidence."""
    evidence = set()
    for item in entries(card, "ADR"):
        parts = split_value(item.text, ";")
        if len(parts) != 7:
            continue
        token = trim(parts[COUNTRY])
        if token:
            code = country_code(token)
            evidence.add(code or token.upper())
            if not code:
                continue  # Other countries can also use five-digit postal codes.
        # Keep independent signals even when they contradict the declared country.
        for country in _COUNTRIES:
            if region_code(parts[REGION], country) or postal(parts[POSTAL], country):
                evidence.add(country)
    return evidence


def _join(parts: tuple[str, ...], index: int, value: str) -> str:
    return ";".join(parts[:index] + (value,) + parts[index + 1:])


def _lexicon(tokens: dict[str, str]) -> dict[str, tuple[str, str]]:
    return {variant: (name, short) for name, short in tokens.items() for variant in (name, short.lower())}


_STREETS = {"US": _lexicon(_US_SUFFIX), "CA": _lexicon(_CA_SUFFIX)}
_COMPASS = _lexicon(_DIRECTIONS)


def _styled(word: str, lexicon: dict[str, tuple[str, str]], style: Style) -> str:
    item = lexicon.get(word.rstrip(".").lower())
    return (item[1] if style == Style.ABBREVIATED else item[0].title()) if item else word


def _street(value: str, country: str, style: Style, *, direction: bool = False) -> str:
    words = trim(value).split(" ")
    if len(words) < 3 or not re.fullmatch(r"[0-9]+[A-Za-z]?", words[0]):
        return value
    trailing_direction = words[-1].rstrip(".").lower() in _COMPASS
    suffix = -2 if trailing_direction else -1
    if len(words) + suffix < 2 or words[suffix].rstrip(".").lower() not in _STREETS[country]:
        return value
    index = -1 if direction else suffix
    if direction and not trailing_direction:
        return value
    updated = _styled(words[index], _COMPASS if direction else _STREETS[country], style)
    if updated == words[index]:
        return value
    # Keep spacing changes separate under R060.
    matches = list(re.finditer(r"[^ ]+", value))
    start, end = matches[index].span()
    return value[:start] + updated + value[end:]


def _case(value: str) -> str:
    if not (value.isupper() or value.islower()):
        return value
    # Preserve accents, hyphens, apostrophes and other potential language conventions.
    if not re.fullmatch(r"[0-9A-Za-z ]+", value):
        return value
    return re.sub(r"[A-Za-z]{3,}", lambda token: token[0].capitalize(), value)


def _local_format(records, index, convert, reason):
    for record in records:
        if record.local:
            before = record.parts[index]
            after = convert(record, before)
            if after is not None and before != after:
                yield finding(reason, record.edit(index, after))


def _spacing(records):
    for record in records:
        if record.local:
            updated = tuple(map(trim, record.parts))
            if updated != record.parts:
                yield finding("ASCII spaces can be normalized in a corroborated US or Canadian address.",
                              record.entry.edit(";".join(updated)))


def _capitalization(records):
    for record in records:
        if not record.local or region_code(record.parts[REGION], record.country) == "QC":
            continue
        if any(key == "LANGUAGE" and value.lower().strip(b'"').split(b"-")[0] != b"en"
               for key, value in record.entry.prop.parameters):
            continue
        before = record.parts[CITY]
        after = _case(before)
        if before != after:
            yield finding("Uniform casing on a simple locality can be normalized without inferring a location.",
                          record.edit(CITY, after))
        street = record.parts[STREET]
        if _CIVIC.fullmatch(street) and not _UNIT.fullmatch(street):
            # Preserve the street suffix and direction for their dedicated rules.
            parts = list(re.finditer(r"[^ ]+", street))
            trailing = 2 if parts[-1][0].rstrip(".").lower() in _COMPASS else 1
            suffix = parts[-trailing]
            if suffix[0].rstrip(".").lower() in _STREETS[record.country]:
                prefix = street[:suffix.start()]
                if _case(prefix) != prefix:
                    yield finding("Uniform casing on a simple street name can be normalized.",
                                  record.edit(STREET, _case(prefix) + street[suffix.start():]))


def _issues(records, kind):
    for record in records:
        if record.protected or not record.local_hint:
            continue
        address = record.parts
        field = (record.entry.field,)
        hint = record.local_hint
        if kind == "conflict" and record.conflict:
            yield finding("Country, province or state, and postal format or Canadian prefix conflict.", fields=field)
        if kind == "invalid" and address[POSTAL].strip() and not postal(address[POSTAL], hint):
            yield finding("The postal code does not match the expected local syntax. Local validation cannot supply a replacement.",
                          fields=field, confidence=Confidence.MEDIUM)
        if kind == "incomplete" and any(address[i].strip() for i in range(7)) and any(
            not address[i].strip() for i in (STREET, CITY, REGION, POSTAL)
        ):
            yield finding("The local address is missing a street, locality, province or state, or postal code.",
                          fields=field, confidence=Confidence.MEDIUM)


def _full_address(value: str, declared: str | None = None) -> tuple[str, ...] | None:
    # Only the explicitly delimited civic, city, region+postal format is supported.
    parts = [trim(part) for part in re.split(r"\\,|,|\\[nN]|\n", value)]
    if len(parts) not in (3, 4):
        return None
    street, city, tail = parts[:3]
    country = country_code(parts[3]) if len(parts) == 4 else declared
    if (len(parts) == 4 and (not country or (declared and country != declared))) or (
        not _CIVIC.fullmatch(street) or _RURAL.search(street) or not city or re.search(r"\d", city)
        or any(";" in component or "\\" in component for component in parts)
    ):
        return None
    for split in re.finditer(" ", tail):
        state, zip_code = tail[:split.start()], tail[split.end():]
        inferred = _infer(state, zip_code)
        if inferred and (not country or inferred == country):
            return "", "", street, city, state, zip_code, parts[3] if len(parts) == 4 else (
                _COUNTRIES[declared] if declared else ""
            )
    return None


def _single_field(records):
    for record in records:
        if record.protected:
            continue
        pieces = [(i, part) for i, part in enumerate(record.parts[:COUNTRY]) if part.strip()]
        if len(pieces) != 1:
            continue
        _, value = pieces[0]
        parsed = _full_address(value, record.country)
        if parsed:
            updated = (*parsed[:COUNTRY], record.parts[COUNTRY] or parsed[COUNTRY])
            yield finding("A delimited civic address has one matching locality, region and postal structure.",
                          record.entry.edit(";".join(updated)))
        elif record.local_hint and ("," in value or "\\n" in value.lower()):
            yield finding("Combined address text has no unambiguous local split.", fields=(record.entry.field,),
                          confidence=Confidence.LOW)


def _misplaced(records):
    for record in records:
        if record.protected:
            continue
        p = record.parts
        swapped = _infer(p[POSTAL], p[REGION])
        declared = country_code(p[COUNTRY])
        if swapped and (not declared or declared == swapped):
            updated = (*p[:REGION], p[POSTAL], p[REGION], p[COUNTRY])
            yield finding("Postal syntax and recognized region names show that the two fields are reversed.",
                          record.entry.edit(";".join(updated)))
        elif p[CITY].strip() and record.local_hint and not region_code(p[REGION], record.local_hint):
            yield finding("Locality alone cannot resolve the missing or unrecognized province or state.",
                          fields=(record.entry.field,), confidence=Confidence.LOW)


def _units(records):
    for record in records:
        if not record.local:
            continue
        match = _UNIT.fullmatch(record.parts[STREET])
        if not match or not _CIVIC.fullmatch(match[1]):
            continue
        if record.parts[UNIT].strip():
            yield finding("An inline unit and an existing unit field both need review.", fields=(record.entry.field,),
                          confidence=Confidence.LOW)
        else:
            # Move the complete marker and identifier, including any leading zero.
            parts = (*record.parts[:UNIT], match[2], match[1], *record.parts[CITY:])
            yield finding("An explicit apartment, suite or unit marker can move to the separate unit component.",
                          record.entry.edit(";".join(parts)), confidence=Confidence.MEDIUM)


def _duplicate_values(records):
    for record in records:
        if not record.local or not all(record.parts[i].strip() for i in (STREET, CITY, REGION, POSTAL)):
            continue
        parts = list(map(trim, record.parts))
        region = region_code(parts[REGION], record.country)
        code = postal(parts[POSTAL], record.country)
        if not region or not code:
            continue
        parts[REGION], parts[POSTAL] = region, code
        parts[COUNTRY] = record.country
        yield record.entry, ";".join(parts)


def build_rules(region_style=Style.ABBREVIATED, street_style=Style.ABBREVIATED) -> tuple[Rule, ...]:
    def rule(id, mode, evaluate):
        return Rule(id, mode, evaluate, prepare=context)

    def regional(country):
        return lambda record, value: (
            (_REGIONS[country][code] if region_style == Style.FULL else code)
            if record.country == country and (code := region_code(value, country)) else None
        )

    def address_from_note(value):
        parts = _full_address(value)
        return ";".join(parts) if parts else None

    return (
        rule("R060", Mode.AUTOMATIC, _spacing),
        rule("R061", Mode.AUTOMATIC, _capitalization),
        rule("R062", Mode.AUTOMATIC, lambda rows: _local_format(
            rows, STREET, lambda row, value: _street(value, row.country, street_style), "Recognized local street suffix.")),
        rule("R063", Mode.AUTOMATIC, lambda rows: _local_format(
            rows, STREET, lambda row, value: _street(value, row.country, street_style, direction=True),
            "A directional suffix follows a recognized civic street suffix.")),
        rule("R064", Mode.AUTOMATIC, lambda rows: _local_format(rows, REGION, regional("CA"), "Recognized Canadian province or territory.")),
        rule("R065", Mode.AUTOMATIC, lambda rows: _local_format(rows, REGION, regional("US"), "Recognized US state or district.")),
        rule("R066", Mode.AUTOMATIC, lambda rows: _local_format(
            rows, POSTAL, lambda row, value: postal(value, "CA") if row.country == "CA" else None,
            "Canadian postal syntax supports uppercase letters and a single separator.")),
        rule("R067", Mode.AUTOMATIC, lambda rows: _local_format(
            rows, POSTAL, lambda row, value: postal(value, "US") if row.country == "US" else None,
            "ZIP formatting preserves every digit, including leading zeroes.")),
        rule("R068", Mode.AUTOMATIC, lambda rows: _local_format(
            rows, COUNTRY, lambda row, value: _COUNTRIES[row.country] if not value.strip() else None,
            "The recognized province or state and local postal syntax corroborate the missing country.")),
        rule("R069", Mode.AUTOMATIC, lambda rows: _local_format(
            rows, COUNTRY, lambda row, value: _COUNTRIES[row.country] if country_code(value) else None,
            "A recognized country alias has a standard local name.")),
        rule("R070", Mode.MANUAL, lambda rows: _issues(rows, "conflict")),
        rule("R071", Mode.APPROVAL, lambda rows: _issues(rows, "invalid")),
        rule("R072", Mode.AUTOMATIC, _single_field),
        rule("R073", Mode.APPROVAL, _units),
        rule("R074", Mode.AUTOMATIC, _misplaced),
        Rule("R075", Mode.APPROVAL, lambda card: labeled_notes(card, r"(?:postal |mailing )?address", "ADR", address_from_note)),
        rule("R076", Mode.AUTOMATIC, lambda rows: duplicates(_duplicate_values(rows))),
        rule("R077", Mode.APPROVAL, lambda rows: duplicates(_duplicate_values(rows), labels_differ=True)),
        rule("R078", Mode.APPROVAL, lambda rows: _issues(rows, "incomplete")),
        rule("R082", Mode.AUTOMATIC, lambda rows: labels(r.entry for r in rows if r.local)),
    )
