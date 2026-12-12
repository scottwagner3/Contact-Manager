"""Pairwise preservation previews and in-memory decision revalidation."""

from collections import Counter, defaultdict, deque
from collections.abc import Mapping, Set
from dataclasses import dataclass, replace
from hashlib import sha256

from .cleanup import CleanupError, Field, Mode
from .contact_fields import split_value
from .duplicate_rules import Match, detect, normalized, signature
from .vcf import Card

MAX_PREVIEW_PROPERTIES = 200_000

MATCH_MODES = {
    "R084": Mode.AUTOMATIC, "R085": Mode.APPROVAL, "R086": Mode.APPROVAL, "R087": Mode.MANUAL,
    "R088": Mode.APPROVAL, "R089": Mode.MANUAL, "R090": Mode.APPROVAL, "R091": Mode.APPROVAL,
    "R092": Mode.APPROVAL, "R093": Mode.MANUAL, "R100": Mode.APPROVAL, "R102": Mode.MANUAL,
}
_REPEATABLE = {"ADR", "CATEGORIES", "EMAIL", "IMPP", "NICKNAME", "NOTE", "RELATED", "TEL", "URL"}
_CONTACT_CONFLICTS = {
    "ADR": ("R096", "Choose how to retain the different addresses.", ("keep-both", "select-address")),
    "BDAY": ("R097", "Resolve all birthday values before a merge.", ("select-birthday",)),
    "NOTE": ("R098", "Keep each distinct note and its metadata.", ("keep-distinct-notes",)),
    "PHOTO": ("R099", "Review which photo to use. Both originals remain in the backup.", ("select-photo",)),
    "TEL": ("R095", "Keep both phone values unless explicitly resolved.", ("keep-both", "select-phone")),
    "UID": ("R143", "Provider UIDs may have references outside this import. Resolve them before a merge.", ("review-identifiers",)),
}


@dataclass(frozen=True, slots=True)
class Source:
    contact: str
    field: Field


@dataclass(frozen=True, slots=True)
class Retained:
    sources: tuple[Source, ...]


@dataclass(frozen=True, slots=True)
class Conflict:
    rule: str
    reason: str
    alternatives: tuple[Source, ...]
    choices: tuple[str, ...]
    requires_resolution: bool


@dataclass(frozen=True, slots=True)
class Notice:
    contact: str
    rule: str
    reason: str


@dataclass(frozen=True, slots=True)
class PairPlan:
    match: Match
    retained: tuple[Retained, ...] = ()
    conflicts: tuple[Conflict, ...] = ()
    review_next_pair: bool = False
    fingerprint: str | None = None
    decision_key: str = ""


@dataclass(frozen=True, slots=True)
class Analysis:
    pairs: tuple[PairPlan, ...]
    notices: tuple[Notice, ...]
    compared_pairs: int


def _source(identifier, card, index):
    return Source(identifier, Field(card.properties[index].name, index))


def _groups(card):
    groups = defaultdict(list)
    for index, prop in enumerate(card.properties):
        if prop.group:
            groups[prop.group].append(index)
    return groups


def _preview(left, right, a, b):
    """Account for each input property, coalescing only exact, paired occurrences."""
    retained = [[_source(left, a, index)] for index in range(len(a.properties))]
    available = defaultdict(deque)
    for index, prop in enumerate(a.properties):
        if not prop.group:
            available[prop].append(index)
    groups_a, groups_b = _groups(a), _groups(b)
    linked_duplicates = {}
    conflicts = []
    for group, indexes_b in groups_b.items():
        indexes_a = groups_a.get(group)
        if not indexes_a:
            continue
        if tuple(a.properties[i] for i in indexes_a) == tuple(b.properties[i] for i in indexes_b):
            linked_duplicates.update(zip(indexes_b, indexes_a))
        else:
            sources = tuple(_source(left, a, i) for i in indexes_a) + tuple(_source(right, b, i) for i in indexes_b)
            conflicts.append(Conflict("R104", "The same group identifier links different properties or labels.",
                                      sources, ("review-linked-properties",), True))
    for index, prop in enumerate(b.properties):
        source = _source(right, b, index)
        if index in linked_duplicates:
            retained[linked_duplicates[index]].append(source)
        elif not prop.group and available.get(prop):
            retained[available[prop].popleft()].append(source)
        else:
            retained.append([source])
    return tuple(Retained(tuple(sources)) for sources in retained), conflicts


