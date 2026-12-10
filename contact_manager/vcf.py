"""Bounded, preservation-first inspection of vCard byte streams."""

import base64
import binascii
import quopri
import re
from collections import Counter
from dataclasses import dataclass
from itertools import zip_longest

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_LINE_BYTES = 4 * 1024 * 1024
MAX_RECORDS = 50_000
MAX_LINES = 1_000_000
MAX_ISSUES = 250

_LINES = re.compile(rb"([^\r\n]*)(?:\r\n|\r|\n|$)")
_TOKEN = re.compile(rb"[A-Za-z0-9-]+")
_DELIMITER = re.compile(rb'[:;"]')
_HEADER_START = re.compile(rb"[A-Za-z0-9.-]+[:;]")
_B64 = re.compile(rb"[a-zA-Z0-9+/=]+")
_BAD_QP = re.compile(rb"=(?![0-9a-fA-F]{2})")
_VERSIONS = {"2.1", "3.0", "4.0"}
_CHARSETS = {
    "UTF-8": "utf-8", "US-ASCII": "ascii", "ASCII": "ascii",
    "ISO-8859-1": "latin-1", "LATIN1": "latin-1", "WINDOWS-1252": "cp1252", "CP1252": "cp1252",
}


class VcfError(ValueError):
    """A safe, value-free diagnostic."""


@dataclass(frozen=True, slots=True)
class Property:
    group: str
    name: str
    parameters: tuple[tuple[str, bytes], ...]
    value: bytes
    text: str | None


@dataclass(frozen=True, slots=True)
class Card:
    start: int
    end: int
    version: str
    properties: tuple[Property, ...]


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    line: int
    blocking: bool = True


@dataclass(frozen=True, slots=True)
class Inspection:
    cards: tuple[Card, ...]
    issues: tuple[Issue, ...]

    @property
    def exportable(self) -> bool:
        return bool(self.cards) and not any(issue.blocking for issue in self.issues)


def _physical_lines(data: bytes):
    for number, match in enumerate(_LINES.finditer(data), 1):
        if match.start() != match.end():
            yield number, match.start(), match.end(), match[1]


def _header(line: bytes) -> tuple[str, str, tuple[tuple[str, bytes], ...], bytes]:
    parts = []
    start = cursor = 0
    # Scan each delimiter once. Semicolons and colons inside quotes are data.
    while True:
        delimiter = _DELIMITER.search(line, cursor, 64 * 1024)
        if delimiter is None or len(parts) > 128:
            raise VcfError("invalid-property")
        cursor = delimiter.end()
        if delimiter[0] == b'"':
            end_quote = line.find(b'"', cursor, 64 * 1024)
            if end_quote == -1:
                raise VcfError("invalid-parameter")
            cursor = end_quote + 1
            continue
        parts.append(line[start:delimiter.start()])
        start = cursor
        if delimiter[0] == b":":
            break
    qualifier = parts[0].split(b".")
    if len(qualifier) > 2 or not all(_TOKEN.fullmatch(piece) for piece in qualifier):
        raise VcfError("invalid-property")
    params = []
    for part in parts[1:]:
        name, equals, value = part.partition(b"=")
        if not _TOKEN.fullmatch(name) or (equals and not value):
            raise VcfError("invalid-parameter")
        params.append((name.decode("ascii").upper(), value if equals else b""))
    group = qualifier[0].decode("ascii").upper() if len(qualifier) == 2 else ""
    return group, qualifier[-1].decode("ascii").upper(), tuple(params), line[cursor:]


def _property(line: bytes, version: str) -> Property:
    group, name, params, value = _header(line)
    options = {key: val.strip(b'"').upper() for key, val in params}
    for key in ("ENCODING", "CHARSET"):
        if sum(param == key for param, _ in params) > 1:
            raise VcfError("ambiguous-encoding")
    if version != "2.1" and any(not val for _, val in params):
        raise VcfError("invalid-parameter")
    encoding = options.get("ENCODING")
    if encoding in (b"B", b"BASE64"):
        try:
            base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError):
            raise VcfError("invalid-binary-value") from None
        if not value:
            raise VcfError("invalid-binary-value")
        return Property(group, name, params, value, None)
    if name == "PHOTO" and value.lower().startswith(b"data:") and b";base64," in value.lower():
        encoded = re.split(rb";base64,", value, maxsplit=1, flags=re.I)[1]
        try:
            if not base64.b64decode(encoded, validate=True):
                raise ValueError
        except (binascii.Error, ValueError):
            raise VcfError("invalid-binary-value") from None
    if encoding == b"QUOTED-PRINTABLE":
        if _BAD_QP.search(value):
            raise VcfError("invalid-quoted-printable")
        payload = quopri.decodestring(value)
    elif encoding in (None, b"7BIT", b"8BIT"):
        payload = value
    else:
        raise VcfError("unsupported-encoding")
    try:
        charset = options.get("CHARSET", b"UTF-8").decode("ascii")
        # vCard 4.0 is UTF-8, including extension properties.
        if version == "4.0" and charset != "UTF-8":
            raise KeyError
        text = payload.decode(_CHARSETS[charset])
        if b"\x00" in payload or "\ufffd" in text:
            raise UnicodeError
    except (UnicodeError, KeyError):
        raise VcfError("ambiguous-encoding") from None
    return Property(group, name, params, value, text)


