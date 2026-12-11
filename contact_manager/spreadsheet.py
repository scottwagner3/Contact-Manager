"""Project verified contacts to XLSX and reconcile explicit spreadsheet changes."""

import base64
import csv
import hmac
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO, StringIO
from uuid import uuid4

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

from . import merge_planning, modified_export, review, spreadsheet_io as excel, vcf, working
from .contact_fields import split_value, unescape
from .storage import Record, StorageError

_ID = "Contact ID"
_PROOF = "Row proof"
_ACTION = "Row action"
_VERSION = "vCard version"
_METADATA = "Protected properties"
_FIXED = (_ID, _PROOF, _ACTION, _VERSION, _METADATA)
_SCHEMA = "contact-manager-xlsx-v1"
_KEY = b"Contact Manager workbook snapshot v1"
_MAX_FIELDS = 200
_MAX_OCCURRENCES = 30
_MAX_PREVIEW_BYTES = 2 * 1024 * 1024

# Property order in each slot comes from the saved card. Headers name slots,
# so rearranging rows or columns does not affect the reconciliation target.
_FIELDS = (
    ("FN", "Display Name", ("",)),
    ("N", "", ("Last Name", "First Name", "Middle Name", "Name Prefix", "Name Suffix")),
    ("NICKNAME", "Nicknames", ("",)),
    ("ORG", "Organization", ("", "Department")),
    ("TITLE", "Job Title", ("",)), ("ROLE", "Role", ("",)),
    ("TEL", "Phone", ("", "Label")), ("EMAIL", "Email", ("", "Label")),
    ("ADR", "Address", ("PO Box", "Unit", "Street", "City", "Region", "Postal Code", "Country", "Label")),
    ("URL", "Website", ("",)), ("BDAY", "Birthday", ("",)), ("ANNIVERSARY", "Anniversary", ("",)),
    ("IMPP", "Messaging Address", ("",)), ("NOTE", "Notes", ("",)), ("CATEGORIES", "Categories", ("",)),
)


def _columns(name, title, parts, occurrence, width):
    number = f" {occurrence + 1}" if occurrence else ""
    for index in range(width):
        part = parts[index] if index < len(parts) else f"Unit {index}"
        # Name components retain familiar provider headers.
        header = part + number if name == "N" else " ".join(filter(None, (title + number, part)))
        yield header, None if part == "Label" else index


def _registry():
    return {header: (name, number, part) for name, title, parts in _FIELDS
            for number in range(_MAX_OCCURRENCES)
            for header, part in _columns(name, title, parts, number, 20 if name == "ORG" else len(parts))}


_COLUMNS = _registry()


def _schema(records):
    sizes = defaultdict(lambda: 1)
    widths = defaultdict(lambda: 2)
    for record in records:
        if len(record.card.properties) > _MAX_FIELDS:
            raise StorageError("A contact exceeds the workbook property limit. Its original backup remains available.")
        positions = defaultdict(int)
        for prop in record.card.properties:
            if prop.name in working.EDITABLE:
                ordinal = positions[prop.name]
                positions[prop.name] += 1
                if prop.name == "ORG" and prop.text is not None:
                    widths[ordinal] = max(widths[ordinal], min(20, len(split_value(prop.text, ";"))))
        for name, count in positions.items():
            sizes[name] = max(sizes[name], count)
    if max(sizes.values(), default=1) > _MAX_OCCURRENCES:
        raise StorageError("A contact exceeds the workbook limit for repeated fields. Export a smaller selection.")
    headers = [*_FIXED]
    for name, title, parts in _FIELDS:
        for occurrence in range(sizes[name]):
            width = widths[occurrence] if name == "ORG" else len(parts)
            headers.extend(header for header, _ in _columns(name, title, parts, occurrence, width))
    if len(headers) > excel.MAX_COLUMNS or len(records) > excel.MAX_ROWS or (len(records) + 1) * len(headers) > excel.MAX_CELLS:
        raise StorageError("This workbook exceeds the row or column limits. Export a smaller selection.")
    return headers


def _signed(key, label, payload):
    return hmac.digest(key, label + b"\0" + payload.encode(), "sha256").hex()


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def _proof(key, signature, contact):
    return _signed(key, b"row", signature + contact)


