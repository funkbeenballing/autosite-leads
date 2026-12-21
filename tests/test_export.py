import csv
import io
import zipfile
import xml.etree.ElementTree as ET

from autosite import export

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
      "ct": "http://schemas.openxmlformats.org/package/2006/content-types"}
R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

ROWS = [
    {"name": "Café <Zoë> & Sons", "phone": "4145550101", "address": "1 Main St",
     "city": "Chicago, IL", "niche": "restaurants", "status": "qualified",
     "status_reason": "no website", "website": None,
     "maps_url": "https://www.google.com/maps/search/?api=1&query=Caf%C3%A9+Zo%C3%AB",
     "source": "osm", "rating": 4.5, "review_count": 120, "notes": "bad\x01char",
     "created_at": "2026-12-20T15:04:05+00:00", "id": 7},
    {"name": "=HYPERLINK(\"x\")", "phone": None, "rating": None, "review_count": None,
     "website": "https://example.com/a?b=1&c=2", "source": "google"},
]


def parse_xlsx(data: bytes) -> dict:
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None
    return {n: ET.fromstring(z.read(n)) for n in z.namelist()}


def cells(sheet) -> dict:
    out = {}
    for c in sheet.iterfind(".//m:sheetData/m:row/m:c", NS):
        t = c.get("t")
        if t == "inlineStr":
            out[c.get("r")] = "".join(x.text or "" for x in c.iterfind(".//m:t", NS))
        else:
            out[c.get("r")] = float(c.find("m:v", NS).text)
    return out


def test_csv_has_bom_headers_and_values():
    buf = io.BytesIO()
    export.write_csv(ROWS, buf)
    raw = buf.getvalue()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows[0] == [h for _, h in export.EXPORT_COLUMNS]
    assert rows[1][0] == "Café <Zoë> & Sons" and rows[1][1] == "(414) 555-0101"
    r = dict(zip(rows[0], rows[1]))
    assert r["Rating"] == "4.5" and r["Reviews"] == "120" and r["Lead #"] == "7"
    assert r["Business type"] == "Restaurant" and r["Status"] == "No website"
    assert r["Verified?"] == "Unverified - check Maps" and r["Source"] == "OpenStreetMap"
    assert r["Added"] == "2026-12-20" and r["Google Maps"] == ROWS[0]["maps_url"]  # raw URL
    assert rows[2][0].startswith("'=")  # formula injection defused
    assert len(rows) == 3


def test_csv_text_stream():
    s = io.StringIO()
    export.write_csv([], s)
    assert s.getvalue().startswith("\ufeffName,Phone")


def test_xlsx_parts_parse_and_are_wired_up():
    parts = parse_xlsx(export.xlsx_bytes(ROWS))
    names = set(parts)
    assert {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
            "xl/_rels/workbook.xml.rels", "xl/styles.xml",
            "xl/worksheets/sheet1.xml", "xl/worksheets/_rels/sheet1.xml.rels"} <= names
    # Every Override points at a real part, every part (but rels) has a type.
    overrides = {o.get("PartName").lstrip("/") for o in parts["[Content_Types].xml"]
                 .iterfind("ct:Override", NS)}
    assert overrides <= names
    assert {n for n in names if not n.endswith(".rels")} - {"[Content_Types].xml"} <= overrides
    # Relationship targets exist.
    for rel in parts["xl/_rels/workbook.xml.rels"].iterfind("pr:Relationship", NS):
        assert "xl/" + rel.get("Target") in names
    for rel in parts["_rels/.rels"].iterfind("pr:Relationship", NS):
        assert rel.get("Target") in names
    styles = parts["xl/styles.xml"]
    for tag in ("fonts", "fills", "borders", "cellStyleXfs", "cellXfs"):
        el = styles.find(f"m:{tag}", NS)
        assert int(el.get("count")) == len(list(el)) >= 1
    assert styles.find("m:fonts/m:font[2]/m:b", NS) is not None  # bold header font
    assert len(list(styles.find("m:fills", NS))) >= 2


def test_xlsx_cells_header_freeze_filter_links():
    parts = parse_xlsx(export.xlsx_bytes(ROWS, sheet="Chicago: restaurants?"))
    sheet = parts["xl/worksheets/sheet1.xml"]
    c = cells(sheet)
    assert c["A1"] == "Name" and c["H1"] == "Notes"
    assert c["A2"] == "Café <Zoë> & Sons" and c["B2"] == "(414) 555-0101"
    assert c["M2"] == 4.5 and c["N2"] == 120.0 and c["P2"] == 7.0
    assert c["I2"] == "Open in Maps" and c["E2"] == "Restaurant" and c["F2"] == "No website"
    assert c["H2"] == "badchar"           # control char stripped
    assert c["A3"] == '=HYPERLINK("x")'   # stays text, never a formula
    assert sheet.find(".//m:f", NS) is None
    assert sheet.find("m:autoFilter", NS).get("ref") == "A1:Q3"
    assert sheet.find("m:dimension", NS).get("ref") == "A1:Q3"
    pane = sheet.find("m:sheetViews/m:sheetView/m:pane", NS)
    assert pane.get("state") == "frozen" and pane.get("ySplit") == "1"
    assert all(x.get("s") == "1" for x in sheet.iterfind(".//m:row[@r='1']/m:c", NS))
    assert len(list(sheet.iterfind("m:cols/m:col", NS))) == 17
    # Child order Excel requires.
    order = [el.tag.split("}")[1] for el in sheet]
    assert order == ["dimension", "sheetViews", "sheetFormatPr", "cols", "sheetData",
                     "autoFilter", "hyperlinks", "pageMargins"]
    links = {h.get("ref"): h.get(R_ID) for h in sheet.iterfind("m:hyperlinks/m:hyperlink", NS)}
    rels = {r.get("Id"): r for r in parts["xl/worksheets/_rels/sheet1.xml.rels"]}
    assert set(links) == {"I2", "J3"}
    assert rels[links["I2"]].get("Target") == export._link_target(ROWS[0]["maps_url"])
    assert "&" in rels[links["I2"]].get("Target") and "=" in rels[links["I2"]].get("Target")
    assert rels[links["J3"]].get("Target") == "https://example.com/a?b=1&c=2"
    assert all(r.get("TargetMode") == "External" for r in rels.values())
    wb = parts["xl/workbook.xml"]
    name = wb.find("m:sheets/m:sheet", NS).get("name")
    assert name == "Chicago  restaurants" and len(name) <= 31
    assert wb.find("m:definedNames/m:definedName", NS).text == "'Chicago  restaurants'!$A$1:$Q$3"


