"""Organization findings based on explicit fields and offline domain tokens."""

import re
from dataclasses import dataclass

from .cleanup import Change, Confidence, Field, Mode, Rule
from .contact_fields import Entry, entries, finding, split_value, unescape
from .email_rules import parse
from .vcf import Card

_LEGAL_END = re.compile(r" +(?:ltd\.?|limited|inc\.?|incorporated|llc|llp|plc|corp\.?|corporation)\Z", re.I)
_EXPLICIT_ORG = re.compile(r"(?:company|organization)[ ]*:[ ]*(.+)", re.I)
_AFFILIATION = re.compile(r"(.+?) +at +(.+)", re.I)
_TITLE = re.compile(r"(.+?) +[—|] +(?:job )?title[ ]*:[ ]*(.+)", re.I)
_DEPARTMENT = re.compile(r"department[ ]*:[ ]*(.+)", re.I)
_LOCATION = re.compile(r"(.+?) +\(location[ ]*:[ ]*(.+)\)", re.I)
_PERSON = re.compile(r"[^\W\d_]+(?:[ '\-’][^\W\d_]+)*", re.UNICODE)

# Recognize provider names across country suffixes and subdomains, plus
# compound and ISP domains. Unknown providers cannot be classified offline.
_CONSUMER_PARTS = frozenset("""
    gmail googlemail google outlook hotmail live msn icloud me mac yahoo ymail rocketmail
    aol aim proton protonmail pm fastmail gmx hey tutanota tuta zoho zohomail qq 163 126
    sina sohu yandex ya rambler mail inbox email webmail mailfence startmail hushmail
    comcast verizon att sbcglobal bellsouth btinternet btopenworld virginmedia xfinity
    shaw rogers telus sympatico orange laposte wanadoo gmx web freenet t-online libero
    example localhost disposable tempmail guerrillamail mailinator simplelogin anonaddy
    appleid privaterelay yopmail maildrop mailbox netscape earthlink netzero
    centurylink bigpond optusnet xtra
""".split())
_CONSUMER_DOMAINS = {"126.com", "163.com", "126.net", "sbcglobal.net", "bt.com", "btinternet.com",
                     "runbox.com", "posteo.de", "disroot.org", "proton.me", "duck.com", "gmx.net",
                     "naver.com", "daum.net", "hanmail.net", "rediffmail.com", "tpg.com.au"}
_COMMON_SUFFIXES = {"com", "org", "net", "ca", "us", "biz", "co.uk", "com.au", "co.nz"}
_CONSONANT = r"[b-df-hj-np-tv-z]"
_WORD_PATTERN = re.compile(rf"{_CONSONANT}[aeiou]{_CONSONANT}|[aeiou]{_CONSONANT}{{1,3}}[aeiou]")
_ACRONYM_PATTERN = re.compile(rf"[a-z]{_CONSONANT}{{2}}|{_CONSONANT}{{4}}")
_ORG_WORDS = {"consulting", "design", "engineering", "group", "laboratory", "services", "studio"}


def _unique(card: Card, name: str) -> Entry | None:
    if sum(p.name == name for p in card.properties) == 1:
        return next(entries(card, name), None)
    return None


def _simple(entry: Entry | None) -> bool:
    return entry is not None and not (entry.prop.group or entry.prop.parameters)


def _value(value: str) -> str | None:
    # These are small text excerpts of explicit fields, never guesses from arbitrary prose.
    value = value.strip(" ")
    return value if (2 <= len(value) <= 160 and value.isprintable()
                     and any(char.isalpha() for char in value) and not any(char in value for char in "\\;,@")) else None


def _review(reason, *fields):
    return finding(reason, fields=fields, confidence=Confidence.LOW)


@dataclass(frozen=True, slots=True)
class Organization:
    card: Card
    organization: Entry | None
    name: Entry | None
    full_name: Entry | None
    parts: tuple[str, ...]
    kinds: frozenset[str]

    @property
    def display(self) -> str:
        return self.full_name.text if _simple(self.full_name) else ""

    @property
    def has_organization_slot(self) -> bool:
        return (not any(p.name == "ORG" for p in self.card.properties)
                or _simple(self.organization) and not self.organization.text)

    def destination(self, value: str) -> Change | None:
        if _simple(self.organization) and not self.organization.text:
            return self.organization.edit(value)
        if not any(p.name == "ORG" for p in self.card.properties):
            return Change(Field("ORG", None), None, value)
        return None


