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
    after: str


@dataclass(frozen=True, slots=True)
class Evidence:
    reason: str
    fields: tuple[Field, ...]
    confidence: Confidence
    changes: tuple[Change, ...] = ()


@dataclass(frozen=True, slots=True)
class Finding:
    rule_id: str
    mode: Mode
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    default: Mode
    evaluate: Callable[[Card], Iterable[Evidence]]


class CleanupError(ValueError):
    """A value-free error in cleanup configuration or preconditions."""


class Engine:
    def __init__(self, rules: Iterable[Rule], overrides: Mapping[str, Mode] | None = None) -> None:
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
        for rule, mode in self._entries:
            if mode == Mode.IGNORE:
                continue
            for evidence in rule.evaluate(card):
                if mode == Mode.MANUAL:
                    evidence = Evidence(evidence.reason, evidence.fields, evidence.confidence)
                effective_mode = mode if evidence.changes else Mode.MANUAL
                yield Finding(rule.id, effective_mode, evidence)