def _logical_lines(lines: list[tuple[int, bytes]]):
    number = 0
    logical = bytearray()
    encoding = None
    for line_no, line in lines:
        if encoding is None and logical:
            try:
                params = _header(logical)[2]
                encoding = next((value.strip(b'"').upper() for key, value in params if key == "ENCODING"), b"")
            except VcfError:
                encoding = b""
        if logical and encoding == b"QUOTED-PRINTABLE" and logical.endswith(b"="):
            if not line.startswith((b" ", b"\t")) and _HEADER_START.match(line):
                raise VcfError("invalid-quoted-printable")
            logical[-1:] = line[1:] if line.startswith((b" ", b"\t")) else line
        elif logical and line.startswith((b" ", b"\t")):
            logical.extend(line[1:])
        elif logical and encoding in (b"BASE64", b"B") and _B64.fullmatch(line):
            logical.extend(line)
        else:
            if logical:
                yield number, bytes(logical)
            if line.startswith((b" ", b"\t")):
                raise VcfError("orphan-continuation")
            number = line_no
            logical = bytearray(line)
            encoding = None
        if len(logical) > MAX_LINE_BYTES:
            raise VcfError("logical-line-limit")
    if logical:
        yield number, bytes(logical)


def _read_card(start: int, end: int, lines: list[tuple[int, bytes]]) -> Card:
    fields = list(_logical_lines(lines))
    versions = [field for _, field in fields if field.upper().startswith(b"VERSION:")]
    if not versions:
        raise VcfError("missing-version")
    if len(versions) != 1:
        raise VcfError("duplicate-version")
    version = versions[0].partition(b":")[2].decode("ascii", errors="replace")
    if version not in _VERSIONS:
        raise VcfError("unsupported-version")
    if version == "4.0" and fields[0][1] != versions[0]:
        raise VcfError("misplaced-version")
    properties = tuple(_property(field, version) for _, field in fields)
    names = {prop.name for prop in properties if prop.value and not prop.group}
    required = {"N"} if version == "2.1" else {"N", "FN"} if version == "3.0" else {"FN"}
    if not required <= names:
        raise VcfError("missing-required-property")
    if any(prop.name in {"BEGIN", "END", "PROFILE"} for prop in properties):
        raise VcfError("invalid-component")
    return Card(start, end, version, properties)


def inspect(data: bytes) -> Inspection:
    if len(data) > MAX_FILE_BYTES:
        raise VcfError("file-size-limit")
    start = None
    first_line = 0
    issues = []
    cards = []
    lines = []
    uids = set()
    duplicate_uid_warning = False
    record_count = 0
    for number, offset, end, line in _physical_lines(data):
        if number > MAX_LINES or len(line) > MAX_LINE_BYTES:
            issues.append(Issue("physical-line-limit", number))
            break
        if number == 1:
            line = line.removeprefix(b"\xef\xbb\xbf")
        marker = line.upper()
        if marker == b"BEGIN:VCARD":
            if start is not None:
                issues.append(Issue("nested-or-unclosed-record", number))
            start, first_line, lines = offset, number, []
            record_count += 1
            if record_count > MAX_RECORDS:
                issues.append(Issue("record-count-limit", number))
                break
        elif start is not None and marker == b"END:VCARD":
            try:
                card = _read_card(start, end, lines)
                cards.append(card)
                for prop in card.properties:
                    if prop.name == "UID" and prop.text:
                        if prop.text in uids and not duplicate_uid_warning:
                            issues.append(Issue("duplicate-provider-uid", first_line, blocking=False))
                            duplicate_uid_warning = True
                        uids.add(prop.text)
            except VcfError as error:
                issues.append(Issue(str(error), first_line))
            start, lines = None, []
        elif start is not None:
            lines.append((number, line))
        elif line.strip(b" \t"):
            issues.append(Issue("content-outside-record", number))
        if len(issues) >= MAX_ISSUES:
            issues.append(Issue("issue-count-limit", number))
            break
    if start is not None:
        issues.append(Issue("unclosed-record", first_line))
    if not cards:
        issues.append(Issue("no-exportable-records", 1))
    if len({card.version for card in cards}) > 1:
        issues.append(Issue("mixed-versions", 1, blocking=False))
    return Inspection(tuple(cards), tuple(issues))


def verify_reimport(output: bytes, originals: tuple[bytes, ...], cards: tuple[Card, ...]) -> None:
    """Independently reimport unmodified records and check their original bytes and order."""
    import vobject

    try:
        # Review here stays in the text layer. Binary/legacy values already passed
        # byte-level validation; surrogateescape retains any declared legacy bytes.
        view = output.decode("utf-8-sig", errors="surrogateescape").replace("\r\n", "\n").replace("\r", "\n")
        parsed = vobject.readComponents(view, transform=False, allowQP=True, max_nesting=1)
        for other, card in zip_longest(parsed, cards):
            if other is None or card is None or other.name != "VCARD" or other.version.value != card.version:
                raise VcfError("export-record-mismatch")
            actual = Counter((field.name.upper(), (field.group or "").upper()) for field in other.getChildren())
            expected = Counter((prop.name, prop.group) for prop in card.properties)
            if actual != expected:
                raise VcfError("export-property-mismatch")
    except VcfError:
        raise
    except Exception:
        raise VcfError("independent-reimport-failed") from None
    if output != b"".join(originals):
        raise VcfError("export-byte-mismatch")
