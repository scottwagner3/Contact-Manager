"""Indexed, read-only detection of directly corroborated contact pairs."""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations

from . import email_rules, name_rules, organization_rules, phone_rules, remaining_rules
from .cleanup import Mode
from .contact_fields import _BARE_LABELS, entries, split_value, unescape
from .vcf import Card

# Large shared switchboards, common names and repeated records do not expand
# into all possible pairs. Mark them for manual review instead.
MAX_BUCKET = 24
MAX_COMPARED_PAIRS = 100_000
_ROLE_ACCOUNTS = {"admin", "billing", "contact", "enquiries", "hello", "info", "office",
                  "reception", "sales", "service", "support", "team"}


@dataclass(frozen=True, slots=True)
class Match:
    contacts: tuple[str, str]
    rules: tuple[str, ...]
    mode: Mode
    reason: str


@dataclass(frozen=True, slots=True)
class Detection:
    matches: tuple[Match, ...]
    crowded: tuple[str, ...]
    identifier_collisions: tuple[str, ...]
    compared_pairs: int


@dataclass(frozen=True, slots=True)
class Profile:
    card: Card
    signature: bytes
    kind: str
    name: tuple[str, ...]
    display: str
    nicknames: frozenset[str]
    organization: tuple[str, ...]
    locations: frozenset[tuple[str, ...]]
    complete_location: bool
    phones: dict[str, frozenset[str]]
    emails: frozenset[str]
    uids: frozenset[str]
    birthdays: frozenset[str]

    def keys(self):
        if self.kind == "other":
            return
        yield "exact", self.signature
        if self.kind == "business" and self.organization:
            yield "business", self.organization[0]
        elif self.kind == "person":
            if self.name:
                yield "name", self.name
            if self.display:
                yield "display", self.display
        yield from (("phone", value) for value in self.phones)
        yield from (("email", value) for value in sorted(self.emails))


def signature(card: Card) -> bytes:
    """Digest logical vCard data in order, including all raw values and parameters."""
    digest = sha256()

    def part(value: bytes):
        digest.update(len(value).to_bytes(4, "big"))
        digest.update(value)

    part(card.version.encode())
    for prop in card.properties:
        part(prop.name.encode())
        part(prop.group.encode())
        digest.update(len(prop.parameters).to_bytes(4, "big"))
        for key, value in prop.parameters:
            part(key.encode())
            part(value)
        part(prop.value)
    return digest.digest()


def normalized(value: str) -> str:
    return unicodedata.normalize("NFC", " ".join(unescape(value).casefold().split()))


def _names(card):
    row = name_rules.Names.read(card)
    display = normalized(row.full.value) if row.full else ""
    if display in name_rules._PLACEHOLDERS or not any(char.isalpha() for char in display):
        display = ""
    name = tuple(map(normalized, row.parts)) if row.parts else ()
    if (not name or not all(name[:2]) or any(part in name_rules._PLACEHOLDERS for part in name[:2])
            or any(not any(char.isalpha() for char in part) for part in name[:2])):
        name = ()
    return row, name, display


def _kind(card, row, name, display):
    kinds = [normalized(item.text) for item in entries(card, "KIND")]
    if kinds and kinds not in (["individual"], ["org"]):
        return "other", ()
    org = tuple(map(normalized, split_value(row.organization.value, ";"))) if row.organization else ()
    if kinds == ["org"] or (not kinds and org and org[0] and not name and display in {"", org[0]}):
        return "business", org if org and org[0] else (display,) if display else ()
    if not kinds and not name and row.full and (label := organization_rules._EXPLICIT_ORG.fullmatch(row.full.value)):
        return "business", (normalized(label[1]),)
    if not kinds and not name and row.full and organization_rules._LEGAL_END.search(row.full.value):
        if row.parts is not None and all(not part or normalized(part) == display for part in row.parts):
            return "business", (display,)
    return "person", ()