def _sheet_text(cell, value):
    # Force literal strings, even for =, +, -, @ prefixes and Excel error literals.
    cell.value = excel.escape_text(value)
    cell.data_type = "s"
    cell.number_format = "@"


def _safe_display(value):
    if (ILLEGAL_CHARACTERS_RE.search(value) or "\ufffe" in value or "\uffff" in value
            or len(excel.escape_text(value).encode("utf-16-le")) > 2 * excel.MAX_TEXT):
        return "[Protected text retained in the vault]"
    return value


def _field_parts(prop):
    from .workspace import _parts

    values = _parts(prop)
    if values is not None and prop.name in {"NICKNAME", "CATEGORIES"}:
        # Use the existing vCard list escaping in one text cell.
        values = [prop.text]
    return values if values is None or all(_safe_display(value) == value for value in values) else None


def _label(prop, linked):
    return ",".join([raw.decode("utf-8", "replace").strip('"') if raw else name
                     for name, raw in prop.parameters if name == "TYPE" or not raw]
                    + linked.get(prop.group, []))


def _editable_label(prop):
    return not any(not value or key == "TYPE" and not re.fullmatch(rb"[A-Za-z0-9,-]+", value)
                   for key, value in prop.parameters)


@dataclass(frozen=True, slots=True)
class Slot:
    index: int
    property: vcf.Property
    parts: list[str] | None
    label: str


def _slots(card):
    from .workspace import _linked_labels

    linked = _linked_labels(card)
    fields = defaultdict(list)
    for index, prop in enumerate(card.properties):
        if prop.name in working.EDITABLE:
            fields[prop.name].append(Slot(index, prop, _field_parts(prop), _label(prop, linked)))
    return {(name, i): slot for name, slots in fields.items() for i, slot in enumerate(slots)}


def _value(slot, part):
    if not slot:
        return ""
    if part is None:
        return _safe_display(slot.label)
    if slot.parts is None:
        value = slot.property.text
        return (_safe_display(value) if value is not None else "[Protected property retained in the vault]") if part == 0 else ""
    return slot.parts[part] if part < len(slot.parts) else ""


def _row(record, key, signature, headers):
    slots = _slots(record.card)
    protected = sorted({prop.name for prop in record.card.properties if working._protected(prop)} - {"VERSION"})
    fixed = {_ID: record.id, _PROOF: _proof(key, signature, record.id), _ACTION: "", _VERSION: record.card.version,
             _METADATA: ", ".join(protected)}
    values = dict(fixed)
    locked = {_ID, _PROOF, _VERSION, _METADATA}
    indexes = defaultdict(list)
    for header in headers[len(_FIXED):]:
        name, number, part = _COLUMNS[header]
        slot = slots.get((name, number))
        values[header] = _value(slot, part)
        if slot:
            indexes[slot.index].append(header)
            if slot.parts is None or part is None and not _editable_label(slot.property):
                locked.add(header)
    return values, locked, indexes


def _issues(state, selected):
    if state.migration_only:
        return {}
    messages = defaultdict(lambda: defaultdict(set))
    for candidate in review.candidates(state).values():
        item = candidate.row
        if item["contact"] in selected:
            for affected in item["fields"]:
                messages[item["contact"]][affected["index"]].add(f'{item["rule"]} · {item["reason"]}')
    profile = state.configuration.effective()
    duplicates = merge_planning.evidence({record.id: record.card for record in state.snapshot.records},
                                         overrides=profile.pair_modes(), phone_region=profile.phone_region)
    for match in duplicates.matches:
        for contact in match.contacts:
            if contact in selected:
                messages[contact][-1].add(f'{", ".join(match.rules)} · {match.reason}')
    for contact in selected.intersection(duplicates.crowded):
        messages[contact][-1].add("R103 · Too many contacts share matching evidence. Review in Contact Manager.")
    return messages


