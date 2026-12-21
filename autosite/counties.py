"""US county boundaries (Census, via us-atlas TopoJSON) for the map and searches.

The file `web/static/counties-10m.json` is unprojected lon/lat, quantized and
delta-encoded. It is decoded once, on first use, and cached. Everything here is
offline: no tiles, no network.
"""

from __future__ import annotations

import json
import math
import re
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from autosite.places import BBox

DATA_FILE = Path(__file__).resolve().parent / "web" / "static" / "counties-10m.json"

STATE_FIPS = {
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT",
    "10": "DE", "11": "DC", "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL",
    "18": "IN", "19": "IA", "20": "KS", "21": "KY", "22": "LA", "23": "ME", "24": "MD",
    "25": "MA", "26": "MI", "27": "MN", "28": "MS", "29": "MO", "30": "MT", "31": "NE",
    "32": "NV", "33": "NH", "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND",
    "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI", "45": "SC", "46": "SD",
    "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA", "54": "WV",
    "55": "WI", "56": "WY", "60": "AS", "66": "GU", "69": "MP", "72": "PR", "78": "VI",
}
ABBR_TO_FIPS = {v: k for k, v in STATE_FIPS.items()}

MAX_REGION_COUNTIES = 30

Ring = list  # list[(lon, lat)]


@dataclass
class County:
    fips: str
    name: str                  # bare name: "Milwaukee"
    state: str                 # "WI"
    display: str               # "Milwaukee County, WI"
    bbox: BBox
    polygons: list = field(default_factory=list, repr=False)   # list[list[Ring]]
    independent: bool = False
    _ring_boxes: list | None = field(default=None, repr=False, compare=False)


_lock = threading.Lock()
_loaded: dict | None = None


def _decode_arcs(topo: dict) -> list[list[tuple[float, float]]]:
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    out = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        out.append(pts)
    return out


def _ring(arc_ids: list[int], arcs: list) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i, a in enumerate(arc_ids):
        seg = arcs[~a][::-1] if a < 0 else arcs[a]
        pts.extend(seg if i == 0 else seg[1:])
    return pts


def _is_independent(fips: str) -> bool:
    if fips[:2] == "51":
        return int(fips[2:]) >= 510
    return fips in ("24510", "29510", "32510")


def _display(fips: str, name: str, state: str, independent: bool) -> str:
    if fips == "11001":
        return "District of Columbia"
    if state == "AK":
        return f"{name}, AK"
    if re.search(r"\b(County|Parish|Borough|Municipio|Census Area|Municipality)$", name):
        base = name
    elif state == "LA":
        base = f"{name} Parish"
    elif independent:
        base = name if name.lower().endswith(" city") else f"{name} city"
    elif state == "PR":
        base = f"{name} Municipio"
    elif state in ("AS", "GU", "MP", "VI"):
        base = name
    else:
        base = f"{name} County"
    return f"{base}, {state}"


def _load() -> dict:
    global _loaded
    with _lock:
        if _loaded is not None:
            return _loaded
        topo = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        arcs = _decode_arcs(topo)
        counties: dict[str, County] = {}
        for g in topo["objects"]["counties"]["geometries"]:
            fips = str(g["id"]).zfill(5)
            state = STATE_FIPS.get(fips[:2])
            if not state:
                continue
            raw = g["arcs"] if g["type"] == "MultiPolygon" else [g["arcs"]]
            polys = [[_ring(r, arcs) for r in poly] for poly in raw]
            if state == "AK":      # the Aleutians cross the antimeridian
                polys = [[[(lo - 360 if lo > 0 else lo, la) for lo, la in ring]
                          for ring in poly] for poly in polys]
            lons = [p[0] for poly in polys for p in poly[0]]
            lats = [p[1] for poly in polys for p in poly[0]]
            name = (g.get("properties") or {}).get("name") or fips
            ind = _is_independent(fips)
            counties[fips] = County(
                fips=fips, name=name, state=state, display=_display(fips, name, state, ind),
                bbox=BBox(min(lats), min(lons), max(lats), max(lons)),
                polygons=polys, independent=ind)
        states = []
        for g in topo["objects"].get("states", {}).get("geometries", []):
            fips = str(g["id"]).zfill(2)
            if fips in STATE_FIPS:
                states.append({"fips": fips, "abbr": STATE_FIPS[fips],
                               "name": (g.get("properties") or {}).get("name") or STATE_FIPS[fips]})
        states.sort(key=lambda s: s["name"])
        _loaded = {"counties": counties, "states": states, "index": None}
        return _loaded


def get(fips: str) -> County | None:
    return _load()["counties"].get(str(fips).strip().zfill(5)) if fips else None


def all_counties() -> list[County]:
    return sorted(_load()["counties"].values(), key=lambda c: c.fips)


def states() -> list[dict]:
    return [dict(s) for s in _load()["states"]]


def normalize_fips(fips_list, *, maximum: int | None = None) -> list[str]:
    """Check codes, drop duplicates (order kept). ValueError in plain English."""
    if not isinstance(fips_list, (list, tuple)):
        raise ValueError("Counties must be a list of county codes.")
    out: list[str] = []
    for f in fips_list:
        code = str(f).strip()
        if not re.fullmatch(r"\d{5}", code) or get(code) is None:
            raise ValueError(f"I don't know the county code \"{code}\". "
                             "Pick counties on the map instead.")
        if code not in out:
            out.append(code)
    if maximum is not None and len(out) > maximum:
        raise ValueError(f"Pick at most {maximum} counties (you picked {len(out)}).")
    return out


# ---------------------------------------------------------------- find by name

def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"\bste?\.?(?=\s)", lambda m: "sainte" if m.group(0).startswith("ste") else "saint", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