def test_xlsx_empty_and_custom_columns():
    parts = parse_xlsx(export.xlsx_bytes([], columns=[("name", "Name")]))
    sheet = parts["xl/worksheets/sheet1.xml"]
    assert sheet.find("m:autoFilter", NS).get("ref") == "A1:A1"
    assert "xl/worksheets/_rels/sheet1.xml.rels" not in parts
    assert cells(sheet) == {"A1": "Name"}


def test_helpers():
    assert export.col_letter(0) == "A" and export.col_letter(25) == "Z"
    assert export.col_letter(26) == "AA" and export.col_letter(701) == "ZZ"
    assert export.export_filename({"city": "Chicago, IL", "niche": "restaurants"}, "xlsx",
                                  today="2026-12-20") == "leads-chicago-restaurants-2026-12-20.xlsx"
    assert export.export_filename({}, ".csv", today="2026-12-20") == "leads-2026-12-20.csv"


def test_headers_order_and_labels():
    assert [h for _, h in export.EXPORT_COLUMNS] == [
        "Name", "Phone", "Address", "City", "Business type", "Status", "Verified?", "Notes",
        "Google Maps", "Website", "Why", "Source", "Rating", "Reviews", "Added", "Lead #", "Favorite"]
    labels = {s: export._cell_value("status", {"status": s}) for s in
              ("new", "qualified", "has_website", "disqualified", "contacted", "won", "lost",
               "opted_out", "site_built")}
    assert labels == {"new": "New", "qualified": "No website", "has_website": "Has website",
                      "disqualified": "Chain / excluded", "contacted": "Contacted",
                      "won": "Won", "lost": "Lost", "opted_out": "Opted out",
                      "site_built": "Site built"}


def test_verified_only_for_osm_no_website_leads():
    v = lambda **kw: export._cell_value("verified", kw)  # noqa: E731
    assert v(source="osm", status="qualified", website=None) == "Unverified - check Maps"
    assert v(source="google", status="qualified", website=None) == ""
    assert v(source="osm", status="qualified", website="https://facebook.com/x") == ""
    assert v(source="osm", status="has_website", website="https://x.com") == ""


def test_truncate_by_utf16_units():
    text = "\U0001F600" * 20000            # 2 units each
    out = export._clean_text(text)
    assert len(out.encode("utf-16-le")) // 2 <= export.MAX_CELL
    assert len(out) == export.MAX_CELL // 2  # whole emoji only, no split pair
    odd = "a" + "\U0001F600" * 20000
    assert len(export._clean_text(odd).encode("utf-16-le")) // 2 <= export.MAX_CELL
    export._clean_text(odd).encode("utf-8")  # no lone surrogate left
    assert export._clean_text("x" * 40000) == "x" * export.MAX_CELL


def test_hyperlink_target_is_percent_encoded_and_capped(monkeypatch):
    url = "https://www.google.com/maps/search/?api=1&query=Caf\u00e9 \"Zo\u00eb\"|x"
    t = export._link_target(url)
    assert t.isascii() and " " not in t and '"' not in t and "|" not in t
    assert t.startswith("https://www.google.com/maps/search/?api=1&query=Caf%C3%A9%20")
    already = "https://x.com/a%20b?q=1"
    assert export._link_target(already) == already     # % kept: no double-encoding
    monkeypatch.setattr(export, "MAX_LINKS", 2)
    rows = [{"name": f"n{i}", "maps_url": f"https://m.example/{i}"} for i in range(4)]
    parts = parse_xlsx(export.xlsx_bytes(rows))
    sheet = parts["xl/worksheets/sheet1.xml"]
    assert len(list(sheet.iterfind("m:hyperlinks/m:hyperlink", NS))) == 2
    c = cells(sheet)
    assert c["I2"] == "Open in Maps" and c["I4"] == "https://m.example/2"  # plain text past cap


def test_export_notes_log_and_favorite_column():
    rows = [{"name": "A", "favorite": True, "notes": "two",
             "notes_log": "2020-05-06 one\n2021-07-08 two"},
            {"name": "B", "favorite": False, "notes": "plain"}]
    text = export.csv_bytes(rows).decode("utf-8-sig")
    lines = list(__import__("csv").reader(io.StringIO(text)))
    head = lines[0]
    notes_i, fav_i = head.index("Notes"), head.index("Favorite")
    assert lines[1][notes_i] == "2020-05-06 one\n2021-07-08 two"
    assert lines[1][fav_i] == "Yes" and lines[2][fav_i] == ""
    assert lines[2][notes_i] == "plain"      # rows without a log fall back to notes
