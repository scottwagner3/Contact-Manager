"""Preservation-first findings for remaining non-duplicate contact fields."""

import base64
import re
from datetime import date, time
from urllib.parse import urlsplit

from .cleanup import Change, Confidence, Field, Mode, Rule
from .contact_fields import entries, finding, labeled_notes, labels, split_value, unescape

_DATE_FIELDS = {"BDAY", "ANNIVERSARY"}
_SINGLE_FIELDS = _DATE_FIELDS | {"N", "KIND", "UID", "REV", "PRODID", "GENDER", "BIRTHPLACE", "DEATHDATE", "DEATHPLACE"}
_EMPTY_OPTIONAL = {"NICKNAME", "NOTE", "ROLE", "TITLE", "URL"}
_TRANSPORT = {"VERSION", "UID", "REV", "PRODID"}
_TEXT_FIELDS = _SINGLE_FIELDS | _EMPTY_OPTIONAL | {
    "FN", "ORG", "TEL", "EMAIL", "ADR", "IMPP", "RELATED", "CATEGORIES", "TZ",
}
_BAD_CONTROLS = re.compile(r"[\x01-\x08\x0b-\x1f\x7f-\x9f]")
_MOJIBAKE = re.compile(r"(?:Ã[\u0080-\u00bf]|â[€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ][\u0080-\u20ac])")
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.I)
_COMPLETE = re.compile(r"(\d{4})(-?)(\d{2})\2(\d{2})", re.ASCII)
_MONTH_DAY = re.compile(r"--(\d{2})-?(\d{2})", re.ASCII)
_MONTH = re.compile(r"(?:[0-9]{4}-|--)([0-9]{2})")
_DAY = re.compile(r"---([0-9]{2})")
_CLOCK = re.compile(r"([0-9]{2})([0-9]{2})?([0-9]{2})?(Z|[+-][0-9]{2}(?:[0-9]{2})?)?")
_PHOTO_SIGNATURES = {
    "jpeg": ((b"\xff\xd8\xff",), 8),
    "png": ((b"\x89PNG\r\n\x1a\n",), 45),
    "gif": ((b"GIF87a", b"GIF89a"), 14),
}
_DATA_IMAGE = re.compile(rb"data:image/(jpeg|jpg|png|gif);base64,", re.I)


def _review(reason, *fields):
    return finding(reason, fields=fields, confidence=Confidence.MEDIUM)


def _website(value: str) -> str | None:
    if not value.isascii() or re.search(r'[\s\x00-\x1f\x7f\\<>"{}|^`]', value):
        return None
    try:
        url = urlsplit(value)
        host = (url.hostname or "").removesuffix(".").split(".")
        if (url.scheme in {"http", "https"} and not url.username and not url.password and "@" not in url.netloc
                and not url.netloc.endswith(":") and (url.port is None or url.port > 0)
                and len(host) > 1 and host[-1].isalpha() and all(_HOST_LABEL.fullmatch(part) for part in host)
                and not re.search(r"%(?![a-fA-F0-9]{2})", value)):
            return value
    except ValueError:
        pass
    return None


def _note_urls(card, label):
    yield from labeled_notes(card, label, "URL", _website)


def _url_in_email(card):
    for entry in entries(card, "EMAIL"):
        if not _website(entry.text):
            continue
        # URL can retain standard home/work/preference labels. Linked or
        # EMAIL-specific labels require a decision about the destination.
        if not entry.plain or not all(
            value.isascii() and set((value.decode().strip('"') if value else key).upper().split(","))
            <= {"HOME", "WORK", "OTHER", "PREF"} for key, value in entry.prop.parameters
        ):
            yield _review("A website appears in an email property with linked or email-specific metadata.", entry.field)
            continue
        yield finding("A complete HTTP or HTTPS URL occupies the email field. The URL and supported labels transfer unchanged.",
                      Change(Field("URL", None), None, entry.text, entry.parameters), entry.edit(None))


def _calendar(year, month, day):
    try:
        date(int(year), int(month), int(day))
        return "valid"
    except ValueError:
        return "invalid"