_INSTRUCTIONS = (
    "Contacts is a text table. Keep the header names, Contact ID and hidden Row proof column.",
    "Reorder rows and recognized columns freely. Deleting an editable column keeps that information.",
    "Excel may require Review > Unprotect Sheet before sorting or restructuring the table. The app still verifies row identities.",
    "Use text cells for names, numbers, postal codes and dates. Paste formula results as text.",
    "Keep protected cells unchanged. Photos, linked labels, identifiers and unsupported properties stay in the encrypted vault.",
    "To add to an existing session, enter Add under Row action and leave both identity cells blank. New template rows need a name or organization.",
    "For additional repeated fields use numbered headers such as Phone 2, Phone 2 Label, Email 2 or Address 2 Street.",
    "Clearing an editable cell or deleting an exported row requires consolidated approval in Contact Manager.",
    "Yellow cells describe detected issues. Corrections are reviewed in the app.",
    "Import the edited workbook into the matching unchanged session. Keep the edited file if a fresh export is required.",
    "Workbooks are plaintext. Save them in a private location. The blank template contains no original vCard data.",
)


def workbook(key, state=None, selected=None):
    if state is None:
        records = ()
        metadata = {"format": _SCHEMA, "kind": "template"}
    else:
        _require_integrity(state)
        if selected is not None and (not selected or len(selected) != len(set(selected))):
            raise StorageError("Choose a nonempty, unique contact selection.")
        wanted = set(selected) if selected is not None else None
        records = tuple(record for record in state.snapshot.records if wanted is None or record.id in wanted)
        if wanted is not None and len(records) != len(wanted):
            raise StorageError("The workbook selection contains inactive or unknown contact IDs.")
        metadata = {"format": _SCHEMA, "kind": "working", "session": state.snapshot.id,
                    "basis": state.original.sha256, "epoch": state.epoch, "scope": selected}
    headers = _schema(records)
    metadata["columns"] = headers
    content = _canonical(metadata)
    signature = _signed(key, _KEY, content) if state is not None else ""
    book = Workbook()
    sheet = book.active
    sheet.title = "Contacts"
    instructions = book.create_sheet("Instructions")
    manifest = book.create_sheet("_ContactManager")
    manifest.sheet_state = "veryHidden"
    for row, value in enumerate((signature, *(content[i:i + 16000] for i in range(0, len(content), 16000))), 1):
        _sheet_text(manifest.cell(row, 1), value)
    for index, value in enumerate(("Editing contacts in Excel", *_INSTRUCTIONS), 1):
        _sheet_text(instructions.cell(index, 1), value)
    instructions["A1"].font = Font(size=16, bold=True)
    instructions.column_dimensions["A"].width = 130
    sheet.freeze_panes = "A2"
    sheet.protection.sheet = True
    sheet.protection.autoFilter = False
    sheet.protection.sort = False
    sheet.protection.formatColumns = False
    sheet.protection.insertRows = False
    sheet.protection.deleteRows = False
    sheet.protection.deleteColumns = False
    sheet.protection.selectLockedCells = False
    labels = DataValidation(type="list", formula1='"HOME,WORK,CELL,VOICE,FAX,OTHER"', allow_blank=True,
                            showErrorMessage=False)
    sheet.add_data_validation(labels)
    for index, header in enumerate(headers, 1):
        _sheet_text(sheet.cell(1, index), header)
        col = sheet.column_dimensions[get_column_letter(index)]
        col.width = min(42, max(17, len(header) + 3))
        col.number_format = "@"
        if header == _PROOF:
            col.hidden = True
        if header in _COLUMNS and _COLUMNS[header][2] is None:
            labels.add(f"{col.index}2:{col.index}{max(2, len(records) + 1)}")
    issue_map = _issues(state, {r.id for r in records}) if state is not None else {}
    color = PatternFill("solid", fgColor="FFF2B3")
    expected = []
    for index, record in enumerate(records, 2):
        values, locked, indexes = _row(record, key, signature, headers)
        comments = defaultdict(set)
        for field_index, messages in issue_map.get(record.id, {}).items():
            for header in indexes.get(field_index, (_ID,) if field_index == -1 else (_METADATA,)):
                comments[header].update(messages)
        expected.append(values)
        for col, header in enumerate(headers, 1):
            cell = sheet.cell(index, col)
            _sheet_text(cell, values[header])
            cell.protection = Protection(locked=header in locked)
            if header in comments:
                cell.fill = color
                cell.comment = Comment("\n".join(sorted(comments[header]))[:4000], "Contact Manager")
    if not records:
        for col, header in enumerate(headers, 1):
            cell = sheet.cell(2, col)
            _sheet_text(cell, "")
            cell.protection = Protection(locked=header in {_ID, _PROOF, _VERSION, _METADATA})
    table = Table(displayName="ContactTable", ref=f"A1:{get_column_letter(len(headers))}{max(2, len(records) + 1)}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    sheet.add_table(table)
    output = BytesIO()
    book.save(output)
    payload = output.getvalue()
    # Verify the delivered OOXML through the bounded reader, independently of the writer.
    persisted = excel.read(payload)
    rows = persisted["Contacts"]
    if (_manifest(persisted, key)[:2] != (metadata, signature)
            or tuple(cell.text for cell in rows[1].values()) != tuple(headers)
            or len(rows) != max(2, len(records) + 1)
            or any(_text(rows[row], col) != values[header] for row, values in enumerate(expected, 2)
                   for col, header in enumerate(headers, 1))):
        raise StorageError("Workbook export verification failed. No workbook was downloaded.")
    return payload


def _text(row, column):
    return row[column].text if column in row else ""


def _manifest(sheets, key):
    rows = sheets["_ContactManager"]
    signature = _text(rows.get(1, {}), 1)
    content = "".join(_text(row, 1) for index, row in sorted(rows.items()) if index > 1)
    try:
        metadata = json.loads(content)
    except (ValueError, RecursionError):
        raise StorageError("The workbook snapshot is invalid. Download a fresh copy.") from None
    if not isinstance(metadata, dict) or metadata.get("format") != _SCHEMA:
        raise StorageError("Use a Contact Manager workbook or its blank template.")
    kind = metadata.get("kind")
    if kind == "working":
        if not hmac.compare_digest(signature.encode(), _signed(key, _KEY, content).encode()):
            raise StorageError("The workbook snapshot belongs to a different vault or was changed.")
    elif kind != "template" or signature or set(metadata) != {"kind", "format", "columns"}:
        raise StorageError("The workbook template is invalid. Download a fresh copy.")
    return metadata, signature, sheets["Contacts"]


def parse(payload, key):
    return _manifest(excel.read(payload), key)


def _require_integrity(state):
    if any(issue.blocking for issue in state.original.issues):
        raise StorageError("Unresolved vCard integrity issues block this workbook. The original backup is still available.")


def raw_csv(snapshot):
    """Report original raw logical values and byte encodings, one property per row."""
    if any(issue.blocking for issue in snapshot.issues):
        raise StorageError("Unresolved input cannot be represented as complete CSV. Download the exact original vCard.")
    output = StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(("Contact ID", "Property number", "Group", "Property", "Parameters", "Original value", "Raw value base64"))
    for record in snapshot.records:
        for index, prop in enumerate(record.card.properties, 1):
            parameters = json.dumps([(key, value.decode("utf-8", "backslashreplace")) for key, value in prop.parameters],
                                    ensure_ascii=False)
            try:
                value = prop.value.decode("utf-8")
            except UnicodeDecodeError:
                value = prop.text or ""
            encoded = base64.b64encode(prop.value).decode("ascii") if value.encode("utf-8") != prop.value else ""
            writer.writerow((record.id, index, prop.group, prop.name, parameters, value, encoded))
            if output.tell() > 128 * 1024 * 1024:
                raise StorageError("The original CSV exceeds its size limit. Download the exact original vCard instead.")
    return output.getvalue().encode("utf-8-sig")


@dataclass(slots=True)
class Plan:
    cards: dict[str, vcf.Card] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)
    added: list[bytes] = field(default_factory=list)
    detail: list[dict] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    recovered: int = 0
    cached: int = 0

    def summary(self):
        return {"edited": len(self.cards), "deleted": len(self.removed), "added": len(self.added),
                "cleared": sum(change["after"] == "" for row in self.detail for change in row["cells"]),
                "missing": self.missing, "recovered": self.recovered, "cached": self.cached,
                "rows": self.detail}

    def update(self, state):
        if len(state.snapshot.records) - len(self.removed) + len(self.added) > vcf.MAX_RECORDS:
            raise StorageError("The workbook would exceed the contact limit for this session.")
        additions = {str(uuid4()): data for data in self.added}
        membership = {**dict.fromkeys(self.removed, False), **dict.fromkeys(additions, True)}
        revisions = {key: state.revisions.get(key, 0) for key in self.cards.keys() | membership.keys()}
        return working.Update(self.cards, {}, revisions,
                              detail={"edited": len(self.cards), "deleted": len(self.removed), "added": len(additions)},
                              presence=membership, additions=additions)


