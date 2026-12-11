"""Plan destination export projections without changing encrypted working records."""

import re
from collections import Counter
from dataclasses import dataclass, replace

from . import modified_export, outlook_csv, phone_rules, vcf
from .contact_fields import split_value, unescape
from .migration_model import Findings
from .providers import PROVIDERS
from .storage import Export, Record, StorageError, _digest

# The projection is intentionally more limited than the vCard grammar when
# converting versions. Unknown syntax must not acquire a new meaning on export.
_CORE = frozenset({"VERSION", "FN", "N", "NICKNAME", "PHOTO", "BDAY", "ADR", "TEL", "EMAIL", "TITLE", "ROLE", "ORG",
                   "CATEGORIES", "NOTE", "PRODID", "REV", "UID", "URL"})
_UNCHANGED_ACROSS_VERSIONS = frozenset({"FN", "N", "NICKNAME", "ADR", "TEL", "EMAIL", "TITLE", "ROLE", "ORG", "NOTE",
                                        "CATEGORIES", "PRODID", "UID", "URL", "REV"})
_SINGLE = frozenset({"N", "FN", "BDAY", "UID", "VERSION"})
_REQUIRED = frozenset({"N", "FN", "UID", "VERSION"})
_BARE_TYPES = frozenset({"HOME", "WORK", "VOICE", "CELL", "FAX", "PAGER", "INTERNET", "PREF", "POSTAL", "PARCEL",
                         "DOM", "INTL", "MSG", "CAR", "ISDN", "VIDEO", "MODEM", "BBS"})
_PHOTO_MEDIA = {b"JPEG": b"JPEG", b"JPG": b"JPEG", b"PNG": b"PNG", b"GIF": b"GIF"}
_DATA_PHOTO = re.compile(r"data:image/(jpeg|png|gif);base64,([A-Za-z0-9+/=]+)", re.I)
_URI = re.compile(r"https?://[^\s]+", re.I)
_FULL_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_COMPACT_DATE = re.compile(r"([0-9]{4})([0-9]{2})([0-9]{2})")
_IMPORT_WARNINGS = {
    "mixed-versions": "The verified source contains mixed vCard versions. Review the planned output format.",
    "duplicate-provider-uid": "The original source contains duplicate provider UIDs. Check identity handling before importing.",
}


@dataclass(frozen=True, slots=True)
class Options:
    destination: str
    format: str
    exclude: bool

    @classmethod
    def parse(cls, payload):
        if not isinstance(payload, dict) or set(payload) != {"destination", "format", "exclude"}:
            raise StorageError("Choose a destination, output format and unsupported-field policy.")
        destination, format_, exclude = (payload[key] for key in ("destination", "format", "exclude"))
        if (not isinstance(destination, str) or destination not in PROVIDERS or format_ not in PROVIDERS[destination].formats
                or type(exclude) is not bool or format_ == "vcf-original" and exclude):
            raise StorageError("This destination does not support the selected export format or field policy.")
        return cls(destination, format_, exclude)

    @property
    def extension(self):
        return ".csv" if self.format == "csv-outlook" else ".vcf"


@dataclass(frozen=True, slots=True)
class Plan:
    options: Options
    original: tuple[Record, ...]
    intended: tuple[Record, ...]
    findings: Findings
    csv_rows: tuple[tuple[str, ...], ...] | None = None

    def public(self, full=False):
        return {"rule": "R155", "destination": self.options.destination, "format": self.options.format,
                "count": len(self.original), "sourceVersions": dict(Counter(record.card.version for record in self.original)),
                "counts": self.findings.counts(), "findings": self.findings.public(full),
                "validation": "Local format verification only. Provider interoperability has not been tested."}


def _group_card(card):
    return any(prop.name in {"MEMBER", "X-ADDRESSBOOKSERVER-MEMBER"} or
               prop.name in {"KIND", "X-ADDRESSBOOKSERVER-KIND"} and (prop.text or "").strip().casefold() == "group"
               for prop in card.properties)


def _check_destination_records(records, findings):
    uids = set()
    for record in records:
        if _group_card(record.card):
            findings.add("block", "group-record", "This destination profile cannot safely migrate group records or memberships. Select contact cards or use generic preservation.", record)
        for index, prop in enumerate(record.card.properties):
            if prop.name == "UID" and prop.text:
                if prop.text in uids:
                    findings.add("block", "destination-duplicate-uid", "The export selection repeats a provider UID. Review the records or narrow the selection.", record, index)
                uids.add(prop.text)


