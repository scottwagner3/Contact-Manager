"""Conservative mapping to the English Outlook contacts CSV import columns."""

import csv
import re
import unicodedata
from io import StringIO

from . import phone_rules, vcf
from .contact_fields import split_value, unescape
from .storage import StorageError

_NAMES = ("Last Name", "First Name", "Middle Name", "Title", "Suffix")
_ADDRESS = ("Street", "City", "State", "Postal Code", "Country/Region")
_EMAIL = ("E-mail Address", "E-mail 2 Address", "E-mail 3 Address")
_PHONE = ("Mobile Phone", "Home Phone", "Home Phone 2", "Business Phone", "Business Phone 2", "Other Phone", "Home Fax", "Business Fax")
HEADERS = (*_NAMES, "Company", "Department", "Job Title", *_EMAIL, *_PHONE,
           *(f"{site} {part}" for site in ("Business", "Home", "Other") for part in _ADDRESS), "Web Page", "Notes")
_TEXT = {"TITLE": "Job Title", "NOTE": "Notes", "URL": "Web Page"}
_SAFE_TEXT_PARAMS = {"CHARSET", "ENCODING"}


def _parts(prop, count=None):
    if prop.text is None:
        return None
    parts = split_value(prop.text, ";")
    if (count is not None and len(parts) != count) or any(len(split_value(part, ",")) != 1 for part in parts):
        return None
    return tuple(unescape(part) for part in parts)


def _types(prop):
    return set(item for key, value in prop.parameters for item in (
        value.decode("ascii", "replace").strip('"').upper().split(",") if key == "TYPE" else [key] if not value else []))


def _locations(types):
    return types & {"HOME", "WORK"}


def _phone_slots(types):
    locations = _locations(types)
    if len(locations) > 1 or len(types & {"CELL", "MOBILE", "FAX"}) > 1:
        return ()
    if "FAX" in types:
        return ("Home Fax",) if locations == {"HOME"} else ("Business Fax",) if locations == {"WORK"} else ()
    if types & {"CELL", "MOBILE"}:
        return ("Mobile Phone",)
    if locations == {"HOME"}:
        return "Home Phone", "Home Phone 2"
    if locations == {"WORK"}:
        return "Business Phone", "Business Phone 2"
    return ("Other Phone",)


def _dangerous(text, phone=False):
    if any((ord(char) < 32 and char not in "\n\r\t") or 127 <= ord(char) <= 159 for char in text):
        return True
    # Spreadsheet import can ignore leading space and compatibility characters.
    first = next((char for char in unicodedata.normalize("NFKC", text)
                  if not char.isspace() and unicodedata.category(char) != "Cf"), "")
    if text.startswith(("\t", "\r", "\n")) or first in {"=", "@", "-", "+"}:
        # A strictly parsed international dial string contains no spreadsheet commands.
        # It still needs direct Outlook import to retain the leading plus.
        dial = phone_rules.dial_string(text) if phone else None
        return not (dial and not dial.uri and text.startswith("+"))
    return False


def _phone(prop):
    text = prop.text
    if text is None:
        return None
    if text.lower().startswith("tel:"):
        dial = phone_rules.dial_string(text)
        if not dial or not dial.body.startswith("+"):
            return None
        return dial.body + (f" ext. {dial.extension}" if dial.extension else "")
    return text if phone_rules.dial_string(text) else None


def _metadata_loss(prop, allowed, allowed_types):
    return bool(prop.group or _types(prop) - allowed_types or any(
        key not in _SAFE_TEXT_PARAMS | allowed and (value or key not in allowed_types)
        for key, value in prop.parameters))