def _context(card: Card) -> Organization:
    org, name, fn = (_unique(card, prop) for prop in ("ORG", "N", "FN"))
    parts = split_value(name.text, ";") if _simple(name) else []
    if len(parts) != 5 or any(len(split_value(part, ",")) != 1 for part in parts):
        parts = []
    kinds = frozenset((prop.text or "").lower() for prop in card.properties if prop.name == "KIND")
    return Organization(card, org, name, fn, tuple(parts), kinds)


def _move(data: Organization, value: str, parts: list[str], reason: str):
    destination = data.destination(value)
    if destination is None:
        return _review("The explicit business text may overlap an existing organization or its metadata. Review both fields.",
                       data.name.field, data.organization.field if data.organization else Field("ORG", None))
    return finding(reason, destination, data.name.edit(";".join(parts)), confidence=Confidence.MEDIUM)


def _name_match(data: Organization):
    if not data.parts or any(data.parts[2:]) or data.kinds - {"org", "individual"} or len(data.kinds) > 1:
        return None
    family, given = data.parts[:2]
    names = [part for part in (given, family) if part]
    if not names or not all(_value(part) for part in names):
        return None
    if len(names) == 1:
        source = names[0]
        label = _EXPLICIT_ORG.fullmatch(source)
        affiliation = _AFFILIATION.fullmatch(source)
        if _TITLE.fullmatch(source):
            return None
        if affiliation:
            if (data.kinds != {"org"} and _PERSON.fullmatch(affiliation[1]) and _LEGAL_END.search(affiliation[2])
                    and (company := _value(affiliation[2])) and data.display in (source, affiliation[1])):
                retained = list(data.parts)
                retained[1 if given else 0] = affiliation[1]
                return "R045", company, retained, "An explicit affiliation separates a personal name from a legal company name. The display stays intact."
            return None
        if data.display == source and data.kinds != {"individual"}:
            if label and (company := _value(label[1])):
                return "R042", company, [""] * 5, "An explicit organization label identifies the business text. The display stays intact."
            if _LEGAL_END.search(source):
                return "R043", source, [""] * 5, "A legal suffix and matching display identify a possible company. Approve moving the structured value to Organization."
            if data.kinds == {"org"}:
                return "R042", source, [""] * 5, "The card explicitly identifies an organization and the display corroborates its name."
    if len(names) == 2 and data.kinds != {"org"} and _PERSON.fullmatch(given) and _LEGAL_END.search(family):
        if data.display == given:
            return "R046", family, ["", given, "", "", ""], "The display corroborates the given name separately from the company marked by a legal suffix."
    full = " ".join(names)
    if len(names) == 2 and data.display == full and _LEGAL_END.search(full) and data.kinds == {"org"}:
        return "R044", full, [""] * 5, "The organization kind, legal suffix and display corroborate the business name split across two components."
    return None


def _name_rule(data: Organization, rule_id: str):
    match = _name_match(data)
    if match and match[0] == rule_id and _value(match[1]) and not _redundant_name(data):
        yield _move(data, *match[1:])


def _redundant_name(data: Organization) -> bool:
    return (data.kinds == {"org"} and _simple(data.organization) and bool(data.parts)
            and bool(data.display) and data.display in data.parts[:2]
            and sum(bool(part) for part in data.parts) == 1
            and data.display == split_value(data.organization.text, ";")[0])


def _redundancy(data):
    if _redundant_name(data):
        yield finding("The explicitly identified organization repeats the exact display and organization in its only structured name component.",
                      data.name.edit(";;;;"), fields=(data.name.field, data.organization.field, data.full_name.field))


def _title(data):
    if not data.parts:
        return
    titles = [(index, match) for index, part in enumerate(data.parts[:2]) if (match := _TITLE.fullmatch(part))]
    if not titles:
        return
    index, match = titles[0]
    person, title = match.groups()
    if (len(titles) != 1 or data.kinds - {"individual"} or not _PERSON.fullmatch(person) or not _value(title)
            or any(prop.name == "TITLE" for prop in data.card.properties)):
        yield _review("An explicit title annotation needs review before it can be separated from the name.", data.name.field)
        return
    parts = list(data.parts)
    parts[index] = person
    yield finding("An explicitly labeled job title can be separated while retaining the personal name and display.",
                  Change(Field("TITLE", None), None, title.strip(" ")), data.name.edit(";".join(parts)),
                  confidence=Confidence.MEDIUM)


