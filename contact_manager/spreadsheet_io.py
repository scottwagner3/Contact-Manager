"""Read the limited XLSX data model without loading styles, links or executable content."""

import re
from dataclasses import dataclass
from io import BytesIO
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError

from .storage import StorageError

MAX_UPLOAD = 16 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024
MAX_PART = 32 * 1024 * 1024
MAX_ROWS = 10_000
MAX_COLUMNS = 256
MAX_CELLS = 500_000
MAX_TEXT = 32_767
_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_FIXED = {"[Content_Types].xml", "_rels/.rels", "docProps/app.xml", "docProps/core.xml", "docProps/custom.xml",
          "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/sharedStrings.xml", "xl/styles.xml", "xl/calcChain.xml"}
_PART = re.compile(r"xl/(?:theme/theme\d+\.xml|worksheets/(?:sheet\d+\.xml|_rels/sheet\d+\.xml\.rels)|"
                   r"tables/table\d+\.xml|comments/comment\d+\.xml|comments\d+\.xml|drawings/[^/]+\.vml)")
_COORD = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,5})")
_XSTRING = re.compile(r"_x([0-9a-fA-F]{4})_")
# Only local cell arithmetic and simple aggregates may contribute cached text. No links, DDE,
# named ranges, arrays, shared formulas, volatile functions or functions with side effects.
# Consume tokens without backtracking into earlier references on an invalid suffix.
_FORMULA = re.compile(r'(?:[0-9.+*/^%()&,: \t-]|\$?[A-Z]{1,3}\$?[1-9][0-9]{0,5}|SUM|MIN|MAX|AVERAGE|CONCAT|"[^"\r\n]*")++')


@dataclass(frozen=True, slots=True)
class Cell:
    text: str
    kind: str = "text"


def escape_text(text):
    # Escape an existing marker before escaping carriage returns. This keeps
    # literal escape-like contact values literal when Excel reads the file.
    return _XSTRING.sub(lambda match: "_x005F_" + match[0][1:], text).replace("\r", "_x000D_")


def _unescape_text(text):
    if "_x" not in text:
        return text
    unescaped = _XSTRING.sub(lambda match: chr(int(match[1], 16)), text)
    # Excel can encode supplementary characters as paired UTF-16 surrogates.
    return unescaped.encode("utf-16-le", "surrogatepass").decode("utf-16-le")


def _xml(archive, path):
    return fromstring(archive.read(path), forbid_dtd=True, forbid_entities=True, forbid_external=True)


def _archive_parts(archive):
    entries = archive.infolist()
    paths = {entry.filename for entry in entries}
    if (len(entries) > 50 or len(paths) != len(entries) or sum(entry.file_size for entry in entries) > MAX_EXPANDED
            or any(entry.file_size > MAX_PART or entry.flag_bits & 1
                   or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED} for entry in entries)):
        raise StorageError("The compressed workbook exceeds its safety limits or uses unsupported ZIP features.")
    if any(path not in _FIXED and not _PART.fullmatch(path) for path in paths):
        raise StorageError("Unsupported workbook contents. Save a plain XLSX without macros, objects or external links.")
    types = _xml(archive, "[Content_Types].xml")
    if any(any(value in item.get("ContentType", "").lower() for value in ("macro", "activex", "oleobject"))
           for item in types):
        raise StorageError("Macro-enabled or embedded workbook content is unsupported.")
    for path in paths:
        if path.endswith(".rels"):
            for relation in _xml(archive, path):
                target = relation.get("Target", "")
                if relation.get("TargetMode", "Internal") != "Internal" or any(c in target for c in ":\\%?#") or target.startswith("//"):
                    raise StorageError("Remove external workbook links and try again.")
    return paths


def _strings(element):
    # Exclude pronunciation guides and read plain or rich-text runs verbatim.
    value = "".join(_unescape_text(child.text or "") for child in element.findall(f"{_MAIN}t") +
                    element.findall(f"{_MAIN}r/{_MAIN}t")) if element is not None else ""
    if len(value) > MAX_TEXT:
        raise StorageError("A workbook cell exceeds Excel's text limit.")
    return value