def _phone_types(entry, linked):
    values = (value.decode("latin-1").strip('"') if key == "TYPE" else key
              for key, value in entry.prop.parameters if key == "TYPE" or not value)
    labels = {subtype.casefold() for value in values for subtype in value.split(",")}
    if entry.prop.group:
        labels.update(linked.get(entry.prop.group, ()))
    # Uncertain metadata may identify a shared number. Retain explicit HOME
    # evidence even on grouped properties, but do not rely on their mobile type.
    if not entry.plain or labels - _BARE_LABELS:
        return (labels & {"home", "residential"}) | {"unknown"}
    return labels


def _profile(card, phone_region=None):
    row, name, display = _names(card)
    kind, org = _kind(card, row, name, display)
    linked = defaultdict(set)
    for entry in entries(card, "X-ABLABEL"):
        if entry.prop.group:
            label = normalized(entry.text)
            linked[entry.prop.group].add(label.removeprefix("_$!<").removesuffix(">!$_"))
    phones = defaultdict(set)
    for item in phone_rules._context(card, phone_region):
        if item.identity:
            phones[item.identity].update(_phone_types(item.entry, linked))
    locations = []
    address_count = sum(prop.name == "ADR" for prop in card.properties)
    for item in entries(card, "ADR"):
        parts = tuple(map(normalized, split_value(item.text, ";")))
        if len(parts) == 7 and all(parts[2:]) and not any("," in part for part in parts):
            locations.append(parts)
    return Profile(
        card, signature(card), kind, name, display,
        frozenset(normalized(value) for item in entries(card, "NICKNAME", limit=512)
                  for value in split_value(item.text, ",") if value.strip()),
        org, frozenset(locations), address_count == len(locations) == 1,
        {key: frozenset(types) for key, types in phones.items()},
        frozenset(item.address.key for item in email_rules.context(card).rows if item.address),
        frozenset(item.text for item in entries(card, "UID") if item.text),
        frozenset(item.text.replace("-", "") for item in entries(card, "BDAY")
                  if remaining_rules._COMPLETE.fullmatch(item.text)
                  and remaining_rules._date_status(item.text) == "valid"
                  and not any(key == "VALUE" and val.strip(b'"').lower() == b"text"
                              for key, val in item.prop.parameters)),
    )


def _minor_difference(a: str, b: str) -> bool:
    if not (4 <= min(len(a), len(b)) <= max(len(a), len(b)) <= 60 and a.isalpha() and b.isalpha()):
        return False
    if len(a) == len(b):
        changed = [i for i, (left, right) in enumerate(zip(a, b)) if left != right]
        if len(changed) == 1:
            return True
        if len(changed) == 2:
            i, j = changed
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return False
    shorter, longer = sorted((a, b), key=len)
    if len(longer) != len(shorter) + 1:
        return False
    i = next((i for i, (left, right) in enumerate(zip(shorter, longer)) if left != right), len(shorter))
    return shorter[i:] == longer[i + 1:]


def _name_variant(a: Profile, b: Profile, *, email: bool, mobile: bool, phone: bool) -> str | None:
    if not a.name or not b.name or a.name[2:] != b.name[2:]:
        return None
    family_a, given_a = a.name[:2]
    family_b, given_b = b.name[:2]
    if family_a == family_b and (given_a in b.nicknames or given_b in a.nicknames) and (email or phone):
        return "R090"
    if family_a == given_b and given_a == family_b and (email or phone):
        return "R092"
    if (email or mobile) and ((family_a == family_b and _minor_difference(given_a, given_b))
                              or (given_a == given_b and _minor_difference(family_a, family_b))):
        return "R091"
    return None


def _business_match(a, b, phones):
    if not a.organization or not b.organization or a.organization[0] != b.organization[0]:
        return None
    # Different locations identify branches. A complete shared location and a
    # direct phone are both necessary before presenting a business merge.
    if a.locations and b.locations and a.locations != b.locations:
        return None
    if phones and a.complete_location and b.complete_location and a.locations == b.locations:
        if a.organization[1:] == b.organization[1:]:
            return ("R100",), Mode.APPROVAL, "Business identity, complete location and phone coincide."
    return ("R100",), Mode.MANUAL, "Business names match. Review location, organization units or phone before considering a merge."


