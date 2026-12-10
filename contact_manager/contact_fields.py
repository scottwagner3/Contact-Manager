"""Read-only property helpers used by the phone, email and postal rules."""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .cleanup import Change, Confidence, Evidence, Field, Mode
from .vcf import Card, Property

_TYPES = {"mobile": "CELL", "cellular": "CELL", "business": "WORK", "office": "WORK", "residential": "HOME"}
_BARE_LABELS = {"home", "work", "pref", "voice", "fax", "cell", "pager", "text", "textphone",
                "video", "other", "dom", "intl", "postal", "parcel", *_TYPES}
_ESCAPED = re.compile(r"\\([\\;,nN])")
_SPLIT = re.compile(r"\\[\s\S]|([;,])")


def split_value(value: str, delimiters: str) -> list[str]:
    parts = []
    start = 0
    for match in _SPLIT.finditer(value):
        if match[1] and match[1] in delimiters:
            parts.append(value[start:match.start()])
            start = match.end()
    return [*parts, value[start:]]


def unescape(value: str) -> str:
    return _ESCAPED.sub(lambda match: "\n" if match[1] in "nN" else match[1], value)


@dataclass(frozen=True, slots=True)
class Entry:
    field: Field
    prop: Property

    @property
    def text(self) -> str:
        return self.prop.text or ""

    def edit(self, value: str | None) -> Change:
        return Change(self.field, self.text, value)

    @property
    def plain(self) -> bool:
        return not self.prop.group and all(
            key == "TYPE" or (not value and key.casefold() in _BARE_LABELS)
            for key, value in self.prop.parameters
        )

    @property
    def parameters(self) -> tuple[tuple[str, str], ...]:
        return tuple((key, val.decode("ascii")) for key, val in self.prop.parameters)


def entries(card: Card, name: str, *, limit: int = 4096) -> Iterable[Entry]:
    for index, prop in enumerate(card.properties):
        if prop.name == name and prop.text is not None and len(prop.text) <= limit:
            yield Entry(Field(name, index), prop)


def finding(reason: str, *changes: Change, fields: tuple[Field, ...] = (),
            confidence: Confidence = Confidence.HIGH, minimum: Mode = Mode.AUTOMATIC,
            choices: tuple[str, ...] = ()) -> Evidence:
    return Evidence(reason, fields or tuple(change.field for change in changes), confidence, changes, minimum, choices)


def _is_label(key: str, value: bytes) -> bool:
    return key == "TYPE" or (not value and key.casefold() in _BARE_LABELS)


def _normalize(token: str) -> str:
    # Case normalization is safe on explicitly recognized labels only.
    lower = token.casefold()
    return _TYPES.get(lower, lower.upper() if lower in _BARE_LABELS else token)


def _labels(entry: Entry) -> frozenset[str]:
    labels = []
    for key, value in entry.prop.parameters:
        if _is_label(key, value):
            labels.extend(_normalize(token) for token in (value.decode("latin-1").strip('"') if value else key).split(","))
    return frozenset(labels)


def labels(entries: Iterable[Entry], *, mobile_default: bool = False, legacy: bool = False):
    for entry in entries:
        if entry.prop.group or any(key in {"LABEL", "X-ABLABEL"} for key, _ in entry.prop.parameters):
            continue
        if mobile_default:
            # A custom or unknown parameter may carry a meaningful label.
            if entry.plain and _labels(entry) <= {"VOICE", "PREF"}:
                parameters = entry.parameters
                type_positions = [i for i, (key, _) in enumerate(parameters) if key == "TYPE"]
                if len(type_positions) > 1:
                    continue
                if type_positions:
                    index = type_positions[0]
                    original = parameters[index][1]
                    cell = original[:-1] + ',CELL"' if original.startswith('"') else original + ",CELL"
                    updated = (*parameters[:index], ("TYPE", cell), *parameters[index + 1:])
                else:
                    updated = (*parameters, ("CELL", "") if legacy else ("TYPE", "CELL"))
                yield finding(
                    "This phone has no specific label. Mobile is the configured default and is not a verified number type.",
                    Change(entry.field, entry.text, entry.text, updated),
                )
            continue
        if not any(_is_label(key, value) for key, value in entry.prop.parameters):
            continue
        try:
            parameters = entry.parameters
        except UnicodeDecodeError:
            continue
        updated = []
        for key, value in parameters:
            if key == "TYPE" and re.fullmatch(r'"?[A-Za-z,-]+"?', value):
                tokens = value.strip('"').split(",")
                replacement = ",".join(map(_normalize, tokens))
                updated.append((key, f'"{replacement}"' if value.startswith('"') else replacement))
            elif _is_label(key, value) and not value:
                updated.append((_normalize(key), value))
            else:
                updated.append((key, value))
        if tuple(updated) != parameters:
            yield finding("Standard labels have an equivalent canonical spelling. Custom metadata is preserved.",
                          Change(entry.field, entry.text, entry.text, tuple(updated)))


def split_finding(entry: Entry, values: list[str], reason: str) -> Evidence:
    if not entry.plain or any(key == "PREF" or b"PREF" in value.upper().split(b",")
                              or not value.isascii() for key, value in entry.prop.parameters):
        return finding("Several values are present. Review labels or linked metadata before separating them.",
                       fields=(entry.field,), confidence=Confidence.LOW)
    return finding(
        reason, entry.edit(values[0]),
        *(Change(Field(entry.field.name, None), None, value, entry.parameters) for value in values[1:]),
        confidence=Confidence.MEDIUM,
    )


def duplicates(items: Iterable[tuple[Entry, str | None]], *, labels_differ: bool = False):
    exact = {}
    by_metadata = {}
    for entry, identity in items:
        if identity is None or entry.prop.group:
            continue
        parameters = entry.prop.parameters
        key = identity, parameters
        metadata = tuple((name, val) for name, val in parameters if not _is_label(name, val))
        label_key = _labels(entry)
        earlier = exact.setdefault(key, entry)
        if labels_differ:
            first = by_metadata.setdefault((identity, metadata), entry)
            if first.field != entry.field and _labels(first) != label_key:
                yield finding(
                    "Equivalent values have different labels. Decide whether to retain them separately or consolidate their labels.",
                    fields=(first.field, entry.field), confidence=Confidence.MEDIUM,
                    minimum=Mode.APPROVAL, choices=("retain-both", "consolidate-labels"),
                )
        elif earlier.field != entry.field:
            yield finding("Equivalent values have identical labels and property metadata.",
                          entry.edit(None), fields=(earlier.field, entry.field))


def labeled_notes(card: Card, name_pattern: str, target: str, parse: Callable[[str], str | None]):
    present = {unescape(item.text) for item in entries(card, target)}
    pattern = re.compile(rf"(?:{name_pattern})[ ]*:[ ]*(.+)", re.IGNORECASE)
    for note in entries(card, "NOTE"):
        for line in unescape(note.text).splitlines():
            match = pattern.fullmatch(line.strip())
            candidate = parse(match[1]) if match else None
            if candidate and candidate not in present:
                yield finding("A labeled line provides an unambiguous value. Confirm extraction and choose whether to retain the note text.",
                              Change(Field(target, None), None, candidate), fields=(note.field,),
                              confidence=Confidence.MEDIUM, choices=("keep-note", "review-note-removal"))
                present.add(candidate)