def _cell(element, shared, allow_cache, row):
    kind = element.get("t", "n")
    value = element.findtext(f"{_MAIN}v", "")
    formula = element.find(f"{_MAIN}f")
    if formula is not None:
        text = formula.text or ""
        if (not allow_cache or formula.attrib or len(text) > 512 or not _FORMULA.fullmatch(text)
                or not value or kind != "str" or len(value) > MAX_TEXT):
            raise StorageError(f"Row {row} has an unsupported formula or no cached text result. Paste values as text.")
        return Cell(_unescape_text(value), "cached")
    if kind == "s":
        if not re.fullmatch(r"[0-9]{1,6}", value) or int(value) >= len(shared):
            raise StorageError(f"Row {row} contains an invalid shared text value.")
        return Cell(shared[int(value)])
    if kind == "inlineStr":
        return Cell(_strings(element.find(f"{_MAIN}is")))
    if not value:
        return Cell("")
    if kind != "str" or len(value) > MAX_TEXT:
        raise StorageError(f"Row {row} contains a number, date, error or other non-text value. Format the cell as Text and re-enter it.")
    return Cell(_unescape_text(value))


def _rows(root, shared, allow_cache):
    sheet = root.find(f"{_MAIN}sheetData")
    if root.tag != f"{_MAIN}worksheet" or sheet is None or len(sheet) > MAX_ROWS + 1:
        raise StorageError("The worksheet exceeds the row limit or cannot be read.")
    rows = {}
    count = 0
    for item in sheet:
        row = item.get("r", "")
        if not re.fullmatch(r"[1-9][0-9]{0,4}", row) or int(row) > MAX_ROWS + 1 or int(row) in rows:
            raise StorageError("The workbook contains an invalid worksheet row.")
        current = rows[int(row)] = {}
        for element in item:
            coordinate = _COORD.fullmatch(element.get("r", ""))
            if element.tag != f"{_MAIN}c" or not coordinate or coordinate[2] != row:
                raise StorageError(f"Row {row} contains an invalid cell address.")
            column = 0
            for char in coordinate[1]:
                column = column * 26 + ord(char) - ord("A") + 1
            count += 1
            if column > MAX_COLUMNS or column in current or count > MAX_CELLS:
                raise StorageError("The workbook exceeds its supported column or cell limit.")
            current[column] = _cell(element, shared, allow_cache and row != "1", row)
    return rows


def read(payload: bytes) -> dict[str, dict[int, dict[int, Cell]]]:
    """Return cells keyed by worksheet, row and column. Excel formulas are never evaluated."""
    if not 0 < len(payload) <= MAX_UPLOAD:
        raise StorageError("Choose a nonempty XLSX workbook within the 16 MiB upload limit.")
    try:
        with ZipFile(BytesIO(payload)) as archive:
            paths = _archive_parts(archive)
            shared = ()
            if "xl/sharedStrings.xml" in paths:
                items = _xml(archive, "xl/sharedStrings.xml")
                if len(items) > MAX_CELLS:
                    raise StorageError("The workbook contains too many shared text values.")
                shared = tuple(_strings(item) for item in items)
            relations = {item.get("Id"): item.get("Target", "")
                         for item in _xml(archive, "xl/_rels/workbook.xml.rels")
                         if item.get("Type", "").endswith("/worksheet")}
            workbook = _xml(archive, "xl/workbook.xml")
            if (workbook.find(f"{_MAIN}externalReferences") is not None
                    or workbook.find(f"{_MAIN}definedNames/{_MAIN}definedName") is not None):
                raise StorageError("Remove workbook links and defined names, then try again.")
            sheets = {}
            used_paths = set()
            for sheet in workbook.findall(f"{_MAIN}sheets/{_MAIN}sheet"):
                name = sheet.get("name")
                target = relations.get(sheet.get(_REL_ID), "")
                path = target[1:] if target.startswith("/") else "xl/" + target
                if (name not in {"Contacts", "Instructions", "_ContactManager"} or name in sheets or path in used_paths
                        or path not in paths or not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", path)):
                    raise StorageError("Use the Contacts and Instructions worksheets from a Contact Manager workbook.")
                used_paths.add(path)
                sheets[name] = _rows(_xml(archive, path), shared, name == "Contacts")
            if sheets.keys() != {"Contacts", "Instructions", "_ContactManager"}:
                raise StorageError("The workbook is missing Contact Manager worksheets. Download a fresh copy or template.")
            return sheets
    except (BadZipFile, DefusedXmlException, ParseError, KeyError, OverflowError, RuntimeError, OSError, ValueError) as error:
        if isinstance(error, StorageError):
            raise
        raise StorageError("The workbook is damaged or contains unsafe XML. Save it as a plain XLSX and try again.") from None