_STATE_NAME_TO_ABBR: dict[str, str] | None = None
_SUFFIX = re.compile(r"\s+(county|parish|borough|census area|city and borough|municipality|"
                     r"municipio|city)$")


def _index() -> dict:
    data = _load()
    if data["index"] is None:
        idx: dict[tuple[str, str], list[County]] = {}
        for c in data["counties"].values():
            base = _norm(c.name)
            if c.independent:
                base = _SUFFIX.sub("", base) if base.endswith(" city") else base
            idx.setdefault((c.state, base), []).append(c)
        names = {_norm(s["name"]): s["abbr"] for s in data["states"]}
        names["washington dc"] = "DC"
        data["index"] = idx
        data["state_names"] = names
    return data


def find(text: str) -> County | None:
    """"Milwaukee County, WI", "milwaukee county wisconsin", "Orleans Parish, LA".
    A state is optional only when the name is unique across the US."""
    if not text or not text.strip():
        return None
    data = _index()
    t = _norm(text)
    state = None
    names = data["state_names"]
    for sname in sorted(names, key=len, reverse=True):
        if t.endswith(" " + sname):
            state, t = names[sname], t[: -len(sname) - 1].strip()
            break
    if state is None:
        m = re.search(r"\s([a-z]{2})$", t)
        if m and m.group(1).upper() in ABBR_TO_FIPS:
            state, t = m.group(1).upper(), t[:m.start()].strip()
    want_city = t.endswith(" city") or t.endswith(" city and borough")
    explicit = bool(_SUFFIX.search(t))
    name = _SUFFIX.sub("", t)
    if not name:
        return None
    if state:
        cands = list(data["index"].get((state, name), []))
    else:
        cands = [c for (st, n), cs in data["index"].items() if n == name for c in cs]
    if want_city:
        cands = [c for c in cands if c.independent] or cands
    elif explicit or len(cands) > 1:
        cands = [c for c in cands if not c.independent] or cands
    return cands[0] if len(cands) == 1 else None


# ---------------------------------------------------------------- geometry

def _norm_lon(county: County, lon: float) -> float:
    return lon - 360 if county.state == "AK" and lon > 0 else lon


def _ring_boxes(county: County) -> list:
    if county._ring_boxes is None:
        county._ring_boxes = [
            (min(p[0] for p in poly[0]), min(p[1] for p in poly[0]),
             max(p[0] for p in poly[0]), max(p[1] for p in poly[0]))
            for poly in county.polygons]
    return county._ring_boxes


def _seg_dist2(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    cx, cy = ax + t * dx, ay + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2


def contains(county: County, lat: float, lon: float, tol_deg: float = 0.01) -> bool:
    """Even-odd point in polygon (holes respected), or within tol_deg of an edge."""
    lon = _norm_lon(county, lon)
    tol2 = tol_deg * tol_deg
    for poly, (x0, y0, x1, y1) in zip(county.polygons, _ring_boxes(county)):
        if not (x0 - tol_deg <= lon <= x1 + tol_deg and y0 - tol_deg <= lat <= y1 + tol_deg):
            continue
        inside = False
        for ring in poly:
            n = len(ring)
            for i in range(n):
                ax, ay = ring[i]
                bx, by = ring[(i + 1) % n]
                if tol_deg > 0 and _seg_dist2(lon, lat, ax, ay, bx, by) <= tol2:
                    return True
                if (ay > lat) != (by > lat) and lon < (bx - ax) * (lat - ay) / (by - ay) + ax:
                    inside = not inside
        if inside:
            return True
    return False


def _seg_hits_box(ax, ay, bx, by, x0, y0, x1, y1) -> bool:
    t0, t1 = 0.0, 1.0
    dx, dy = bx - ax, by - ay
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                t0 = max(t0, r)
            else:
                if r < t0:
                    return False
                t1 = min(t1, r)
    return True


def _tile_touches(county: County, t: BBox) -> bool:
    x0, y0, x1, y1 = t.west, t.south, t.east, t.north
    for poly in county.polygons:
        for ring in poly:
            n = len(ring)
            for i in range(n):
                ax, ay = ring[i]
                if x0 <= ax <= x1 and y0 <= ay <= y1:
                    return True
                bx, by = ring[(i + 1) % n]
                if _seg_hits_box(ax, ay, bx, by, x0, y0, x1, y1):
                    return True
    # no edge touches the tile: it is either fully inside the county or outside
    return contains(county, (y0 + y1) / 2, (x0 + x1) / 2, tol_deg=0)


def _fix_antimeridian(t: BBox) -> list[BBox]:
    """Overpass wants longitudes in -180..180; Aleutian tiles use lon-360."""
    if t.west >= -180:
        return [t]
    if t.east <= -180:
        return [BBox(t.south, t.west + 360, t.north, t.east + 360)]
    return [BBox(t.south, -180.0, t.north, t.east), BBox(t.south, t.west + 360, t.north, 180.0)]


def tiles(county: County, max_side: float = 0.75) -> list[BBox]:
    """The county's bounding box, or an equal grid of tiles (each side <=
    max_side degrees) when it is bigger. Tiles that miss the county are dropped."""
    b = county.bbox
    h, w = b.north - b.south, b.east - b.west
    rows = max(1, math.ceil(h / max_side - 1e-9))
    cols = max(1, math.ceil(w / max_side - 1e-9))
    grid = [b] if rows == cols == 1 else b.grid(rows, cols)
    keep = [t for t in grid if len(grid) == 1 or _tile_touches(county, t)] or [b]
    if county.state == "AK":
        keep = [x for t in keep for x in _fix_antimeridian(t)]
    return keep