def _make(prop, value, parameters):
    name = ".".join(filter(None, (prop.group, prop.name))).encode("ascii")
    head = b"".join(b";" + key.encode("ascii") + b"=" + raw for key, raw in parameters)
    if any(char in head or char in value for char in (b"\r", b"\n", b"\x00")):
        return None
    try:
        return vcf._property(name + head + b":" + value, "3.0")
    except vcf.VcfError:
        return None


def _photo(prop):
    if prop.text is None:
        parameters = dict(prop.parameters)
        if len(parameters) != len(prop.parameters):
            return None
        bare = [key for key, val in prop.parameters if not val]
        if bare:
            if len(bare) != 1 or bare[0].encode("ascii") not in _PHOTO_MEDIA or "TYPE" in parameters:
                return None
            parameters["TYPE"] = bare[0].encode("ascii")
            del parameters[bare[0]]
        label = _PHOTO_MEDIA.get(parameters.get("TYPE", b"").strip(b'"').upper())
        if label and parameters.keys() <= {"ENCODING", "TYPE"}:
            return _make(prop, prop.value, (("ENCODING", b"b"), ("TYPE", label)))
        return None
    if url := _DATA_PHOTO.fullmatch(prop.text):
        if any(key not in {"MEDIATYPE", "VALUE"} or key == "MEDIATYPE" and val.strip(b'"').lower() !=
               b"image/" + url[1].lower().encode("ascii") or key == "VALUE" and val.strip(b'"').upper() != b"URI"
               for key, val in prop.parameters):
            return None
        return _make(prop, url[2].encode("ascii"), (("ENCODING", b"b"), ("TYPE", url[1].upper().encode("ascii"))))
    if _URI.fullmatch(prop.text) and all(key == "VALUE" and val.strip(b'"').upper() == b"URI" for key, val in prop.parameters):
        return _make(prop, prop.value, (("VALUE", b"URI"),))
    return None


def _convert_params(prop, version):
    bare = []
    params = []
    for key, val in prop.parameters:
        if key in {"CHARSET", "ENCODING"}:
            continue
        if not val and version == "2.1" and key in _BARE_TYPES and prop.name in {"TEL", "EMAIL", "ADR"}:
            bare.append(key.encode("ascii"))
        elif key in {"TYPE", "LANGUAGE", "VALUE"} and val.isascii() and val and b"^" not in val:
            params.append((key, val))
        else:
            return None
    if bare:
        if any(key == "TYPE" for key, _ in params):
            return None
        params.append(("TYPE", b",".join(bare)))
    return tuple(params) if len({key for key, _ in params}) == len(params) else None


def _convert(prop, version):
    if prop.name == "VERSION":
        return None if prop.group or prop.parameters else _make(prop, b"3.0", ())
    if prop.name == "PHOTO":
        return _photo(prop)
    if prop.text is None:
        return None
    params = _convert_params(prop, version)
    if params is None:
        return None
    value = prop.text
    kind = next((val.strip(b'"').upper() for key, val in params if key == "VALUE"), None)
    if prop.name == "TEL" and value.lower().startswith("tel:"):
        dial = phone_rules.dial_string(value)
        if not dial or not dial.body.startswith("+") or kind not in {None, b"URI"}:
            return None
        value = dial.body + (f" ext. {dial.extension}" if dial.extension else "")
        params = tuple(item for item in params if item[0] != "VALUE")
    elif prop.name == "BDAY":
        if kind not in {None, b"DATE", b"DATE-AND-OR-TIME"}:
            return None
        if match := _COMPACT_DATE.fullmatch(value):
            value = "-".join(match.groups())
        if not _FULL_DATE.fullmatch(value):
            return None
        params = tuple(item for item in params if item[0] != "VALUE")
    elif prop.name == "UID" and kind == b"URI":
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]*:[^\s\\]+", value):
            return None
        params = tuple(item for item in params if item[0] != "VALUE")
    elif prop.name not in _UNCHANGED_ACROSS_VERSIONS and not (prop.name.startswith("X-") and not params):
        return None
    elif kind is not None and not (kind == b"TEXT" and prop.name not in {"REV", "URL"} or
                                   kind == b"URI" and prop.name == "URL"):
        return None
    if "\n" in value or "\r" in value:
        if prop.name not in {"NOTE", "FN", "TITLE", "ROLE"}:
            return None
        value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")
    return _make(prop, value.encode("utf-8"), params)


