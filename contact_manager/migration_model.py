"""Compatibility findings attached to an exact planned export selection."""

from collections import Counter
from dataclasses import asdict, dataclass, field

from .storage import StorageError


@dataclass(frozen=True, slots=True)
class Finding:
    level: str
    code: str
    message: str
    contact: str | None = None
    field: str | None = None
    position: int | None = None
    group: str | None = None


@dataclass(slots=True)
class Findings:
    items: list[Finding] = field(default_factory=list)
    allow_exclusions: bool = False

    def add(self, level, code, message, record=None, index=None):
        if len(self.items) >= 50_000:
            raise StorageError("Compatibility review exceeds its limit. Export a smaller contact selection.")
        prop = record.card.properties[index] if record is not None and index is not None else None
        self.items.append(Finding(level, code, message, record.id if record is not None else None,
                                  prop.name if prop else None, index + 1 if prop else None, prop.group if prop else None))

    def omit(self, code, message, record, index):
        self.add("exclude" if self.allow_exclusions else "block", code, message, record, index)

    def counts(self):
        return Counter(item.level for item in self.items)

    def public(self, full=False):
        if full:
            return [asdict(item) for item in self.items]
        # Show issues grouped by rule and field. The downloadable report lists
        # all contacts and exact source property positions for batch review.
        counts = Counter((item.level, item.code, item.message, item.field) for item in self.items)
        priority = {"block": 0, "exclude": 1, "transform": 2, "warning": 3}
        return [{"level": level, "code": code, "message": message, "field": name, "count": count}
                for (level, code, message, name), count in sorted(counts.items(), key=lambda value: (
                    priority[value[0][0]], value[0][1], value[0][3] or ""))[:150]]