def _date_status(value: str) -> str:
    # Treat legacy local dates as ambiguous instead of choosing a regional order.
    if match := _COMPLETE.fullmatch(value):
        return _calendar(match[1], match[3], match[4])
    if match := _MONTH_DAY.fullmatch(value):
        return _calendar("2000", *match.groups())
    if match := _MONTH.fullmatch(value):
        return _calendar("2000", match[1], "1") if not value.startswith("0000") else "invalid"
    if match := _DAY.fullmatch(value):
        return _calendar("2000", "1", match[1])
    if re.fullmatch(r"[0-9]{4}", value):
        return "valid" if int(value) else "invalid"
    if "T" in value:
        day, clock = value.split("T", 1)
        status = _date_status(day) if day else "valid"
        if status != "valid":
            return status
        # Recognize standard basic vCard time, including leap seconds.
        if not (match := _CLOCK.fullmatch(clock)):
            return "ambiguous"
        h, m, s, offset = match.groups()
        try:
            time(int(h), int(m or "0"), min(int(s or "0"), 59))
            if int(s or "0") > 60:
                return "invalid"
            if offset and offset != "Z":
                time(int(offset[1:3]), int(offset[3:] or "0"))
        except ValueError:
            return "invalid"
        return "valid"
    return "ambiguous"


def _dates(card, status):
    for name in ("BDAY", "ANNIVERSARY"):
        for entry in entries(card, name):
            if not entry.text or any(key == "VALUE" and value.strip(b'"').lower() == b"text"
                                     for key, value in entry.prop.parameters):
                continue
            if _date_status(entry.text) == status:
                parts = split_value(entry.text, ",;")
                if len(parts) > 1 and all(_date_status(part.strip(" ")) == "valid" for part in parts):
                    continue
                reason = ("The date does not identify one supported calendar representation. Confirm the intended date."
                          if status == "ambiguous" else "The supplied date or time components are outside the supported calendar range.")
                yield _review(reason, entry.field)


def _field_labels(card):
    for name in ("URL", "IMPP"):
        yield from labels(entries(card, name), legacy=card.version == "2.1")


def _label_conflicts(card):
    group_labels = {}
    for label in entries(card, "X-ABLABEL"):
        text = unescape(label.text).strip(" ").casefold()
        text = {"_$!<home>!$_": "home", "_$!<work>!$_": "work"}.get(text, text)
        if label.prop.group and text in {"home", "work"}:
            group_labels.setdefault(label.prop.group, []).append((text, label.field))
    for name in ("TEL", "EMAIL", "ADR", "URL", "IMPP"):
        for entry in entries(card, name):
            standard = {value.strip(b'"').lower() for key, value in entry.prop.parameters if key == "TYPE"}
            markers = group_labels.get(entry.prop.group, ())
            if len(markers) == 1:
                explicit, field = markers[0]
                if (explicit == "home" and standard == {b"work"}) or (explicit == "work" and standard == {b"home"}):
                    yield finding("The standard type conflicts with the property's linked explicit label. Confirm which label is intended.",
                                  fields=(entry.field, field), confidence=Confidence.MEDIUM,
                                  choices=("keep-labels", "review-label-conflict"))


def _note_spacing(card):
    for note in entries(card, "NOTE"):
        if (note.prop.group or note.prop.parameters or not note.text.isprintable()
                or "\n" in unescape(note.text) or note.text.startswith(" ")):
            continue
        candidate = note.text.rstrip(" ")
        if candidate and len(note.text) - len(candidate) >= 2:
            yield finding("Remove excess trailing ASCII spaces from an unindented single-line note.", note.edit(candidate))


def _empty_optional(card):
    for name in sorted(_EMPTY_OPTIONAL):
        for entry in entries(card, name):
            if not entry.text and not entry.prop.parameters and not entry.prop.group:
                yield finding("This optional property is empty and has no labels or linked metadata.", entry.edit(None))


def _multiple(card):
    for name in ("BDAY", "ANNIVERSARY"):
        for entry in entries(card, name):
            parts = split_value(entry.text, ",;")
            if (len(parts) > 1
                    and all(_date_status(part.strip(" ")) == "valid" for part in parts)
                    and not any(key == "VALUE" and value.strip(b'"').lower() == b"text"
                                for key, value in entry.prop.parameters)):
                yield _review("Several date values are present in one date property. Confirm the intended value.", entry.field)


def _sparse(card):
    meaningful = []
    for index, prop in enumerate(card.properties):
        if not prop.group and not prop.parameters:
            if prop.name in _TRANSPORT:
                continue
            if prop.text == "" and prop.name in _EMPTY_OPTIONAL | {"FN", "N", "ORG"}:
                continue
            if prop.name in {"N", "ORG"} and prop.text and set(prop.text) == {";"}:
                continue
        meaningful.append(Field(prop.name, index))
    if not meaningful:
        return "R131", _review("The record contains no recognized contact values. Preserve it pending manual review.")
    if len(meaningful) == 1:
        field = meaningful[0]
        if not card.properties[field.index].text:
            return None
        match field.name:
            case "TEL":
                return "R132", _review("Only a phone property is present. Review whether the record needs identifying information.", field)
            case "EMAIL":
                return "R133", _review("Only an email property is present. Review whether the record needs identifying information.", field)
            case "NOTE":
                return "R134", _review("Only a note is present. Review whether to keep the contact or copy the text to a notes app.", field)
    return None


