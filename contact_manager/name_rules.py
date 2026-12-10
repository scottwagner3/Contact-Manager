"""Batch 3A name rules over the original vCard property values."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from .cleanup import Change, Confidence, Evidence, Field, Mode, Rule
from .vcf import Card

_FAMILY, _GIVEN, _ADDITIONAL, _PREFIX, _SUFFIX = range(5)
_PREFIXES = frozenset({"dr", "mr", "mrs", "ms", "mx", "prof", "rev"})
_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv"})
_PARTICLES = frozenset({"al", "bin", "da", "de", "del", "della", "di", "dos", "du", "la", "le", "ten", "ter", "van", "von"})
_PLACEHOLDERS = frozenset({"unknown", "unnamed", "no name", "n/a", "placeholder"})
_SIMPLE = re.compile(r"[A-Za-z]{3,}")
_WORD = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", re.UNICODE)
_SEPARATORS = re.compile(r"\\[\s\S]|([;,])")
_NICKNAME = re.compile(r"""(?<!\S)(?:"([^"]+)"|“([^”]+)”|\(([^()]+)\))(?!\S)""")
_DECORATION = re.compile(r"(?:[★☆♥♡\U0001f300-\U0001faff][\ufe0f\U0001f3fb-\U0001f3ff]?)+")
_TRAILING_PUNCTUATION = re.compile(r"(?:(?:\\,){2,}|(?<![.])[.]{2})$")


class NameOrder(StrEnum):
    GIVEN_FAMILY = "given-family"
    FAMILY_GIVEN = "family-given"


@dataclass(frozen=True, slots=True)
class Text:
    field: Field
    value: str

    def change(self, after: str) -> Change:
        return Change(self.field, self.value, after)


def _text(card: Card, name: str) -> Text | None:
    matches = [(index, prop) for index, prop in enumerate(card.properties) if prop.name == name]
    if len(matches) == 1:
        index, prop = matches[0]
        if not prop.group and prop.text is not None and len(prop.text) <= 1024:
            return Text(Field(name, index), prop.text)
    return None


def _split(value: str, delimiter: str) -> list[str]:
    parts = []
    start = 0
    for match in _SEPARATORS.finditer(value):
        if match[1] == delimiter:
            parts.append(value[start:match.start()])
            start = match.end()
    return [*parts, value[start:]]


def _space(value: str) -> str:
    return re.sub(r" +", " ", value.strip(" "))


def _words(value: str) -> list[str]:
    return _space(value).split(" ")


def _casefold(value: str) -> str:
    return _space(value).casefold()


def _evidence(reason: str, *changes: Change, fields: tuple[Field, ...] = (),
              confidence: Confidence = Confidence.HIGH) -> Evidence:
    return Evidence(reason, fields or tuple(change.field for change in changes), confidence, changes)


@dataclass(slots=True)
class Names:
    card: Card
    full: Text | None
    structured: Text | None
    parts: list[str] | None
    organization: Text | None
    person: bool

    @classmethod
    def read(cls, card: Card) -> "Names":
        full, structured = _text(card, "FN"), _text(card, "N")
        parts = _split(structured.value, ";") if structured else []
        if len(parts) != 5 or any(len(_split(part, ",")) != 1 for part in parts):
            parts = None
        organization = _text(card, "ORG")
        org_name = _split(organization.value, ";")[0] if organization else ""
        explicit_nonperson = any(
            prop.name == "KIND" and (prop.text or "").casefold() not in {"", "individual"}
            for prop in card.properties
        )
        person = not explicit_nonperson and not (
            org_name and (not parts or not any(part.strip() for part in parts))
            and (not full or not full.value.strip() or _casefold(full.value) == _casefold(org_name))
        )
        return cls(card, full, structured, parts, organization, person)

    def edit_part(self, index: int, value: str) -> Change:
        parts = self.parts.copy()
        parts[index] = value
        return self.structured.change(";".join(parts))

    def display(self, order: NameOrder = NameOrder.GIVEN_FAMILY) -> str:
        if not self.parts:
            return ""
        family, given, additional, prefix, suffix = map(_space, self.parts)
        parts = (prefix, given, additional, family, suffix)
        if order == NameOrder.FAMILY_GIVEN:
            parts = (prefix, family, given, additional, suffix)
        return " ".join(part for part in parts if part)

    def fields(self):
        if self.full:
            yield self.full, [self.full.value]
        if self.structured and self.parts:
            yield self.structured, self.parts