def _ref_props(identifier, card):
    props = defaultdict(list)
    for i, prop in enumerate(card.properties):
        props[prop.name].append((_source(identifier, card, i), prop))
    return props


def _property_conflicts(left, right, a, b):
    by_a, by_b = _ref_props(left, a), _ref_props(right, b)
    if a.version != b.version:
        refs = tuple(ref for ref, _ in (*by_a["VERSION"], *by_b["VERSION"]))
        yield Conflict("R142", "The inputs use different vCard versions. Review compatibility before any merge.",
                       refs, ("review-compatibility",), True)
    for name in sorted(by_a.keys() | by_b.keys()):
        rows_a, rows_b = by_a.get(name, ()), by_b.get(name, ())
        if name == "VERSION":
            continue
        props_a, props_b = Counter(prop for _, prop in rows_a), Counter(prop for _, prop in rows_b)
        refs = tuple(ref for ref, _ in (*rows_a, *rows_b))
        if name in {"BDAY", "UID", "N", "KIND", "ANNIVERSARY"} and max(sum(props_a.values()), sum(props_b.values())) > 1:
            rule, reason, choices = _CONTACT_CONFLICTS.get(
                name, ("R154", "A single-value field already has multiple occurrences.", ("select-value",)))
            yield Conflict(rule, reason, refs, choices, True)
            continue
        if not rows_a or not rows_b or props_a == props_b:
            continue
        values_a = {prop.value for prop in props_a}
        values_b = {prop.value for prop in props_b}
        if name == "ORG" and _organization_spelling(rows_a, rows_b):
            yield Conflict("R052", "The business name differs in case or spacing. Confirm preferred wording.",
                           refs, ("select-organization-spelling", "retain-originals"), True)
        elif name in _CONTACT_CONFLICTS and values_a != values_b:
            rule, reason, choices = _CONTACT_CONFLICTS[name]
            yield Conflict(rule, reason, refs, choices, name not in {"NOTE", "TEL"})
        elif name not in _REPEATABLE or _different_metadata(props_a, props_b, values_a & values_b):
            yield Conflict("R104", "Review different values, labels, parameters or unsupported metadata on a shared property.",
                           refs, ("review-property-alternatives",), True)


def _different_metadata(a, b, shared_values):
    def metadata(properties):
        result = defaultdict(set)
        for prop in properties:
            if prop.value in shared_values:
                result[prop.value].add((prop.group, prop.parameters))
        return result

    return bool(shared_values and metadata(a) != metadata(b))


def _organization_spelling(rows_a, rows_b):
    if len(rows_a) != 1 or len(rows_b) != 1:
        return False
    a, b = rows_a[0][1], rows_b[0][1]
    if a.group or b.group or a.parameters != b.parameters or not a.text or not b.text:
        return False
    first, *units_a = split_value(a.text, ";")
    second, *units_b = split_value(b.text, ";")
    return first != second and normalized(first) == normalized(second) and units_a == units_b


def _available_modes(overrides):
    modes = dict(overrides or ())
    for rule, mode in modes.items():
        if rule not in MATCH_MODES or tuple(Mode).index(mode) < tuple(Mode).index(MATCH_MODES[rule]):
            raise CleanupError("Duplicate mode would bypass a required review or names an unavailable rule.")
    return modes