def _escaped(text):
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _added_name(record, converted, findings):
    names = {prop.name for prop in converted if not prop.group and prop.value}
    if "N" not in names and "FN" in names:
        converted.append(vcf._property(b"N:;;;;", "3.0"))
        findings.add("transform", "add-empty-structured-name", "Add the vCard 3.0 structured-name field without guessing name parts. The original display name is retained.", record)
    if "FN" not in names and "N" in names:
        structured = next((prop.text for prop in converted if prop.name == "N" and not prop.group), "") or ""
        parts = split_value(structured, ";")
        if len(parts) == 5 and all(len(split_value(part, ",")) == 1 for part in parts):
            family, given, additional, prefix, suffix = (unescape(part).strip() for part in parts)
            display = " ".join(part for part in (prefix, given, additional, family, suffix) if part)
            if display:
                converted.append(vcf._property(b"FN:" + _escaped(display).encode(), "3.0"))
                findings.add("transform", "add-display-name", "Build the required display name from the existing unambiguous name parts. The structured name is retained.", record)
                return
        findings.add("block", "missing-display-name", "Review the missing or ambiguous display name before converting this contact.", record)


def _vcard3(record, options, findings):
    card = record.card
    if any(count > 1 for count in Counter(prop.name for prop in card.properties if prop.name in _SINGLE).values()):
        findings.add("block", "ambiguous-singleton", "Resolve repeated name, date, identifier or version fields before destination export.", record)
    changed = {}
    removed = {}
    apple = options.destination == "icloud"
    for index, prop in enumerate(card.properties):
        preferences = [val for key, val in prop.parameters if key == "PREF"]
        source = prop
        if (card.version == "4.0" and prop.name in {"TEL", "EMAIL", "ADR"} and len(preferences) == 1
                and preferences[0].isdigit() and len(preferences[0]) <= 3 and 1 <= int(preferences[0]) <= 100):
            source = replace(prop, parameters=tuple(item for item in prop.parameters if item[0] != "PREF"))
        if card.version == "3.0":
            if prop.name == "TEL" and (prop.text or "").lower().startswith("tel:") or (
                prop.name == "PHOTO" and (prop.text or "").lower().startswith("data:")
            ):
                converted = _convert(prop, card.version)
            else:
                converted = prop
        else:
            converted = _convert(source, card.version)
        if converted is None:
            removed[index] = ("unmapped-vcard-value", "This value or its metadata cannot be converted safely to the supported vCard 3.0 profile.")
            continue
        if converted != prop:
            changed[index] = converted
        if prop.name in {"N", "ADR"} and len(split_value(converted.text or "", ";")) != (5 if prop.name == "N" else 7):
            removed[index] = ("structured-field-layout", "The structured field has an invalid component count for the destination.")
            continue
        if source is not prop:
            findings.omit("vcard3-ranked-preference", "The value is included. Its numeric preference rank has no equivalent in this vCard 3.0 profile and remains in the vault.", record, index)
        varying = prop.name not in _CORE and not (apple and prop.name in {"X-ABLABEL", "X-ABADR"})
        if varying or prop.group and not apple:
            platform_extension = prop.name.startswith(("X-AB", "X-APPLE-")) and not apple
            if options.exclude and varying and (platform_extension or not prop.name.startswith("X-")):
                removed[index] = ("unmapped-extension", "The destination profile has no verified mapping for this extension field.")
            else:
                findings.add("warning", "destination-may-ignore", "The value is included. The receiving application may ignore extension fields, group links or custom metadata.", record, index)
        if any(key not in {"TYPE", "VALUE", "ENCODING", "CHARSET", "LANGUAGE"} or key == "TYPE" and any(
            tag not in _BARE_TYPES | {"JPEG", "JPG", "PNG", "GIF", "OTHER", "TEXT"}
            for tag in val.decode("ascii", "replace").strip('"').upper().split(",")
        ) for key, val in converted.parameters):
            findings.add("warning", "destination-custom-parameters", "Parameters or custom labels are preserved in the file. The destination may ignore or replace them.", record, index)
        if prop.name == "PHOTO":
            text = converted.text or ""
            if _URI.fullmatch(text):
                findings.add("warning", "external-photo", "The photo reference is included. The app does not fetch it, and the destination may not display it.", record, index)
            elif converted.text is None:
                findings.add("warning", "attachment-retained", "Embedded photo bytes are included. Check whether the receiving application retains the photo.", record, index)
            else:
                removed[index] = ("unmapped-photo", "This photo representation is outside the supported vCard 3.0 profile.")
        if prop.name == "BDAY" and converted.text and not _FULL_DATE.fullmatch(converted.text):
            removed[index] = ("unmapped-date", "This partial or nonstandard date is outside the destination profile.")
    # Linked property groups travel as units or are explicitly excluded as units.
    dropping_groups = {card.properties[i].group for i in removed if card.properties[i].group}
    for index, prop in enumerate(card.properties):
        if prop.group in dropping_groups:
            removed.setdefault(index, ("linked-group-exclusion", "This property is linked to an unsupported field. The entire group must stay together."))
    for index, (code, message) in removed.items():
        if card.properties[index].name in _REQUIRED:
            findings.add("block", code, message, record, index)
        else:
            findings.omit(code, message, record, index)
    for index in sorted(changed.keys() - removed.keys()):
        name = card.properties[index].name
        message = {"VERSION": "Convert this card to vCard 3.0.", "PHOTO": "Use vCard 3.0 photo representation, retaining the same image bytes or URL.",
                   "TEL": "Convert telephone syntax while preserving the dialing digits and extension."}.get(
                   name, "Convert the field encoding, value representation or type parameters for vCard 3.0.")
        findings.add("transform", "vcard3-representation", message, record, index)
    props = [changed.get(i, prop) for i, prop in enumerate(card.properties) if i not in removed]
    _added_name(record, props, findings)
    if not {"N", "FN", "VERSION"} <= {prop.name for prop in props if not prop.group and prop.value}:
        findings.add("block", "vcard3-required-field", "A required vCard 3.0 property cannot be represented safely.", record)
    return Record(record.id, replace(card, version="3.0", properties=tuple(props)))