def _headers(rows, metadata):
    headers = {}
    for column, cell in rows.get(1, {}).items():
        header = cell.text
        if not header:
            continue
        if header in headers or header not in _FIXED and header not in _COLUMNS:
            raise StorageError(f"Column {get_column_letter(column)} has a duplicate or unrecognized header. Restore the template header.")
        headers[header] = column
    if not any(header in _COLUMNS for header in headers):
        raise StorageError("Keep at least one recognized contact field in the Contacts worksheet.")
    if metadata["kind"] == "working" and not {_ID, _PROOF} <= headers.keys():
        raise StorageError("The Contact ID and hidden Row proof columns are required. Restore them and try again.")
    return headers


def _name(card):
    return next((unescape(prop.text) for name in ("FN", "ORG") for prop in card.properties
                 if prop.name == name and prop.text), "Unnamed contact")[:200]


def _read_parts(name, values):
    if name in {"CATEGORIES", "NICKNAME"}:
        return [unescape(value) for value in split_value(values[0], ",")]
    return values


def _edit_row(card, seen, number):
    from .workspace import WorkspaceError, _validated_preview

    slots = _slots(card)
    fields = defaultdict(dict)
    cells = []
    for header, text in seen.items():
        if header not in _COLUMNS:
            continue
        name, slot, part = _COLUMNS[header]
        original = slots.get((name, slot))
        before = _value(original, part)
        if before == text:
            continue
        if text and not text.strip():
            raise StorageError(f"Row {number} contains whitespace only in {header}. Clear the cell explicitly or enter a value.")
        if original and (original.parts is None or part is None and not _editable_label(original.property)):
            raise StorageError(f"Row {number} changes a protected cell in {header}. Restore its original value.")
        fields[(name, slot)][part] = text
        cells.append({"column": header, "before": before, "after": text})
    edits = []
    for (name, occurrence), changes in fields.items():
        slot = slots.get((name, occurrence))
        label = changes.get(None)
        values = list(slot.parts) if slot else []
        size = max((part + 1 for part in changes if part is not None), default=0)
        if name in {"N", "ADR"}:
            size = 5 if name == "N" else 7
        values += [""] * (size - len(values))
        for part, text in changes.items():
            if part is not None:
                values[part] = text
        if any(value.strip() for value in values):
            values = _read_parts(name, values)
        elif slot:
            label_header = next((header for header in seen if _COLUMNS.get(header) == (name, occurrence, None)), None)
            if (label or slot.label and (label_header is None or not _editable_label(slot.property))
                    or any(key != "TYPE" or not val for key, val in slot.property.parameters)):
                raise StorageError(f"Row {number} would discard protected or omitted label metadata. Review the field in Contact Manager.")
            if slot.label and label is None:
                cells.append({"column": label_header, "before": slot.label, "after": ""})
            values, label = None, None
        elif label:
            raise StorageError(f"Row {number} contains a label without its contact value.")
        else:
            raise StorageError(f"Row {number} contains an empty or whitespace-only field. Clear the cell or enter a value.")
        edits.append({"index": slot.index if slot else None, "name": name, "parts": values, "label": label})
    try:
        updated, _ = _validated_preview(card, edits, spreadsheet_labels=True)
    except WorkspaceError as error:
        raise StorageError(f"Row {number}. {error}") from None
    return updated, cells


