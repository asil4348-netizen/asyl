"""Read and write the small, text-oriented Excel workbooks used by the app."""

from decimal import Decimal, InvalidOperation
from io import BytesIO
import posixpath
import re
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib


MAX_XLSX_BYTES = 8_000_000
MAX_EXPANDED_BYTES = 32_000_000
MAX_ROWS = 10_001
MAX_COLUMNS = 64
MAX_TEXT_LENGTH = 32_767
MAX_XML_MARKUP = 850_000
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
STRICT_MAIN_NS = "http://purl.oclc.org/ooxml/spreadsheetml/main"
DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
STRICT_DOC_REL_NS = "http://purl.oclc.org/ooxml/officeDocument/relationships"
PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CONTENT_TYPE_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
CELL_REF = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
XML_DECLARATION = re.compile(rb"<!DOCTYPE|<!ENTITY", re.IGNORECASE)
XSTRING_ESCAPE = re.compile(r"_x([0-9a-fA-F]{4})_")
INVALID_XML_CHAR = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
BAD_FORMAT = "Excel файлын оқу мүмкін болмады. Файлды .xlsx пішімінде сақтап, қайта жүктеңіз."
TOO_LARGE = "Excel файлы тым үлкен. Файлды бірнеше бөлікке бөліп жүктеңіз."


def _column_name(index):
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


def write_xlsx(rows):
    """Write rows as literal text cells, preserving leading zeros and plus signs."""
    sheet = ET.Element("worksheet", xmlns=MAIN_NS)
    data = ET.SubElement(sheet, "sheetData")
    column_count = 0
    for row_number, row in enumerate(rows, start=1):
        element = ET.SubElement(data, "row", r=str(row_number))
        for column, value in enumerate(row, start=1):
            column_count = max(column_count, column)
            if value is None or value == "":
                continue
            value = XSTRING_ESCAPE.sub(lambda match: "_x005F_" + match[0][1:], str(value))
            value = INVALID_XML_CHAR.sub(lambda match: f"_x{ord(match[0]):04X}_", value)
            value = value.replace("\r", "_x000D_")
            cell = ET.SubElement(element, "c", r=f"{_column_name(column)}{row_number}", t="inlineStr", s="1")
            ET.SubElement(ET.SubElement(cell, "is"), "t", {"xml:space": "preserve"}).text = value

    if column_count:
        columns = ET.Element("cols")
        ET.SubElement(columns, "col", min="1", max=str(column_count), width="24", customWidth="1", style="1")
        sheet.insert(0, columns)

    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", f"""
<Types xmlns="{CONTENT_TYPE_NS}">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>""".strip())
        archive.writestr("_rels/.rels", f"""
<Relationships xmlns="{PACKAGE_REL_NS}">
  <Relationship Id="rId1" Type="{DOC_REL_NS}/officeDocument" Target="xl/workbook.xml"/>
</Relationships>""".strip())
        archive.writestr("xl/workbook.xml", f"""
<workbook xmlns="{MAIN_NS}" xmlns:r="{DOC_REL_NS}">
  <sheets><sheet name="Деректер" sheetId="1" r:id="rId1"/></sheets>
</workbook>""".strip())
        archive.writestr("xl/_rels/workbook.xml.rels", f"""
<Relationships xmlns="{PACKAGE_REL_NS}">
  <Relationship Id="rId1" Type="{DOC_REL_NS}/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="{DOC_REL_NS}/styles" Target="styles.xml"/>
</Relationships>""".strip())
        archive.writestr("xl/styles.xml", f"""
