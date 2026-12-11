"""Render edited cards while preserving immutable fields and checking independent reimport."""

import base64
from collections import Counter
from itertools import zip_longest

from . import vcf
from .storage import Record


def _raw_properties(data: bytes, originals: tuple[Record, ...], needed: set[int]) -> dict:
    """Recover the exact physical lines for wanted original property objects."""
    raw = {}
    payload = memoryview(data)
    for record in originals:
        card = record.card
        wanted = needed & {id(prop) for prop in card.properties}
        if not wanted:
            continue
        physical = list(vcf._physical_lines(data[card.start:card.end]))
        offsets = {number: offset for number, offset, _, _ in physical}
        logical = list(vcf._logical_lines([(number, line) for number, _, _, line in physical[1:-1]]))
        if len(logical) != len(card.properties):
            raise vcf.VcfError("export-original-property-boundary")
        starts = [offsets[number] + card.start for number, _ in logical]
        ends = [*starts[1:], card.start + physical[-1][1]]
        for prop, start, end in zip(card.properties, starts, ends, strict=True):
            if id(prop) in wanted:
                raw[id(prop)] = payload[start:end]
        needed -= wanted
        if not needed:
            break
    if needed:
        raise vcf.VcfError("export-original-property-boundary")
    return raw


def _line(prop: vcf.Property) -> bytes:
    head = ".".join(filter(None, (prop.group, prop.name))).encode("ascii")
    params = b"".join(b";" + key.encode("ascii") + (b"=" + value if value else b"")
                      for key, value in prop.parameters)
    logical = head + params + b":" + prop.value
    # New text is UTF-8. Fold on a code point boundary. Referenced legacy
    # and attachment properties use their original lines and folding.
    try:
        logical.decode("utf-8")
    except UnicodeDecodeError:
        raise vcf.VcfError("export-edited-property-encoding") from None
    pieces = []
    start, width = 0, 75
    while len(logical) - start > width:
        end = start + width
        while logical[end] & 0xC0 == 0x80:
            end -= 1
        pieces.append(logical[start:end])
        start, width = end, 74
    return b"\r\n ".join((*pieces, logical[start:])) + b"\r\n"


def render(data: bytes, originals: tuple[Record, ...], records: tuple[Record, ...]) -> bytes:
    original_cards = {record.id: record.card for record in originals}
    changed = {record.id for record in records
               if record.id not in original_cards or record.card.properties != original_cards[record.id].properties}
    referenced = {id(prop) for record in records if record.id in changed for prop in record.card.properties}
    original_ids = {id(prop) for record in originals for prop in record.card.properties} if changed else set()
    raw_properties = _raw_properties(data, originals, referenced & original_ids)
    output = bytearray()

    def emit(piece):
        if len(output) + len(piece) > vcf.MAX_FILE_BYTES:
            raise vcf.VcfError("export-file-size-limit")
        output.extend(piece)

    source = memoryview(data)
    for record in records:
        card = record.card
        if record.id not in changed:
            original = original_cards[record.id]
            emit(source[original.start:original.end])
            continue
        emit(b"BEGIN:VCARD\r\n")
        for prop in card.properties:
            raw = raw_properties.get(id(prop))
            emit(raw if raw is not None else _line(prop))
        emit(b"END:VCARD\r\n")
    return bytes(output)


def _signature(line):
    params = tuple(sorted((key.upper(), tuple(vals)) for key, vals in line.params.items()))
    return line.name.upper(), (line.group or "").upper(), params, tuple(line.singletonparams), line.value


def _intended(prop, parent):
    from vobject import base

    params = []
    for key, raw in prop.parameters:
        value = raw.decode("utf-8", "surrogateescape")
        parts = base.parseParams(";" + key + ("=" + value if raw else ""))
        if len(parts) != 1 or parts[0][0].upper() != key or (len(parts[0]) == 1) != (not raw):
            raise vcf.VcfError("export-independent-parameter-mismatch")
        params.extend(parts)
    line = base.ContentLine(prop.name, params, prop.value.decode("utf-8", "surrogateescape"),
                            group=prop.group or None, encoded=True)
    line.parentBehavior = parent
    line.autoBehavior()
    if prop.text is None and isinstance(line.value, bytes):
        if line.value != base64.b64decode(prop.value, validate=True):
            raise vcf.VcfError("export-independent-attachment-mismatch")
    return _signature(line)


def verify(output: bytes, data: bytes, originals: tuple[Record, ...], records: tuple[Record, ...]) -> None:
    """Verify byte/property identity and reimport each full component with vObject."""
    import vobject

    inspection = vcf.inspect(output)
    if not inspection.exportable or len(inspection.cards) != len(records):
        raise vcf.VcfError("export-record-mismatch")
    original_cards = {record.id: record.card for record in originals}
    for actual, record in zip(inspection.cards, records, strict=True):
        expected = record.card
        if (actual.version, actual.properties) != (expected.version, expected.properties):
            raise vcf.VcfError("export-property-value-mismatch")
        original = original_cards.get(record.id)
        if (original is not None and expected.properties == original.properties
                and output[actual.start:actual.end] != data[original.start:original.end]):
            raise vcf.VcfError("export-untouched-record-byte-mismatch")

    # Verify unchanged physical property lines inside modified records too.
    expected_refs = {id(prop) for record in records for prop in record.card.properties}
    expected_refs &= {id(prop) for original in originals for prop in original.card.properties}
    before = _raw_properties(data, originals, expected_refs)
    compared = [(prop, actual_prop) for record, actual in zip(records, inspection.cards, strict=True)
                for prop, actual_prop in zip(record.card.properties, actual.properties, strict=True) if id(prop) in before]
    projected = tuple(Record(record.id, card) for record, card in zip(records, inspection.cards, strict=True))
    after = _raw_properties(output, projected, {id(actual_prop) for _, actual_prop in compared})
    if any(before[id(prop)] != after[id(actual)] for prop, actual in compared):
        raise vcf.VcfError("export-untouched-property-byte-mismatch")

    try:
        text = output.decode("utf-8-sig", "surrogateescape").replace("\r\n", "\n").replace("\r", "\n")
        imported = vobject.readComponents(text, transform=False, allowQP=True, max_nesting=1)
        for other, record in zip_longest(imported, records):
            if other is None or record is None or other.name != "VCARD" or other.version.value != record.card.version:
                raise vcf.VcfError("export-independent-record-mismatch")
            actual = Counter(_signature(line) for line in other.getChildren())
            # Construct the expected signatures from the intended property
            # model directly, before any wire serialization or folding.
            expected = Counter(_intended(prop, other.behavior) for prop in record.card.properties)
            if actual != expected:
                raise vcf.VcfError("export-independent-value-or-metadata-mismatch")
    except vcf.VcfError:
        raise
    except Exception:
        raise vcf.VcfError("independent-reimport-failed") from None