def _english_or_unspecified(card: Card, field: Field) -> bool:
    return all(key != "LANGUAGE" or value.strip(b'"').lower().split(b"-")[0] == b"en"
               for key, value in card.properties[field.index].parameters)


def _special_word(word: str) -> bool:
    lower = word.casefold()
    return lower in _PARTICLES or lower.startswith(("mc", "mac", "o'", "o’"))


def _standard_case(value: str) -> str | None:
    # Only simple single ASCII words with an all-lowercase or all-uppercase pattern.
    word = _space(value)
    if (_SIMPLE.fullmatch(word) and not _special_word(word)
            and word.lower() not in _PLACEHOLDERS and (word.islower() or word.isupper())):
        return value.replace(word, word.capitalize(), 1)
    return None


def _capitalization(names: Names):
    if not names.parts or not all(_SIMPLE.fullmatch(_space(names.parts[index])) for index in (_FAMILY, _GIVEN)):
        return
    family, given, additional, prefix, suffix = names.parts
    preferred_family = _standard_case(family) or family
    preferred_given = _standard_case(given) or given
    full = names.full
    if not _english_or_unspecified(names.card, names.structured.field) or (
        full and not _english_or_unspecified(names.card, full.field)
    ):
        return

    canonical = _space(" ".join((prefix, preferred_given, additional, preferred_family, suffix)))
    matching_display = full and _casefold(full.value) == _casefold(names.display())
    updated = ";".join((preferred_family, preferred_given, additional, prefix, suffix))
    if full and full.value.strip() and not matching_display and updated != names.structured.value:
        yield _evidence("The display does not corroborate a casing change to the structured name.",
                        fields=(names.structured.field, full.field), confidence=Confidence.LOW)
        return
    if matching_display and _space(full.value) != canonical and not (full.value.islower() or full.value.isupper()):
        yield _evidence("The display name uses different intentional or ambiguous casing. Review both spellings.",
                        fields=(names.structured.field, full.field), confidence=Confidence.LOW)
        return

    if updated != names.structured.value:
        yield _evidence("The structured name has uniform casing on a simple given or family name.",
                        names.structured.change(updated))
    if matching_display and _space(full.value) != canonical and not any((additional, prefix, suffix)):
        replacements = {
            _casefold(part): _space(part) for part in (preferred_given, preferred_family)
            if not _special_word(_space(part))
        }
        candidate = re.sub(
            r"[A-Za-z]+", lambda match: replacements.get(match[0].casefold(), match[0]), full.value
        )
        if candidate != full.value:
            yield _evidence("The uniformly cased display name matches the simple structured name.",
                            full.change(candidate))


def _spacing(names: Names):
    for field, parts in names.fields():
        updated = [_space(part) if not any(ch in part for ch in "\\\t\n\r") else part for part in parts]
        candidate = (";" if field.field.name == "N" else "").join(updated)
        if candidate != field.value and any(updated):
            yield _evidence("Leading, trailing or repeated ASCII spaces surround name text.", field.change(candidate))