<styleSheet xmlns="{MAIN_NS}">
  <fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>
  <fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
  <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="2">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
  </cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>""".strip())
        archive.writestr("xl/worksheets/sheet1.xml", ET.tostring(sheet, encoding="utf-8", xml_declaration=True))
    return output.getvalue()


def _read_xml(archive, part, max_size=MAX_EXPANDED_BYTES):
    if archive.getinfo(part).file_size > max_size:
        raise ValueError(TOO_LARGE)
    content = archive.read(part)
    markup = content.replace(b"\0", b"")
    if XML_DECLARATION.search(markup):
        raise ValueError("Excel файлында қолдау көрсетілмейтін XML анықтамасы бар.")
    if markup.count(b"<") > MAX_XML_MARKUP:
        raise ValueError(TOO_LARGE)
    return content


def _relationship_file(part):
    folder, name = posixpath.split(part)
    return posixpath.join(folder, "_rels", name + ".rels")


def _relationships(archive, part):
    root = ET.fromstring(_read_xml(archive, _relationship_file(part), max_size=1_000_000))
    tag = f"{{{PACKAGE_REL_NS}}}"
    if root.tag != tag + "Relationships":
        raise ValueError(BAD_FORMAT)
    return root.findall(tag + "Relationship")


def _matches_type(relation, kind):
    return relation.get("Type") in (f"{DOC_REL_NS}/{kind}", f"{STRICT_DOC_REL_NS}/{kind}")


def _target(part, relation):
    if relation is None or relation.get("TargetMode", "Internal") != "Internal":
        raise ValueError(BAD_FORMAT)
    try:
        url = urlsplit(relation.get("Target", ""))
    except ValueError as error:
        raise ValueError(BAD_FORMAT) from error
    path = unquote(url.path)
    if url.scheme or url.netloc or url.query or url.fragment or not path or "\\" in path:
        raise ValueError(BAD_FORMAT)
    if path.startswith("/"):
        target = posixpath.normpath(path[1:])
    else:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(part), path))
    if target.startswith(("../", "/")) or target in (".", ".."):
        raise ValueError(BAD_FORMAT)
    return target


def _read_text(element, ns):
    parts = []
    for part in element:
        if part.tag == ns + "t":
            parts.append(part.text or "")
        elif part.tag == ns + "r":
            parts.append(part.findtext(ns + "t", ""))
    decoded = XSTRING_ESCAPE.sub(lambda match: chr(int(match[1], 16)), "".join(parts))
    try:
        return decoded.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    except UnicodeError as error:
        raise ValueError(BAD_FORMAT) from error


def _cell_text(cell, ns, strings, row_number):
    if cell.find(ns + "f") is not None:
        raise ValueError(f"{row_number}-жолда формула бар. Формуланы мәнге ауыстырып, қайта жүктеңіз.")
    cell_type = cell.get("t", "n")
    value = cell.findtext(ns + "v", "")
    if cell_type == "inlineStr":
        inline = cell.find(ns + "is")
        result = _read_text(inline, ns) if inline is not None else ""
    elif cell_type == "s":
        if not value.isascii() or not value.isdecimal() or len(value) > 8 or int(value) >= len(strings):
            raise ValueError(BAD_FORMAT)
        result = strings[int(value)]
    elif cell_type == "e":
        raise ValueError(f"{row_number}-жолда Excel қатесі бар. Ұяшық мәнін түзетіңіз.")
    elif cell_type == "b":
        if value not in ("0", "1"):
            raise ValueError(BAD_FORMAT)
        result = "TRUE" if value == "1" else "FALSE"
    elif cell_type == "n" and value:
        try:
            number = Decimal(value)
            if not number.is_finite() or abs(number.adjusted()) > 160 or len(value) > MAX_TEXT_LENGTH:
                raise ValueError(f"{row_number}-жолда жарамсыз сан бар.")
            result = format(number, "f")
        except InvalidOperation as error:
            raise ValueError(f"{row_number}-жолда жарамсыз сан бар.") from error
        if "." in result:
            result = result.rstrip("0").rstrip(".")
    elif cell_type in ("n", "str", "d"):
        result = value
    else:
        raise ValueError(BAD_FORMAT)
    if len(result) > MAX_TEXT_LENGTH:
        raise ValueError(f"{row_number}-жолдағы ұяшық мәтіні тым ұзын.")
    return result


def _read_rows(content, ns, strings):
    stack = []
    rows = []
    previous_row = 0
    for event, element in ET.iterparse(BytesIO(content), events=("start", "end")):
        if event == "start":
            if not stack and element.tag != ns + "worksheet":
                raise ValueError(BAD_FORMAT)
            stack.append(element)
            continue
        stack.pop()
        if len(stack) != 2 or stack[-1].tag != ns + "sheetData" or element.tag != ns + "row":
            continue
        raw_number = element.get("r", str(previous_row + 1))
        if not raw_number.isascii() or not raw_number.isdecimal() or len(raw_number) > 7:
            raise ValueError(BAD_FORMAT)
        row_number = int(raw_number)
        if row_number <= previous_row:
            raise ValueError(BAD_FORMAT)
        previous_row = row_number
        values = []
        previous_column = 0
        for cell in element.findall(ns + "c"):
            reference = cell.get("r")
            column = previous_column + 1
            if reference is not None:
                match = CELL_REF.fullmatch(reference)
                if not match or int(match[2]) != row_number:
                    raise ValueError(BAD_FORMAT)
                column = 0
                for letter in match[1]:
                    column = column * 26 + ord(letter) - ord("A") + 1
            if column <= previous_column:
                raise ValueError(BAD_FORMAT)
            previous_column = column
            value = _cell_text(cell, ns, strings, row_number)
            if column > MAX_COLUMNS:
                if value:
                    raise ValueError(f"{row_number}-жолда баған саны тым көп.")
                continue
            values.extend([""] * (column - len(values) - 1))
            values.append(value)
        while values and not values[-1]:
            values.pop()
        if values:
            if len(rows) >= MAX_ROWS:
                raise ValueError(TOO_LARGE)
            rows.append((row_number, values))
        stack[-1].remove(element)
    return rows


def read_xlsx(content):
    """Read the first tab and return its nonempty rows with their Excel row numbers."""
    if len(content) > MAX_XLSX_BYTES:
        raise ValueError(TOO_LARGE)
    try:
        with ZipFile(BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > 1024 or sum(member.file_size for member in members) > MAX_EXPANDED_BYTES:
                raise ValueError(TOO_LARGE)
            if len({member.filename for member in members}) != len(members) or any(
                member.flag_bits & 1 or member.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                for member in members
            ):
                raise ValueError(BAD_FORMAT)
            documents = _relationships(archive, "")
            workbook = _target("", next((item for item in documents if _matches_type(item, "officeDocument")), None))
            root = ET.fromstring(_read_xml(archive, workbook, max_size=1_000_000))
            ns = next((f"{{{uri}}}" for uri in (MAIN_NS, STRICT_MAIN_NS) if root.tag == f"{{{uri}}}workbook"), None)
            if ns is None:
                raise ValueError(BAD_FORMAT)
            sheet = root.find(f"{ns}sheets/{ns}sheet")
            if sheet is None:
                raise ValueError(BAD_FORMAT)
            sheet_id = sheet.get(f"{{{DOC_REL_NS}}}id") or sheet.get(f"{{{STRICT_DOC_REL_NS}}}id")
            relationships = _relationships(archive, workbook)
            relation = next((item for item in relationships if item.get("Id") == sheet_id and _matches_type(item, "worksheet")), None)
            worksheet = _target(workbook, relation)
            strings = []
            relation = next((item for item in relationships if _matches_type(item, "sharedStrings")), None)
            if relation is not None:
                shared = ET.fromstring(_read_xml(archive, _target(workbook, relation)))
                strings = [_read_text(item, ns) for item in shared.findall(ns + "si")]
            return _read_rows(_read_xml(archive, worksheet), ns, strings)
    except (KeyError, OSError, EOFError, ET.ParseError, BadZipFile, RuntimeError, zlib.error) as error:
        raise ValueError(BAD_FORMAT) from error