def _new_card(seen, number, version):
    for header in (_VERSION, _METADATA, _ID, _PROOF):
        if seen.get(header):
            raise StorageError(f"Row {number} assigns protected metadata to a new contact.")
    values = dict(seen)
    display = values.get("Display Name") or " ".join(values.get(column, "").strip() for column in
                ("First Name", "Last Name")).strip() or values.get("Organization", "").strip()
    if not display.strip():
        raise StorageError(f"Row {number} needs a display name, a first or last name, or an organization.")
    values["Display Name"] = display
    version_prop = vcf._property(b"VERSION:" + version.encode("ascii"), version)
    if version == "3.0" and not any(values.get(header) for header in
                                             ("Last Name", "First Name", "Middle Name", "Name Prefix", "Name Suffix")):
        # vCard 3.0 requires a structured name. Preserve the chosen display name as one component.
        values["Last Name"] = display
    card, cells = _edit_row(vcf.Card(0, 0, version, (version_prop,)), values, number)
    return card, cells


def _source_scope(state, metadata):
    if state is None or (metadata.get("session"), metadata.get("basis"), metadata.get("epoch")) != (
            state.snapshot.id, state.original.sha256, state.epoch):
        raise StorageError("This workbook is stale or belongs to another session. Keep your edited file and export a fresh workbook.")
    selected = metadata["scope"]
    cards = {record.id: record.card for record in state.snapshot.records}
    if selected is not None:
        if set(selected) - cards.keys():
            raise StorageError("The workbook selection no longer matches the current contacts. Export a fresh copy.")
        cards = {contact: cards[contact] for contact in selected}
    return cards


