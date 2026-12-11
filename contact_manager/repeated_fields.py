"""Conservative review of repeated values within one original record."""

from collections import defaultdict

from .cleanup import Field, Mode, Rule
from .contact_fields import entries, finding

_SINGLE = {"ANNIVERSARY", "BDAY", "GENDER", "KIND", "N", "PRODID", "REV", "UID"}


def _identical(card, name):
    seen = {}
    for entry in entries(card, name):
        if not entry.text or entry.prop.group:
            continue
        first = seen.setdefault(entry.prop, entry)
        if first != entry:
            yield finding("The earlier property has the same value and all property metadata.",
                          entry.edit(None), fields=(first.field, entry.field))


def _singletons(card):
    names = _SINGLE | ({"FN"} if card.version != "4.0" else set())
    matches = defaultdict(list)
    for i, prop in enumerate(card.properties):
        if prop.name in names:
            matches[prop.name].append(Field(prop.name, i))
    for fields in matches.values():
        if len(fields) > 1:
            yield finding("This single-value property has multiple occurrences. Review the values and linked metadata.",
                          fields=tuple(fields), choices=("select-value", "review-metadata"))


def build_rules() -> tuple[Rule, ...]:
    return (
        Rule("R109", Mode.AUTOMATIC, lambda card: _identical(card, "URL")),
        Rule("R122", Mode.APPROVAL, lambda card: _identical(card, "NOTE")),
        Rule("R154", Mode.APPROVAL, _singletons),
    )