def _sparse_rule(result, rule_id):
    if result and result[0] == rule_id:
        yield result[1]


def _corrupted_text(card):
    for index, prop in enumerate(card.properties):
        if prop.text and prop.name != "PHOTO" and (_MOJIBAKE.search(prop.text) or _BAD_CONTROLS.search(prop.text)):
            yield _review("The field contains a possible encoding artifact or unexpected control character. Verify the intended spelling.",
                          Field(prop.name, index))


def _photo_payload(prop):
    if prop.text is None:
        types = {value.strip(b'"').lower() if value else key.lower().encode()
                 for key, value in prop.parameters if key in {"TYPE", "MEDIATYPE", "JPEG", "JPG", "PNG", "GIF"}}
        types = {value.removeprefix(b"image/") for value in types}
        source = prop.value
    elif match := _DATA_IMAGE.match(prop.value):
        types, source = {match[1].lower()}, prop.value[match.end():]
    else:
        return None
    if b"jpg" in types:
        types.remove(b"jpg")
        types.add(b"jpeg")
    known = types & {b"jpeg", b"png", b"gif"}
    if len(known) == 1:
        return next(iter(known)).decode("ascii"), source


def _photos(card):
    for index, prop in enumerate(card.properties):
        if prop.name != "PHOTO" or not (payload := _photo_payload(prop)):
            continue
        image_type, encoded = payload
        # The parser already validates base64. Decode just enough to inspect magic
        # bytes and a minimum structural size. No renderer or remote URL is used.
        head = base64.b64decode(encoded[:64], validate=True)
        signatures, minimum_length = _PHOTO_SIGNATURES[image_type]
        field = Field("PHOTO", index)
        if len(head) >= minimum_length and head.startswith(signatures):
            continue
        if prop.group or not head.startswith(signatures):
            yield _review("The embedded photo bytes do not match their declared type. Verify the photo and linked metadata.", field)
        else:
            # Removal is a choice because binary property values must never be
            # included in a scan report or copied into the change model.
            yield finding("The embedded photo is too short for its declared format. Approve removing only that photo or retain it for review.",
                          fields=(field,), confidence=Confidence.HIGH, choices=("keep-photo", "remove-photo-only"))


def _custom_properties(card):
    for index, prop in enumerate(card.properties):
        if not prop.name.startswith("X-"):
            continue
        parameter_names = [key for key, _ in prop.parameters]
        if (any(not value.isascii() for _, value in prop.parameters)
                or len(parameter_names) != len(set(parameter_names))
                or (prop.text and _BAD_CONTROLS.search(prop.text))):
            yield _review("An extension property has potentially incompatible parameter or control-character syntax. Preserve the property.",
                          Field(prop.name, index))


def _long_values(card):
    for index, prop in enumerate(card.properties):
        if prop.text and (prop.name in _TEXT_FIELDS or prop.name.startswith("X-")) and len(prop.text) > 4096:
            yield _review("This text value exceeds the cleanup rule inspection limit. Review the complete value without truncating it.",
                          Field(prop.name, index))


def build_rules() -> tuple[Rule, ...]:
    return (
        Rule("R106", Mode.APPROVAL, lambda card: _note_urls(card, r"website|web site|web page|url")),
        Rule("R107", Mode.AUTOMATIC, _url_in_email),
        Rule("R112", Mode.MANUAL, lambda card: _dates(card, "ambiguous")),
        Rule("R113", Mode.MANUAL, lambda card: _dates(card, "invalid")),
        Rule("R117", Mode.APPROVAL, lambda card: _note_urls(card, r"social(?: media)?(?: profile)?")),
        Rule("R118", Mode.AUTOMATIC, _field_labels),
        Rule("R121", Mode.APPROVAL, _label_conflicts),
        Rule("R123", Mode.AUTOMATIC, _note_spacing),
        Rule("R125", Mode.AUTOMATIC, _empty_optional),
        Rule("R126", Mode.MANUAL, _multiple),
        *(Rule(rule_id, Mode.MANUAL, lambda result, rule_id=rule_id: _sparse_rule(result, rule_id), _sparse)
          for rule_id in ("R131", "R132", "R133", "R134")),
        Rule("R138", Mode.MANUAL, _corrupted_text),
        Rule("R146", Mode.APPROVAL, _photos),
        Rule("R152", Mode.MANUAL, _custom_properties),
        Rule("R153", Mode.MANUAL, _long_values),
    )