def _department(data):
    org = data.organization
    if not org:
        return
    parts = split_value(org.text, ";")
    tagged = [(index, match) for index, part in enumerate(parts)
              if (match := _DEPARTMENT.fullmatch(part))]
    if not tagged:
        return
    index, label = tagged[0]
    if (not _simple(org) or not index or not _value(parts[0]) or len(tagged) != 1
            or not _value(label[1]) or any(split_value(part, ",") != [part] for part in parts)):
        yield _review("An explicit department label needs review of its organization context or metadata.", org.field)
        return
    parts[index] = label[1].strip(" ")
    yield finding("A labeled department already has its own vCard organization unit. Store the department there without the redundant label.",
                  org.edit(";".join(parts)), confidence=Confidence.MEDIUM)


def _capitalization(data):
    org = data.organization
    if not _simple(org) or not org.text:
        return
    parts = split_value(org.text, ";")
    brand = parts[0]
    words = brand.split(" ")
    expected = data.display.split(" ")
    if not brand.isascii() or len(words) < 2 or len(words) != len(expected) or brand == data.display:
        return
    pairs = tuple(zip(words, expected))
    if any(a == b and a for a, b in pairs) and all(
        a == b or (a in _ORG_WORDS and b == a.capitalize()) for a, b in pairs
    ):
        parts[0] = data.display
        yield finding("The display corroborates capitalization of a generic organization term. Brand text, acronyms and legal suffixes are unchanged.",
                      org.edit(";".join(parts)))


def _location(data):
    org = data.organization
    if not org:
        return
    parts = split_value(org.text, ";")
    match = _LOCATION.fullmatch(parts[0])
    if not match:
        return
    name, location = match.groups()
    addresses = [address for address in entries(data.card, "ADR")
                 if len(fields := split_value(address.text, ";")) == 7 and fields[3] == location]
    if not _simple(org) or not _value(name) or not _value(location) or len(addresses) != 1:
        yield _review("The name contains an explicitly labeled location. Confirm the intended wording and where the location belongs.", org.field)
        return
    parts[0] = name
    yield finding("The explicitly labeled location already appears verbatim in one address locality. Approve separating it from the organization name.",
                  org.edit(";".join(parts)), fields=(org.field, addresses[0].field), confidence=Confidence.MEDIUM)


def _domain_candidate(token: str, suffix: str) -> str | None:
    if suffix not in _COMMON_SUFFIXES:
        return None
    if re.fullmatch(r"[a-z]{3,}(?:-[a-z]{3,})+", token):
        return " ".join(word.capitalize() for word in token.split("-"))
    if not re.fullmatch(r"[a-z]+", token):
        return None
    # DNS case cannot identify an acronym. Offer short, initialism-shaped
    # tokens in upper case without expanding them, and keep other words whole.
    if _ACRONYM_PATTERN.fullmatch(token) and len(set(token)) > 1:
        return token.upper()
    if len(token) >= 4 and _WORD_PATTERN.search(token):
        return token.capitalize()
    return None


def _consumer(domain: str) -> bool:
    parts = domain.split(".")
    return (any(label in _CONSUMER_PARTS for label in parts[:-1])
            or any(".".join(parts[index:]) in _CONSUMER_DOMAINS for index in range(len(parts) - 1)))