def plan(original, records, options):
    findings = Findings(allow_exclusions=options.exclude)
    for issue in original.issues:
        if not issue.blocking:
            findings.add("warning", issue.code, _IMPORT_WARNINGS.get(issue.code, "The source has a compatibility warning."))
    if options.format == "vcf-original":
        findings.add("warning", "generic-provider-handling", "Preserves the working vCard format. Check the receiving application's supported versions, labels and fields.")
        return Plan(options, records, records, findings)
    _check_destination_records(records, findings)
    if options.destination == "outlook-classic" and options.format == "vcf3" and len(records) != 1:
        findings.add("block", "outlook-single-card", "Classic Outlook's vCard route handles one contact. Choose one contact or use Outlook CSV for bulk import.")
    if options.format == "csv-outlook":
        findings.add("transform", "outlook-csv-mapping", "Map the selected contact cards to the supported English Outlook CSV columns.")
        findings.add("warning", "outlook-csv-import-direct", "Import the CSV directly through Outlook. Opening and saving it in a spreadsheet can alter phone numbers, leading zeros and dates.")
        return Plan(options, records, (), findings, outlook_csv.rows(records, findings))
    findings.add("warning", "provider-file-test", "Check the import with a small synthetic sample. Local validation cannot confirm how the receiving provider displays or stores fields.")
    intended = tuple(_vcard3(record, options, findings) for record in records)
    return Plan(options, records, intended, findings)


def finish(plan_, original, data):
    if plan_.findings.counts().get("block"):
        raise StorageError("Unresolved destination compatibility issues block download. Review the export report.")
    if plan_.csv_rows is not None:
        payload = outlook_csv.render(plan_.csv_rows)
        outlook_csv.verify(payload, plan_.csv_rows)
    else:
        payload = modified_export.render(data, original.records, plan_.intended)
        inspection = vcf.inspect(payload)
        if not inspection.exportable or plan_.options.format == "vcf3" and any(
            issue.code in {"duplicate-provider-uid", "mixed-versions"} for issue in inspection.issues
        ):
            raise vcf.VcfError("destination-integrity-check-failed")
        modified_export.verify(payload, data, original.records, plan_.intended)
    return Export(payload, tuple(record.id for record in plan_.original), _digest(payload), original.issues)