def _affix(names: Names, words: frozenset[str], destination: int, leading: bool):
    if not names.parts:
        return
    candidates = []
    for index in (_GIVEN, _FAMILY):
        raw = names.parts[index]
        left, sep, right = raw.strip(" ").partition(" ") if leading else raw.strip(" ").rpartition(" ")
        token, remaining = (left, right) if leading else (right, left)
        if sep and token.rstrip(".").casefold() in words and all(_WORD.fullmatch(w) for w in _words(remaining)):
            candidates.append((index, token, remaining.strip(" ")))
    if not candidates:
        return
    if len(candidates) != 1 or names.parts[destination].strip():
        yield _evidence("An apparent affix conflicts with another token or the existing prefix or suffix.",
                        fields=(names.structured.field,), confidence=Confidence.LOW)
        return
    source, token, remaining = candidates[0]
    parts = names.parts.copy()
    parts[source], parts[destination] = remaining, token
    label = "prefix" if leading else "suffix"
    yield _evidence(f"A recognized {label} token appears at the edge of a structured name component.",
                    names.structured.change(";".join(parts)))


def _split_full_name(names: Names):
    if not names.parts or names.parts[_ADDITIONAL] or bool(names.parts[_GIVEN]) == bool(names.parts[_FAMILY]):
        return
    present = names.parts[_GIVEN] or names.parts[_FAMILY]
    words = _words(present)
    if len(words) < 2:
        return
    if len(words) != 2 or any(
        not _WORD.fullmatch(word) or word.casefold() in _PREFIXES | _SUFFIXES | _PARTICLES
        for word in words
    ) or not names.full or _casefold(names.full.value) != _casefold(present):
        yield _evidence("A single structured component has multiple words. Their roles are uncertain.",
                        fields=(names.structured.field,), confidence=Confidence.LOW)
        return
    parts = names.parts.copy()
    parts[_GIVEN], parts[_FAMILY] = words
    yield _evidence("The display name repeats both words stored in one component. Confirm the proposed given and family order.",
                    names.structured.change(";".join(parts)), confidence=Confidence.MEDIUM)


def _reverse(names: Names):
    if not names.parts or not names.full or any(names.parts[2:]):
        return
    family, given = map(_space, names.parts[:2])
    if not _WORD.fullmatch(family) or not _WORD.fullmatch(given) or _casefold(given) == _casefold(family):
        return
    # An explicit comma is meaningful evidence. Plain family-first display is valid.
    pieces = names.full.value.replace(r"\,", ",").split(",")
    if len(pieces) == 2 and tuple(map(_casefold, pieces)) == (_casefold(given), _casefold(family)):
        parts = [names.parts[_GIVEN], names.parts[_FAMILY], *names.parts[2:]]
        yield _evidence("The comma-marked display puts the structured given name in the explicit family position.",
                        names.structured.change(";".join(parts)), confidence=Confidence.MEDIUM)


def _annotations(value: str):
    for match in _NICKNAME.finditer(value):
        nickname = next(group for group in match.groups() if group is not None)
        remainder = _space(value[:match.start()] + value[match.end():])
        yield nickname, remainder


def _nickname(names: Names):
    if not names.parts:
        return
    given = list(_annotations(names.parts[_GIVEN]))
    display = list(_annotations(names.full.value)) if names.full else []
    if not given and not display:
        return
    source = names.structured if given else names.full
    nickname, remainder = (given or display)[0]
    if len(given) > 1 or len(display) > 1 or (
        given and display and given[0][0] != display[0][0]
    ) or not _WORD.fullmatch(nickname) or nickname.isupper() or (
        given and not _WORD.fullmatch(remainder)
    ) or (not given and _casefold(remainder) != _casefold(names.display())):
        yield _evidence("An explicit name annotation could have a meaning other than a nickname.",
                        fields=(source.field,), confidence=Confidence.LOW)
        return
    if names.card.version == "2.1" or any(prop.name == "NICKNAME" for prop in names.card.properties):
        yield _evidence("The card has an existing nickname or its version lacks a standard nickname property.",
                        fields=(source.field,), confidence=Confidence.LOW)
        return
    addition = Change(Field("NICKNAME", None), None, nickname)
    changes = (names.edit_part(_GIVEN, remainder), addition) if given else (addition,)
    yield _evidence("Quotes or parentheses mark a possible nickname. The supplied display name is preserved.",
                    *changes, fields=(source.field, addition.field), confidence=Confidence.MEDIUM)