def _apply_modes(match, modes):
    active = tuple(rule for rule in match.rules if modes.get(rule) != Mode.IGNORE)
    if not active:
        return None
    # A match with multiple corroborating rules honors the strictest enabled rule.
    mode = max((match.mode, *(modes.get(rule, MATCH_MODES[rule]) for rule in active)), key=tuple(Mode).index)
    return replace(match, rules=active, mode=mode)


def evidence(cards, *, overrides=None, phone_region=None):
    modes = _available_modes(overrides)
    detection = detect(cards, phone_region=phone_region)
    return replace(detection, matches=tuple(active for match in detection.matches if (active := _apply_modes(match, modes))))


def _decision_fingerprint(match, a, b, alternatives):
    digest = sha256()
    for value in (*match.contacts, *match.rules, "pair-review", *alternatives):
        encoded = value.encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
    digest.update(signature(a))
    digest.update(signature(b))
    return digest.hexdigest()


def analyze(cards: Mapping[str, Card], *, overrides: Mapping[str, Mode] | None = None,
            declined: Set[str] = frozenset(), phone_region=None) -> Analysis:
    """Build fresh plans from the caller's current cards and optional session declines."""
    detection = evidence(cards, overrides=overrides, phone_region=phone_region)
    matches = detection.matches
    neighbors = defaultdict(set)
    for match in matches:
        if match.mode != Mode.MANUAL:
            left, right = match.contacts
            neighbors[left].add(right)
            neighbors[right].add(left)
    crowded = set(detection.crowded)
    plans = []
    preview_properties = 0
    preview_overflow = set()
    for match in matches:
        left, right = match.contacts
        a, b = cards[left], cards[right]
        alternatives = sorted((neighbors[left] | neighbors[right]) - {left, right})
        if match.mode == Mode.MANUAL:
            plans.append(PairPlan(match, decision_key=_decision_fingerprint(match, a, b, alternatives)))
            continue
        property_count = len(a.properties) + len(b.properties)
        if preview_properties + property_count > MAX_PREVIEW_PROPERTIES:
            preview_overflow.update(match.contacts)
            continue
        preview_properties += property_count
        next_pair = bool(alternatives or left in crowded or right in crowded)
        retained, conflicts = _preview(left, right, a, b)
        for conflict in _property_conflicts(left, right, a, b):
            if conflict.rule != "R052" or "R100" in match.rules:
                conflicts.append(conflict)
            else:
                conflicts.append(replace(conflict, rule="R104",
                                         reason="Review organization wording and preserve both originals.",
                                         requires_resolution=True))
        rules = match.rules
        if "R084" not in rules and any(len(item.sources) == 1 for item in retained):
            rules = (*rules, "R094")
        if next_pair:
            rules = (*rules, "R103")
        mode = Mode.APPROVAL if conflicts or next_pair else match.mode
        match = replace(match, mode=mode, rules=rules)
        decision_key = _decision_fingerprint(match, a, b, alternatives)
        key = sha256(f"{decision_key}:{mode}".encode()).hexdigest()
        if key not in declined:
            plans.append(PairPlan(match, retained, tuple(conflicts), next_pair, key,
                                  decision_key))
    notices = tuple(
        [
            Notice(identifier, "R103", "Shared keys or numerous candidates exceed the comparison or preview limit. Review contacts individually.")
            for identifier in sorted(crowded | preview_overflow)
        ] + [
            Notice(identifier, "R143", "A provider UID is shared. Keep internal IDs separate and review references before changing it.")
            for identifier in detection.identifier_collisions
        ]
    )
    return Analysis(tuple(plans), notices, detection.compared_pairs)


def revalidate(previous: PairPlan, cards: Mapping[str, Card], *,
               overrides: Mapping[str, Mode] | None = None) -> PairPlan | None:
    """Return a currently supported equivalent plan, or require a fresh decision."""
    if previous.fingerprint is None:
        return None
    return next((plan for plan in analyze(cards, overrides=overrides).pairs
                 if plan.match.contacts == previous.match.contacts and plan.fingerprint == previous.fingerprint), None)