def plan(parsed, key, state=None):
    metadata, signature, rows = parsed
    template = metadata["kind"] == "template"
    if state is not None:
        _require_integrity(state)
        if state.migration_only:
            raise StorageError("Migration-only sessions keep their original contacts unchanged.")
    originals = {} if template else _source_scope(state, metadata)
    headers = _headers(rows, metadata)
    missing = [] if template else [header for header in metadata["columns"] if header in _COLUMNS and header not in headers]
    result = Plan(missing=missing)
    proofs = {_proof(key, signature, contact): contact for contact in originals}
    present = set()
    recognized_columns = set(headers.values())
    version = "4.0" if state and state.snapshot.records and all(
        record.card.version == "4.0" for record in state.snapshot.records) else "3.0"
    for number, row in sorted(rows.items()):
        if number == 1 or not any(cell.text for cell in row.values()):
            continue
        if any(cell.text and column not in recognized_columns for column, cell in row.items()):
            raise StorageError(f"Row {number} has data under a blank header. Restore a recognized header.")
        seen = {header: _text(row, column) for header, column in headers.items()}
        for header, column in headers.items():
            if column in row and row[column].kind == "cached":
                if header not in _COLUMNS:
                    raise StorageError(f"Row {number} has a formula in a protected column.")
                result.cached += 1
        identifier, proof, action = (seen.get(header, "") for header in (_ID, _PROOF, _ACTION))
        if identifier or proof:
            if action or proof not in proofs or identifier and proofs[proof] != identifier:
                raise StorageError(f"Row {number} has a changed or invalid contact identity. Restore its Contact ID and row proof.")
            if not identifier:
                result.recovered += 1
                identifier = proofs[proof]
            if identifier in present:
                raise StorageError(f"Row {number} duplicates a contact identity. Keep one row for that ID, or clear both identity values and mark an intentional new row Add.")
            present.add(identifier)
            card = originals[identifier]
            metadata_text = ", ".join(sorted({prop.name for prop in card.properties if working._protected(prop)} - {"VERSION"}))
            if any(header in seen and seen[header] != value for header, value in
                   ((_VERSION, card.version), (_METADATA, metadata_text))):
                raise StorageError(f"Row {number} changes protected version or metadata cells. Restore the original values.")
            updated, cells = _edit_row(card, seen, number)
            if updated != card:
                result.cards[identifier] = updated
                result.detail.append({"row": number, "contact": _name(card), "id": identifier, "action": "edit", "cells": cells})
        else:
            if action not in ({"", "Add"} if template else {"Add"}):
                raise StorageError(f"Row {number} has no contact ID. Recover its original identity or enter Add to create a new contact.")
            card, cells = _new_card(seen, number, version)
            record = Record("new", card)
            data = modified_export.render(b"", (), (record,))
            try:
                modified_export.verify(data, b"", (), (record,))
            except vcf.VcfError:
                raise StorageError(f"Row {number} did not pass independent contact validation. Review its values.") from None
            result.added.append(data)
            result.detail.append({"row": number, "contact": _name(card), "id": None, "action": "add", "cells": cells})
    for contact, card in originals.items():
        if contact not in present:
            if contact in state.merged.values():
                raise StorageError("An exported row belongs to a surviving merge. Restore that row or undo the merge first.")
            result.removed.append(contact)
            result.detail.append({"row": None, "contact": _name(card), "id": contact, "action": "delete", "cells": []})
    if len(_canonical(result.summary())) > _MAX_PREVIEW_BYTES:
        raise StorageError("This workbook has too many changes to review together. Work with smaller contact selections.")
    return result
