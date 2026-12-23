"""Tabular export helpers for reports: CSV and a minimal ``.xlsx`` writer.

The workbook writer emits a standards-compliant SpreadsheetML package using
only the standard library (``zipfile`` + inline strings), so Excel export adds
no third-party dependency. Exports are capped at
:data:`MAX_EXPORT_ROWS` rows to keep memory bounded on large tenants.
"""

import csv
import io
import zipfile
from xml.sax.saxutils import escape

#: Hard cap on rows written to a single export file.
MAX_EXPORT_ROWS = 10_000


def _cell_text(value) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


#: Leading characters spreadsheet apps interpret as the start of a formula.
#: User-controlled text (e.g. an inquiry subject) beginning with one of these
#: is a CSV/Formula-injection vector when the export is opened in Excel.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(text: str) -> str:
    """Neutralise spreadsheet formula injection in a CSV cell."""
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def rows_to_csv(header, rows) -> str:
    """Serialise ``(header, rows)`` to CSV text (formula-injection safe)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([_csv_safe(_cell_text(h)) for h in header])
    for row in rows:
        writer.writerow([_csv_safe(_cell_text(cell)) for cell in row])
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Minimal XLSX (Office Open XML) writer
# ---------------------------------------------------------------------------
_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    "</Types>"
)

_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
    "</Relationships>"
)

_WORKBOOK = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<sheets><sheet name="Report" sheetId="1" r:id="rId1"/></sheets>'
    "</workbook>"
)

_WORKBOOK_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
    "</Relationships>"
)


def _column_name(index: int) -> str:
    """0-based column index → spreadsheet letters (0 → A, 26 → AA)."""
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _sheet_xml(header, rows) -> str:
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "<sheetData>",
    ]

    def emit_row(row_index, values):
        cells = []
        for col_index, value in enumerate(values):
            text = escape(_cell_text(value))
            ref = f"{_column_name(col_index)}{row_index}"
            cells.append(
                f'<c r="{ref}" t="inlineStr">'
                f"<is><t>{text}</t></is></c>"
            )
        parts.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    emit_row(1, header)
    for offset, row in enumerate(rows, start=2):
        emit_row(offset, row)
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def rows_to_xlsx(header, rows) -> bytes:
    """Serialise ``(header, rows)`` to a minimal ``.xlsx`` byte string."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES)
        zf.writestr("_rels/.rels", _RELS)
        zf.writestr("xl/workbook.xml", _WORKBOOK)
        zf.writestr("xl/_rels/workbook.xml.rels", _WORKBOOK_RELS)
        zf.writestr("xl/worksheets/sheet1.xml", _sheet_xml(header, rows))
    return buffer.getvalue()
