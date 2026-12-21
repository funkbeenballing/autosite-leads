"""Export leads to .csv and .xlsx, standard library only.

CSV is UTF-8 with a byte-order mark so Excel shows accents right. The
.xlsx is a minimal Office Open XML workbook written with zipfile: one
sheet, bold frozen header row, autofilter, column widths, numbers stored as
numbers and web links clickable (hyperlink relationships).
"""

from __future__ import annotations

import csv
import io
import math
import re
import urllib.parse
import zipfile
from datetime import datetime, timezone
from typing import IO, Iterable
from xml.sax.saxutils import escape, quoteattr

from autosite import presets

EXPORT_COLUMNS: list[tuple[str, str]] = [
    ("name", "Name"),
    ("phone", "Phone"),
    ("address", "Address"),
    ("city", "City"),
    ("niche", "Business type"),
    ("status", "Status"),
    ("verified", "Verified?"),
    ("notes", "Notes"),
    ("maps_url", "Google Maps"),
    ("website", "Website"),
    ("status_reason", "Why"),
    ("source", "Source"),
    ("rating", "Rating"),
    ("review_count", "Reviews"),
    ("created_at", "Added"),
    ("id", "Lead #"),
    ("favorite", "Favorite"),
]
LINK_COLUMNS = {"maps_url", "website"}
NUMBER_COLUMNS = {"rating", "review_count", "id"}
INT_COLUMNS = {"review_count", "id"}
MAPS_LINK_TEXT = "Open in Maps"

STATUS_LABELS = {
    "new": "New", "qualified": "No website", "has_website": "Has website",
    "disqualified": "Chain / excluded", "site_built": "Site built",
    "contacted": "Contacted", "won": "Won", "lost": "Lost", "opted_out": "Opted out",
}
SOURCE_LABELS = {"osm": "OpenStreetMap", "google": "Google"}
UNVERIFIED = "Unverified - check Maps"

_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
MAX_CELL = 32767        # Excel's limit per cell, counted in UTF-16 code units
MAX_URL = 2079          # Excel's limit for a hyperlink target
MAX_LINKS = 65000       # Excel's limit on hyperlinks per sheet
_URL_SAFE = ":/?#[]@!$&'()*+,;=%~"


def format_phone(value) -> str:
    """'4145550101' -> '(414) 555-0101'; anything else unchanged."""
    if value is None:
        return ""
    s = str(value)
    if re.fullmatch(r"\d{10}", s):
        return f"({s[:3]}) {s[3:6]}-{s[6:]}"
    return s


def _niche_label(niche) -> str:
    cfg = presets.NICHES.get(str(niche or "").lower())
    return (cfg or {}).get("label") or (str(niche) if niche else "")


def _cell_value(key: str, row: dict):
    """The human-readable value of one export column for a lead row."""
    value = row.get(key)
    if key == "phone":
        return format_phone(value)
    if key == "niche":
        return _niche_label(value)
    if key == "status":
        return STATUS_LABELS.get(value, str(value).replace("_", " ").capitalize()
                                 if value else "")
    if key == "verified":
        unverified = (row.get("source") == "osm" and row.get("status") == "qualified"
                      and not row.get("website"))
        return UNVERIFIED if unverified else ""
    if key == "favorite":
        return "Yes" if value else ""
    if key == "notes":
        # All live notes, oldest first, each led by its date (see db.all_matching_leads).
        return row["notes_log"] if "notes_log" in row else value
    if key == "source":
        return SOURCE_LABELS.get(value, value or "")
    if key == "created_at":
        return str(value)[:10] if value else ""
    return value


def _as_number(value) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    try:
        f = float(str(value))
    except ValueError:
        return None
    return f if math.isfinite(f) else None


# ---------------------------------------------------------------- CSV

