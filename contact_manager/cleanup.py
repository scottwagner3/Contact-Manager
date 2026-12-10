"""Deterministic, read-only cleanup planning shared by rule batches."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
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
        """Evaluate rules against the original, without composing or applying edits."""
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