def _special_case(names: Names):
    if not names.parts or not names.full:
        return
    family = _space(names.parts[_FAMILY])
    if not family or not any(_special_word(word) for word in _words(family)):
        return
    canonical = names.display()
    if _casefold(names.full.value) != _casefold(canonical):
        return
    if not (family.islower() or family.isupper()):
        tokens = list(re.finditer(r"[^ ]+", names.full.value))
        preceding = sum(len(_words(names.parts[i])) for i in (_PREFIX, _GIVEN, _ADDITIONAL) if _space(names.parts[i]))
        start, end = tokens[preceding].start(), tokens[preceding + len(_words(family)) - 1].end()
        original_family = names.full.value[start:end]
        if _space(original_family) != family:
            candidate = names.full.value[:start] + family + names.full.value[end:]
            yield _evidence("The structured family name records special capitalization for the same display name.",
                            names.full.change(candidate), confidence=Confidence.MEDIUM)
    elif family.islower() or family.isupper():
        normalized = re.fullmatch(r"(?i:mc)([a-zA-Z]{3,})|(?i:o)(['’])([a-zA-Z]{3,})", family)
        if normalized:
            candidate = "Mc" + normalized[1].capitalize() if normalized[1] else "O" + normalized[2] + normalized[3].capitalize()
            if candidate != family:
                yield _evidence("The uniform-case family name matches a built-in Mc or O-apostrophe pattern. Confirm the spelling.",
                                names.edit_part(_FAMILY, candidate), confidence=Confidence.MEDIUM)
        else:
            yield _evidence("Family-name particles or special casing may follow a language convention.",
                            fields=(names.structured.field,), confidence=Confidence.LOW)


def _missing_family(names: Names):
    if not names.full or not names.parts or names.parts[_FAMILY].strip():
        return
    given = _space(names.parts[_GIVEN])
    full = _space(names.full.value)
    # A single display token can be a valid mononym. Avoid interpreting it.
    if not full or " " not in full or given and _casefold(full) == _casefold(names.display()):
        return
    if names.organization and _casefold(full) == _casefold(_split(names.organization.value, ";")[0]):
        return
    yield _evidence("The display has multiple words and the structured family component is blank.",
                    fields=(names.structured.field, names.full.field), confidence=Confidence.LOW)


def _decorations(names: Names):
    for field, parts in names.fields():
        updated = []
        found = False
        for part in parts:
            tokens = _words(part)
            without = [token for token in tokens if not _DECORATION.fullmatch(token)]
            found |= bool(_DECORATION.search(part))
            if len(without) != len(tokens) and _space(part) == part and any(_WORD.fullmatch(word) for word in without):
                updated.append(" ".join(without))
            else:
                updated.append(part)
        if updated != parts:
            yield _evidence("Standalone decorative symbols or emoji can be removed after approval.",
                            field.change((";" if field.field.name == "N" else "").join(updated)),
                            confidence=Confidence.MEDIUM)
        elif found:
            yield _evidence("An embedded symbol or emoji needs review to avoid changing the name.",
                            fields=(field.field,), confidence=Confidence.LOW)


def _display_candidate(names: Names, order: NameOrder) -> str:
    if not names.parts or not any(names.parts[:2]) or any(
        not all(_WORD.fullmatch(word) for word in _words(part))
        for part in names.parts[:3] if part.strip()
    ):
        return ""
    return names.display(order)


def _display_mismatch(names: Names, order: NameOrder):
    if not names.full or not names.full.value.strip():
        return
    target = _display_candidate(names, order)
    full = names.full.value
    if not target or not all(_WORD.fullmatch(word) for word in _words(full)):
        return
    if _casefold(full) in {_casefold(names.display(option)) for option in NameOrder}:
        return
    yield _evidence("The display text differs from the structured name. It may be an intentional display preference.",
                    names.full.change(target), confidence=Confidence.MEDIUM)