def _field_mapping(prop, occupied):
    if prop.text is None:
        return None
    name = prop.name
    types = _types(prop)
    location = _locations(types)
    values = None
    allowed = set()
    labels = set()
    if name == "N" and (parts := _parts(prop, 5)):
        values = dict(zip(_NAMES, parts, strict=True))
    elif name == "ORG" and (parts := _parts(prop)) and len(parts) <= 2:
        values = dict(zip(("Company", "Department"), parts))
    elif name == "EMAIL":
        slot = next((item for item in _EMAIL if item not in occupied), None)
        if slot and prop.text and re.fullmatch(r"[^\s,;\\]+@[^\s,;\\]+", prop.text):
            values = {slot: prop.text}
            allowed, labels = {"TYPE"}, {"INTERNET"}
    elif name == "TEL":
        slot = next((item for item in _phone_slots(types) if item not in occupied), None)
        if slot and (number := _phone(prop)):
            values = {slot: number}
            allowed = {"TYPE", "VALUE"} if prop.parameters and any(
                key == "VALUE" and val.strip(b'"').upper() == b"URI" and prop.text.lower().startswith("tel:")
                for key, val in prop.parameters) else {"TYPE"}
            labels = {"VOICE"}
            labels.update({"WORK"} if slot.startswith("Business") else {"HOME"} if slot.startswith("Home") else set())
            labels.update({"CELL", "MOBILE"} if slot == "Mobile Phone" else {"FAX"} if slot.endswith("Fax") else set())
    elif name == "ADR" and len(location) <= 1 and (parts := _parts(prop, 7)) and not any(parts[:2]):
        site = "Business" if location == {"WORK"} else "Home" if location == {"HOME"} else "Other"
        values = {f"{site} {key}": value for key, value in zip(_ADDRESS, parts[2:], strict=True)}
        allowed, labels = {"TYPE"}, location
    elif name in _TEXT:
        if name != "URL" or re.match(r"^https?://[^\s]+$", prop.text, re.I):
            values = {_TEXT[name]: prop.text if name == "URL" else unescape(prop.text)}
            allowed = {"VALUE"} if name == "URL" and all(
                key != "VALUE" or val.strip(b'"').upper() == b"URI" for key, val in prop.parameters) else set()
    if not values or not occupied.isdisjoint(values):
        return None
    # Repeated names, addresses etc. cannot overwrite earlier CSV slots.
    return values, _metadata_loss(prop, allowed, labels)


def rows(records, findings):
    intended = []
    for record in records:
        values = {}
        display = []
        for index, prop in enumerate(record.card.properties):
            if prop.name == "VERSION":
                if prop.group or prop.parameters:
                    findings.add("block", "version-metadata", "Review unexpected version metadata before exporting.", record, index)
                continue
            if prop.name == "FN":
                display.append((index, prop))
                continue
            mapped = _field_mapping(prop, values.keys())
            if mapped is None:
                findings.omit("outlook-no-column", "The Outlook CSV mapping cannot represent this value or has no remaining slot.", record, index)
                continue
            fields, loses_metadata = mapped
            if any(_dangerous(value, prop.name == "TEL") for value in fields.values()):
                findings.omit("outlook-unsafe-cell", "This value could be interpreted as executable spreadsheet content. It cannot be written to Outlook CSV.", record, index)
                continue
            if loses_metadata:
                findings.omit("outlook-field-metadata", "The main value maps to CSV. Its label, grouping or other metadata stays only in the vault.", record, index)
            values.update(fields)
            if prop.name == "TEL" and prop.text.lower().startswith("tel:"):
                findings.add("transform", "outlook-phone-uri", "Map the global telephone URI to a number and retain the extension digits.", record, index)
        names = " ".join(values.get(key, "") for key in ("Title", "First Name", "Middle Name", "Last Name", "Suffix")).strip()
        for index, prop in display:
            text = unescape(prop.text) if prop.text is not None else ""
            if not names and text and not _dangerous(text) and not values.get("First Name"):
                values["First Name"] = text
                names = text
                findings.add("transform", "outlook-display-as-name", "Use the full display name in one name field without guessing its parts.", record, index)
                if _metadata_loss(prop, set(), set()):
                    findings.omit("outlook-field-metadata", "Display name parameters and grouping stay only in the vault.", record, index)
            elif text != " ".join(names.split()) or _metadata_loss(prop, set(), set()):
                findings.omit("outlook-display-name", "Outlook CSV has no separate field for this display name or its metadata.", record, index)
        if not (names or values.get("Company")):
            findings.add("block", "outlook-missing-name", "No contact name or company can be represented safely in the Outlook CSV.", record)
        intended.append(tuple(values.get(header, "") for header in HEADERS))
    return tuple(intended)


def render(intended):
    output = StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(HEADERS)
    for row in intended:
        writer.writerow(row)
        if output.tell() > vcf.MAX_FILE_BYTES:
            raise StorageError("The destination export exceeds the size limit. Choose a smaller selection.")
    payload = output.getvalue().encode("utf-8-sig")
    if len(payload) > vcf.MAX_FILE_BYTES:
        raise StorageError("The destination export exceeds the size limit. Choose a smaller selection.")
    return payload


def verify(payload, intended):
    """Parse the finished UTF-8 file and compare headers, row count and every field."""
    from itertools import zip_longest

    try:
        if not payload.startswith(b"\xef\xbb\xbf"):
            raise ValueError
        reader = csv.reader(StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(next(reader)) != HEADERS:
            raise ValueError
        for actual, expected in zip_longest(reader, intended):
            if actual is None or tuple(actual) != expected:
                raise ValueError
    except (csv.Error, UnicodeError, StopIteration, ValueError):
        raise vcf.VcfError("outlook-independent-reimport-mismatch") from None