def _infer(data):
    if data.kinds - {"org", "individual"} or len(data.kinds) > 1 or not data.has_organization_slot:
        return
    # Respect independent explicit business evidence even when domain text differs.
    if _business_marker(data) or _note_candidates(data.card):
        return
    sources = []
    unresolved = []
    domains = set()
    for entry in entries(data.card, "EMAIL"):
        if address := parse(entry.text.strip(" ")):
            domain = address.domain.lower()
            if not _consumer(domain):
                domains.add(domain)
                sources.append(entry.field)
        elif "@" in entry.text:
            unresolved.append(entry.field)
    if len(domains) > 1:
        yield _review("Several non-consumer email domains are present. Check any organizational affiliation manually.", *sources)
        return
    if not domains:
        return
    domain, = domains
    token, _, suffix = domain.partition(".")
    if any(word in _CONSUMER_PARTS for word in token.split("-")):
        return
    candidate = _domain_candidate(token, suffix)
    if not candidate:
        yield _review("The email domain does not support a clear organization candidate. Confirm the intended name manually.", *sources)
        return
    if unresolved:
        yield _review("Another email field has unresolved address syntax. Confirm the organization before using domain evidence.",
                      *sources, *unresolved)
        return
    names = [(data.display, data.full_name)] if data.display else []
    if data.parts:
        family, given = data.parts[:2]
        names.extend((value, data.name) for value in (f"{given} {family}", f"{family} {given}"))
    for value, name in names:
        if "".join(value.casefold().split()) == candidate.casefold().replace(" ", ""):
            yield _review("The domain token repeats a name already on the card. Confirm whether it describes a person or an organization.",
                          *sources, name.field)
            return
    reason = ("A short domain token could be an organization acronym. Confirm its spelling and affiliation."
              if candidate.isupper()
              else "A readable token in one email domain suggests an organization. Domain wording cannot verify affiliation.")
    yield finding(reason, data.destination(candidate), fields=tuple(sources), confidence=Confidence.MEDIUM)


def _note_candidates(card):
    return [(note.field, value) for note in entries(card, "NOTE")
            for line in unescape(note.text).splitlines()
            if (match := _EXPLICIT_ORG.fullmatch(line.strip(" "))) and (value := _value(match[1]))]


def _notes(data):
    candidates = _note_candidates(data.card)
    values = {value for _, value in candidates}
    if not values or (len(values) == 1 and data.organization
                      and split_value(data.organization.text, ";")[0] in values):
        return
    sources = tuple(dict.fromkeys(field for field, _ in candidates))
    name = _name_match(data)
    if len(values) == 1 and name and name[1] in values:
        return
    if len(values) == 1 and not name and (destination := data.destination(next(iter(values)))):
        yield finding("An explicit organization line can be extracted. Choose whether to retain the original note text.",
                      destination, fields=sources, confidence=Confidence.MEDIUM,
                      choices=("keep-note", "review-note-removal"))
    else:
        yield _review("Organization text in notes conflicts with another value or existing metadata. Review without overwriting it.", *sources)


def _business_marker(data):
    return (data.kinds == {"org"} or _LEGAL_END.search(data.display)
            or any(_LEGAL_END.search(part) or _EXPLICIT_ORG.fullmatch(part) or _AFFILIATION.fullmatch(part)
                   for part in data.parts[:2]))


def _ambiguous(data):
    if _name_match(data):
        return
    present = tuple(part for part in data.parts[:2] if part)
    if present and _business_marker(data):
        yield _review("Explicit business markers and personal name evidence do not establish a safe separation.", data.name.field)
    elif (data.display and _LEGAL_END.search(data.display) and not any(data.parts)
          and data.has_organization_slot):
        yield _review("The display contains a legal suffix. Review whether it identifies the organization.", data.full_name.field)


def _spacing(data):
    org = data.organization
    if not _simple(org) or not _value(org.text) or split_value(org.text, ";") != [org.text]:
        return
    candidate = org.text.strip(" ")
    collapsed = re.sub(r" {2,}", " ", candidate)
    if collapsed == data.display:
        candidate = collapsed
    if candidate != org.text:
        yield finding("Trim outer ASCII spaces and collapse internal spaces only when the display corroborates them.", org.edit(candidate))


def build_rules() -> tuple[Rule, ...]:
    return (
        *(Rule(rule_id, Mode.APPROVAL, lambda data, rule_id=rule_id: _name_rule(data, rule_id), _context)
          for rule_id in ("R042", "R043", "R044", "R045", "R046")),
        Rule("R047", Mode.APPROVAL, _redundancy, _context),
        Rule("R048", Mode.APPROVAL, _title, _context),
        Rule("R049", Mode.APPROVAL, _department, _context),
        Rule("R050", Mode.AUTOMATIC, _capitalization, _context),
        Rule("R053", Mode.APPROVAL, _location, _context),
        Rule("R054", Mode.APPROVAL, _infer, _context),
        Rule("R055", Mode.APPROVAL, _notes, _context),
        Rule("R056", Mode.MANUAL, _ambiguous, _context),
        Rule("R058", Mode.AUTOMATIC, _spacing, _context),
    )