def _display_order(names: Names, order: NameOrder | None):
    if not order or not names.full:
        return
    target = _display_candidate(names, order)
    other = next(choice for choice in NameOrder if choice != order)
    if target and _casefold(names.full.value) == _casefold(names.display(other)) and _casefold(target) != _casefold(names.full.value):
        yield _evidence("The display contains the same name components in the opposite order from the selected preference.",
                        names.full.change(target))


def _placeholder(names: Names):
    fields = tuple(field.field for field, parts in names.fields()
                   if any(_casefold(part) in _PLACEHOLDERS for part in parts))
    if fields:
        yield _evidence("A name component matches an explicit placeholder spelling.",
                        fields=fields, confidence=Confidence.MEDIUM)


def _corroborated_display(names: Names, cleaner: Callable[[str], str], reason: str):
    if names.full and names.parts:
        old = names.full.value
        candidate = cleaner(old)
        if candidate != old and candidate and candidate == names.display():
            yield _evidence(reason, names.full.change(candidate), fields=(names.full.field, names.structured.field))


def _missing_display(names: Names, order: NameOrder):
    if names.full and names.full.value.strip():
        return
    # Multiple or grouped display values are intentional data. Do not add another.
    if not names.full and any(prop.name == "FN" for prop in names.card.properties):
        return
    if not names.parts and any(prop.name == "N" for prop in names.card.properties):
        return
    candidate = _display_candidate(names, order) if names.person else ""
    if not candidate and names.organization and not any(names.parts or ()):
        candidate = _split(names.organization.value, ";")[0]
    if candidate and candidate.strip() and not any(ch in candidate for ch in "\\\r\n,;"):
        edit = names.full.change(candidate) if names.full else Change(Field("FN", None), None, candidate)
        yield _evidence("The display is blank and the supplied name or organization gives an explicit display value.", edit)


def build_rules(order: NameOrder | None = None) -> tuple[Rule, ...]:
    preferred = order or NameOrder.GIVEN_FAMILY

    def for_names(evaluate, *, include_organizations=False):
        def check(card):
            names = Names.read(card)
            if names.person or include_organizations:
                yield from evaluate(names)
        return check

    return (
        Rule("R001", Mode.AUTOMATIC, for_names(_capitalization)),
        Rule("R002", Mode.AUTOMATIC, for_names(_spacing)),
        Rule("R003", Mode.APPROVAL, for_names(lambda names: _affix(names, _PREFIXES, _PREFIX, True))),
        Rule("R004", Mode.APPROVAL, for_names(lambda names: _affix(names, _SUFFIXES, _SUFFIX, False))),
        Rule("R005", Mode.APPROVAL, for_names(_split_full_name)),
        Rule("R006", Mode.APPROVAL, for_names(_reverse)),
        Rule("R007", Mode.APPROVAL, for_names(_nickname)),
        Rule("R008", Mode.APPROVAL, for_names(_special_case)),
        Rule("R009", Mode.MANUAL, for_names(_missing_family)),
        Rule("R010", Mode.APPROVAL, for_names(_decorations)),
        Rule("R127", Mode.APPROVAL, for_names(lambda names: _display_mismatch(names, preferred))),
        Rule("R128", Mode.APPROVAL, for_names(lambda names: _display_order(names, order))),
        Rule("R135", Mode.MANUAL, for_names(_placeholder)),
        Rule("R136", Mode.AUTOMATIC, for_names(lambda names: _corroborated_display(
            names, lambda value: _TRAILING_PUNCTUATION.sub("", value),
            "Removing repeated trailing punctuation makes the display exactly match the structured name.",
        ))),
        Rule("R137", Mode.AUTOMATIC, for_names(lambda names: _corroborated_display(
            names, lambda value: value.removeprefix("\ufeff"),
            "Removing a leading byte-order-mark character makes the display exactly match the structured name.",
        ))),
        Rule("R145", Mode.AUTOMATIC, for_names(lambda names: _missing_display(names, preferred), include_organizations=True)),
    )