def _classify(a, b, shared_phones, shared_emails):
    if a.signature == b.signature and a.card.properties == b.card.properties:
        return ("R084",), Mode.AUTOMATIC, "Every ordered property, value, group and parameter matches."
    if a.kind != b.kind:
        if shared_phones:
            return ("R102",), Mode.MANUAL, "A personal and a business card share a phone. Treat them as separate contacts."
        return None
    if a.kind == "business":
        return _business_match(a, b, shared_phones)
    same_name = a.name == b.name if a.name and b.name else bool(a.display and a.display == b.display)
    home = any({"home", "residential"} & (a.phones[key] | b.phones[key]) for key in shared_phones)
    mobile = any(all({"cell", "mobile", "cellular"} & p.phones[key] for p in (a, b)) for key in shared_phones)
    direct_phone = not home and any("unknown" not in (a.phones[key] | b.phones[key]) for key in shared_phones)
    direct_email = any(key.split("@")[0].split("+")[0].casefold() not in _ROLE_ACCOUNTS for key in shared_emails)
    if same_name:
        rules = tuple(rule for rule, match in (("R085", direct_phone), ("R086", direct_email)) if match)
        if rules:
            return rules, Mode.APPROVAL, "The name and a direct phone or email match. Review all retained and conflicting properties."
        conflicting = (a.phones and b.phones and not a.phones.keys() & b.phones.keys()
                       or a.emails and b.emails and not a.emails & b.emails)
        if not home:
            rule = "R087" if conflicting else "R093"
            return (rule,), Mode.MANUAL, "Matching names lack a corroborating direct phone or email."
    if home:
        return ("R089",), Mode.MANUAL, "A shared household number does not establish a duplicate."
    variant = _name_variant(a, b, email=direct_email, mobile=mobile, phone=direct_phone)
    if variant:
        return (variant,), Mode.APPROVAL, "An explicit nickname or bounded name variation is corroborated by direct contact information."
    if mobile:
        if direct_email and len(a.birthdays) == 1 and a.birthdays == b.birthdays:
            return ("R088",), Mode.APPROVAL, "A labeled mobile, direct email and birthday coincide. Resolve the differing names before any merge."
        return ("R088",), Mode.MANUAL, "Different names share a mobile without sufficient corroboration."
    return None


def detect(cards: Mapping[str, Card], *, phone_region=None) -> Detection:
    """Return directly supported pairs. Shared keys are evidence, never edges to traverse."""
    profiles = {identifier: _profile(card, phone_region) for identifier, card in sorted(cards.items())}
    buckets = defaultdict(list)
    uids = defaultdict(list)
    for identifier, profile in profiles.items():
        for key in profile.keys():
            buckets[key].append(identifier)
        for uid in profile.uids:
            uids[uid].append(identifier)
    crowded = set()
    overloaded = set()
    neighbors = defaultdict(set)
    for members in buckets.values():
        if len(members) > MAX_BUCKET:
            crowded.update(members)
            continue
        for left, right in combinations(members, 2):
            if left in overloaded or right in overloaded:
                continue
            for a, b in ((left, right), (right, left)):
                neighbors[a].add(b)
                if len(neighbors[a]) >= MAX_BUCKET:
                    overloaded.add(a)
    crowded.update(overloaded)
    pairs = []
    # Bound total report size for many independent, nearly full buckets too.
    for left in sorted(neighbors.keys() - overloaded):
        for right in sorted(neighbors[left] - overloaded):
            if left >= right:
                continue
            if len(pairs) >= MAX_COMPARED_PAIRS:
                crowded.update((left, right))
            else:
                pairs.append((left, right))
    matches = []
    for left, right in pairs:
        a, b = profiles[left], profiles[right]
        phones = {key for key in a.phones.keys() & b.phones.keys() if len(buckets["phone", key]) <= MAX_BUCKET}
        emails = {key for key in a.emails & b.emails if len(buckets["email", key]) <= MAX_BUCKET}
        result = _classify(a, b, phones, emails)
        if result:
            rules, mode, reason = result
            matches.append(Match((left, right), rules, mode, reason))
    collisions = {identifier for members in uids.values() if len(members) > 1 for identifier in members}
    return Detection(tuple(matches), tuple(sorted(crowded)), tuple(sorted(collisions)), len(pairs))