def _csv_safe(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    s = str(value)
    # Stop Excel from running text as a formula (CSV injection).
    if s[:1] in ("=", "+", "-", "@", "\t", "\r"):
        s = "'" + s
    return s


def write_csv(rows: Iterable[dict], fileobj: IO, columns=EXPORT_COLUMNS) -> None:
    """Write rows to a binary or text file object as UTF-8 CSV with a BOM."""
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([h for _, h in columns])
    for row in rows:
        w.writerow([_csv_safe(_cell_value(k, row)) for k, _ in columns])
    text = "\ufeff" + buf.getvalue()
    if isinstance(fileobj, io.TextIOBase):
        fileobj.write(text)
    else:
        fileobj.write(text.encode("utf-8"))


def csv_bytes(rows: Iterable[dict], columns=EXPORT_COLUMNS) -> bytes:
    out = io.BytesIO()
    write_csv(rows, out, columns)
    return out.getvalue()


# ---------------------------------------------------------------- XLSX

def _truncate_utf16(text: str, limit: int = MAX_CELL) -> str:
    """Cut text to `limit` UTF-16 code units (Excel's measure), never inside a
    surrogate pair."""
    raw = text.encode("utf-16-le", "surrogatepass")
    if len(raw) <= limit * 2:
        return text
    raw = raw[:limit * 2]
    if raw[-1] & 0xFC == 0xD8:      # high surrogate cut off from its pair
        raw = raw[:-2]
    return raw.decode("utf-16-le", "surrogatepass")


def _clean_text(value) -> str:
    return _truncate_utf16(_ILLEGAL_XML.sub("", str(value)))


def _link_target(url: str) -> str:
    return urllib.parse.quote(url, safe=_URL_SAFE)


def col_letter(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    out = ""
    n = index + 1
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _sheet_name(name: str) -> str:
    s = re.sub(r"[\[\]:*?/\\]", " ", _ILLEGAL_XML.sub("", name or "")).strip().strip("'")
    return (s or "Leads")[:31]


_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

# Style ids in cellXfs below.
_S_DEFAULT, _S_HEADER, _S_LINK, _S_RATING, _S_INT = 0, 1, 2, 3, 4

_STYLES = _HEAD + f"""<styleSheet xmlns="{_NS_MAIN}">
<numFmts count="1"><numFmt numFmtId="164" formatCode="0.0"/></numFmts>
<fonts count="3">
<font><sz val="11"/><name val="Calibri"/><family val="2"/></font>
<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font>
<font><u/><sz val="11"/><color rgb="FF0563C1"/><name val="Calibri"/><family val="2"/></font>
</fonts>
<fills count="3">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFE7ECF3"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border><left/><right/><top/><bottom style="thin"><color rgb="FFB4BCC8"/></bottom><diagonal/></border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="5">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="1" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
<dxfs count="0"/>
<tableStyles count="0" defaultTableStyle="TableStyleMedium2" defaultPivotStyle="PivotStyleLight16"/>
</styleSheet>"""


def _str_cell(ref: str, value: str, style: int = 0) -> str:
    s = f' s="{style}"' if style else ""
    return (f'<c r="{ref}"{s} t="inlineStr"><is><t xml:space="preserve">'
            f"{escape(_clean_text(value))}</t></is></c>")


def _num_cell(ref: str, value, style: int = 0) -> str:
    s = f' s="{style}"' if style else ""
    text = repr(float(value)) if isinstance(value, float) else str(int(value))
    if text.endswith(".0"):
        text = text[:-2]
    return f'<c r="{ref}"{s}><v>{text}</v></c>'


def xlsx_bytes(rows: Iterable[dict], columns=EXPORT_COLUMNS, sheet: str = "Leads") -> bytes:
    rows = list(rows)
    columns = list(columns)
    ncols = max(1, len(columns))
    last_col = col_letter(ncols - 1)
    last_row = len(rows) + 1
    widths = [len(h) + 4 for _, h in columns]  # room for the filter button

    sheet_rows: list[str] = []
    header = "".join(_str_cell(f"{col_letter(i)}1", h, _S_HEADER)
                     for i, (_, h) in enumerate(columns))
    sheet_rows.append(f'<row r="1">{header}</row>')
    links: list[tuple[str, str]] = []
    for r, row in enumerate(rows, start=2):
        cells = []
        for i, (key, _) in enumerate(columns):
            ref = f"{col_letter(i)}{r}"
            value = _cell_value(key, row)
            if value is None or value == "":
                continue
            if key in NUMBER_COLUMNS and _as_number(value) is not None:
                num = _as_number(value)
                is_int = float(num).is_integer() and key in INT_COLUMNS
                cells.append(_num_cell(ref, int(num) if is_int else num,
                                       _S_INT if is_int else _S_RATING))
                widths[i] = max(widths[i], len(str(value)) + 2)
                continue
            text = _clean_text(value)
            if key in LINK_COLUMNS and re.match(r"https?://", text):
                target = _link_target(text)
                if len(target) <= MAX_URL and len(links) < MAX_LINKS:
                    links.append((ref, target))
                    shown = MAPS_LINK_TEXT if key == "maps_url" else text
                    cells.append(_str_cell(ref, shown, _S_LINK))
                    widths[i] = max(widths[i], min(len(shown), 60) + 2)
                    continue
            cells.append(_str_cell(ref, text))
            widths[i] = max(widths[i], min(len(text), 60) + 2)
        sheet_rows.append(f'<row r="{r}">{"".join(cells)}</row>')

    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{min(max(w, 8), 60)}" customWidth="1"/>'
        for i, w in enumerate(widths))
    hyperlinks = ""
    sheet_rels = ""
    if links:
        hyperlinks = "<hyperlinks>" + "".join(
            f'<hyperlink ref="{ref}" r:id="rId{n}"/>' for n, (ref, _) in enumerate(links, 1)
        ) + "</hyperlinks>"
        sheet_rels = _HEAD + f'<Relationships xmlns="{_NS_PKG_REL}">' + "".join(
            f'<Relationship Id="rId{n}" Type="{_REL_TYPE}/hyperlink" '
            f'Target={quoteattr(url)} TargetMode="External"/>'
            for n, (_, url) in enumerate(links, 1)) + "</Relationships>"

    ref_all = f"A1:{last_col}{last_row}"
    sheet_xml = _HEAD + (
        f'<worksheet xmlns="{_NS_MAIN}" xmlns:r="{_NS_R}">'
        f'<dimension ref="{ref_all}"/>'
        '<sheetViews><sheetView tabSelected="1" workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/>'
        '</sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="15"/>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        f'<autoFilter ref="{ref_all}"/>'
        f'{hyperlinks}'
        '<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
        '</worksheet>')

    name = _sheet_name(sheet)
    quoted = "'" + name.replace("'", "''") + "'"
    workbook = _HEAD + (
        f'<workbook xmlns="{_NS_MAIN}" xmlns:r="{_NS_R}">'
        '<bookViews><workbookView xWindow="0" yWindow="0" windowWidth="28800" '
        'windowHeight="15000"/></bookViews>'
        f'<sheets><sheet name={quoteattr(name)} sheetId="1" r:id="rId1"/></sheets>'
        '<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
        f'{escape(quoted)}!$A$1:${last_col}${last_row}</definedName></definedNames>'
        '</workbook>')

    content_types = _HEAD + (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
        '</Types>')
    root_rels = _HEAD + (
        f'<Relationships xmlns="{_NS_PKG_REL}">'
        f'<Relationship Id="rId1" Type="{_REL_TYPE}/officeDocument" Target="xl/workbook.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        f'<Relationship Id="rId3" Type="{_REL_TYPE}/extended-properties" Target="docProps/app.xml"/>'
        '</Relationships>')
    workbook_rels = _HEAD + (
        f'<Relationships xmlns="{_NS_PKG_REL}">'
        f'<Relationship Id="rId1" Type="{_REL_TYPE}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_REL_TYPE}/styles" Target="styles.xml"/>'
        '</Relationships>')
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = _HEAD + (
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        '<dc:title>AutoSite leads</dc:title><dc:creator>AutoSite</dc:creator>'
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
        '</cp:coreProperties>')
    app = _HEAD + (
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        '<Application>AutoSite</Application></Properties>')

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        z.writestr("xl/styles.xml", _STYLES)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        if sheet_rels:
            z.writestr("xl/worksheets/_rels/sheet1.xml.rels", sheet_rels)
    return out.getvalue()


def export_filename(filters: dict | None, ext: str, today: str | None = None) -> str:
    """'leads-chicago-restaurants-2026-12-20.xlsx' from the active filters."""
    f = filters or {}
    parts = ["leads"]
    for key in ("city", "niche", "status"):
        v = f.get(key)
        if isinstance(v, (list, tuple)):
            v = "-".join(map(str, v))
        if v:
            v = str(v).split(",")[0] if key == "city" else str(v)
            slug = re.sub(r"[^a-z0-9]+", "-", v.lower()).strip("-")
            if slug:
                parts.append(slug[:40])
    parts.append(today or datetime.now().strftime("%Y-%m-%d"))
    ext = ext.lstrip(".")
    return "-".join(parts) + f".{ext}"
