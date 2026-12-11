"""Deterministic, read-only cleanup planning shared by rule batches."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from .vcf import Card


class Mode(StrEnum):
    AUTOMATIC = "A"
    APPROVAL = "P"
    MANUAL = "M"
    IGNORE = "I"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True, slots=True)
class Field:
    """Original property position within a verified card. None means a new property."""

    name: str
    index: int | None


@dataclass(frozen=True, slots=True)
class Change:
    field: Field
    before: str | None
    # None means remove this property. Parameter changes leave its value intact.
    after: str | None
    parameters: tuple[tuple[str, str], ...] | None = None


@dataclass(frozen=True, slots=True)
class Evidence:
    reason: str
    fields: tuple[Field, ...]
    confidence: Confidence
    changes: tuple[Change, ...] = ()
    minimum_mode: Mode = Mode.AUTOMATIC
    choices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Finding:
    rule_id: str
    mode: Mode
    evidence: Evidence
    blocked_by: tuple[str, ...] = ()


def _original(card: Card) -> Card:
    return card


@dataclass(frozen=True, slots=True)
class Rule[Context]:
    id: str
    default: Mode
    evaluate: Callable[[Context], Iterable[Evidence]]
    prepare: Callable[[Card], Context] = _original


@dataclass(frozen=True, slots=True)
class SharedRule:
    id: str
    default: Mode
    keys: Callable[[Card], Iterable[tuple[str, Field]]]
    reason: str


class CleanupError(ValueError):
    """A value-free error in cleanup configuration or preconditions."""


def _targets(evidence: Evidence) -> tuple[Field, ...]:
    if evidence.changes:
        return tuple(change.field for change in evidence.changes)
    return evidence.fields if evidence.choices else ()


class Engine:
    def __init__(self, rules: Iterable[Rule | SharedRule], overrides: Mapping[str, Mode] | None = None) -> None:
        rules = tuple(rules)
        defaults = {rule.id: rule.default for rule in rules}
        if len(defaults) != len(rules):
            raise CleanupError("Cleanup rule IDs must be unique.")
        self._entries = tuple((rule, (overrides or {}).get(rule.id, rule.default)) for rule in rules)
        modes = tuple(Mode)
        for rule, mode in self._entries:
            if modes.index(mode) < modes.index(rule.default):
                raise CleanupError(f"{rule.id} cannot use a mode that bypasses its approval or review requirement.")
        if set(overrides or ()) - defaults.keys():
            raise CleanupError("A cleanup override names an unavailable rule.")

    def scan(self, card: Card) -> Iterable[Finding]:
        """Report independent findings and hold overlapping changes for review."""
        findings = tuple(self._evaluate(card))
        reads = defaultdict(set)
        writes = defaultdict(set)
        for result in findings:
            for field in result.evidence.fields:
                reads[field].add(result.rule_id)
            for field in _targets(result.evidence):
                writes[field].add(result.rule_id)
        for result in findings:
            targets = _targets(result.evidence)
            conflicts = set()
            for field in targets:
                conflicts.update(reads[field] | writes[field])
            if targets:
                for field in result.evidence.fields:
                    conflicts.update(writes[field])
            conflicts.discard(result.rule_id)
            if conflicts:
                mode = Mode.APPROVAL if result.mode == Mode.AUTOMATIC else result.mode
                result = replace(result, mode=mode, blocked_by=tuple(sorted(conflicts)))
            yield result

    def revalidate(self, previous: Finding, original: Card, current: Card) -> Finding | None:
        """Require a fresh scan when a prior finding's original input changes."""
        if (original.version, original.properties) != (current.version, current.properties):
            return None
        return next((result for result in self.scan(current) if result == previous), None)

    def _evaluate(self, card: Card) -> Iterable[Finding]:
        contexts = {}
        modes = tuple(Mode)
        for rule, mode in self._entries:
            if mode == Mode.IGNORE or isinstance(rule, SharedRule):
                continue
            if rule.prepare not in contexts:
                contexts[rule.prepare] = rule.prepare(card)
            for evidence in rule.evaluate(contexts[rule.prepare]):
                effective = max(mode, evidence.minimum_mode, key=modes.index)
                if effective == Mode.IGNORE:
                    continue
                if effective == Mode.MANUAL or not (evidence.changes or evidence.choices):
                    effective = Mode.MANUAL
                    evidence = Evidence(evidence.reason, evidence.fields, evidence.confidence)
                yield Finding(rule.id, effective, evidence)

    def scan_session(self, cards: Iterable[Card]) -> Iterable[Iterable[Finding]]:
        """Yield findings in contact order, including exact shared-value warnings."""
        cards = tuple(cards)
        shared_rules = [rule for rule, mode in self._entries
                        if isinstance(rule, SharedRule) and mode != Mode.IGNORE]
        shared_evidence: dict[int, list[Finding]] = {}
        for rule in shared_rules:
            owners: dict[str, dict[int, list[Field]]] = {}
            for index, card in enumerate(cards):
                for key, field in rule.keys(card):
                    owners.setdefault(key, {}).setdefault(index, []).append(field)
            for contacts in owners.values():
                if len(contacts) > 1:
                    for index, fields in contacts.items():
                        evidence = Evidence(rule.reason, tuple(fields), Confidence.HIGH)
                        shared_evidence.setdefault(index, []).append(Finding(rule.id, Mode.MANUAL, evidence))
        for index, card in enumerate(cards):
            yield (*self.scan(card), *shared_evidence.get(index, ()))
