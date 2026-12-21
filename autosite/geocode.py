"""Turn any US city name into a bounding box for the finder.

Order: hand-set presets.AREAS, then the local `geocache` table, then the
free Nominatim search API (OpenStreetMap's geocoder; policy: at most one
request a second, a real User-Agent, cache results), then an Overpass
lookup of the city's administrative boundary as a fallback.

Boxes bigger than about 1.5 degrees on a side are rejected: that is a
county or a state, and one Overpass query over it would be too big.
"""

from __future__ import annotations

import http.client
import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from autosite import db, net, osm, presets
from autosite.places import BBox

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
MAX_SIDE_DEG = 1.5      # bigger than this is a county or state, not a city
MIN_SIDE_DEG = 0.02     # pad tiny boxes (villages, point results) to ~2 km

GeoTransport = Callable[[str], object]   # url -> parsed JSON (GET)


class GeocodeError(RuntimeError):
    """Plain-English message; technical text is in `.detail`."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.detail = detail


@dataclass(frozen=True)
class Area:
    key: str          # normalised lowercase, e.g. "chicago, il"
    display: str      # "Chicago, IL"
    bbox: BBox
    source: str       # "preset" | "cache" | "nominatim" | "overpass"

    def to_dict(self) -> dict:
        b = self.bbox
        return {"key": self.key, "display": self.display, "source": self.source,
                "bbox": {"south": b.south, "west": b.west, "north": b.north, "east": b.east}}


_lock = threading.Lock()
_last_call = [0.0]


def http_transport(timeout: float = 20.0, min_interval: float = 1.0) -> GeoTransport:
    """GET a URL and parse JSON, at most one request per `min_interval` s."""
    def get(url: str) -> object:
        with _lock:
            wait = _last_call[0] + min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last_call[0] = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": osm.USER_AGENT,
                                                   "Accept": "application/json"})
        try:
            with net.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (OSError, http.client.HTTPException, ValueError) as e:
            kind, detail = osm.classify_failure(e)
            raise GeocodeError(osm.friendly_message([kind]), f"Nominatim: {detail}") from e
    return get


def normalise(city: str) -> tuple[str, str, str | None]:
    """'  chicago,  illinois ' -> ("chicago, il", "Chicago, IL", "IL")."""
    text = re.sub(r"\s+", " ", (city or "").strip()).strip(" ,.")
    name, state = presets.split_city_state(text)
    name = re.sub(r"\s+", " ", name).strip(" ,")
    if not name:
        name, state = text, None
    display = presets.title_city(name) + (f", {state}" if state else "")
    key = name.lower() + (f", {state.lower()}" if state else "")
    return key, display, state


def _preset(key: str, state: str | None) -> tuple[str, BBox] | None:
    if key in presets.AREAS:
        return key, presets.AREAS[key]
    if state is None:
        hits = [k for k in presets.AREAS if k.split(",")[0].strip() == key]
        if len(hits) == 1:
            return hits[0], presets.AREAS[hits[0]]
    return None


def _check_size(bbox: BBox, display: str) -> BBox:
    lat = bbox.north - bbox.south
    lng = bbox.east - bbox.west
    if lat > MAX_SIDE_DEG or lng > MAX_SIDE_DEG:
        raise GeocodeError(
            f"\"{display}\" covers too big an area ({lat:.1f} x {lng:.1f} degrees); it looks "
            "like a county or a state. Search one city at a time, e.g. \"Chicago, IL\".")
    if lat < MIN_SIDE_DEG or lng < MIN_SIDE_DEG:
        mid_lat, mid_lng = (bbox.north + bbox.south) / 2, (bbox.east + bbox.west) / 2
        half_lat, half_lng = max(lat, MIN_SIDE_DEG) / 2, max(lng, MIN_SIDE_DEG) / 2
        bbox = BBox(mid_lat - half_lat, mid_lng - half_lng, mid_lat + half_lat, mid_lng + half_lng)
    return bbox


def _state_from_text(text: str) -> str | None:
    """Find a state name in a Nominatim display_name like
    "Kansas City, Jackson County, Missouri, United States"."""
    parts = [p.strip().lower() for p in (text or "").split(",")]
    for p in reversed(parts[1:]):
        if p in presets.US_STATES and len(p) > 2:
            return presets.US_STATES[p]
    return None


def nominatim_url(name: str, state: str | None) -> str:
    q = name + (f", {presets.US_STATE_NAMES[state]}" if state else "")
    params = {"q": q, "format": "jsonv2", "limit": "1", "countrycodes": "us",
              "featureType": "city"}
    return NOMINATIM_URL + "?" + urllib.parse.urlencode(params)


def _from_nominatim(data: object) -> tuple[BBox, str | None] | None:
    if not isinstance(data, list) or not data:
        return None
    hit = data[0]
    bb = hit.get("boundingbox") if isinstance(hit, dict) else None
    if not bb or len(bb) != 4:
        return None
    south, north, west, east = (float(x) for x in bb)
    return BBox(south, west, north, east), _state_from_text(hit.get("display_name", ""))


def _ql_str(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def overpass_query(name: str, state: str | None) -> str:
    if state:
        scope = f'area["ISO3166-2"="US-{state}"]->.s;'
    else:
        scope = 'area["ISO3166-1"="US"]["admin_level"="2"]->.s;'
    return (f'[out:json][timeout:60];{scope}'
            f'rel["boundary"="administrative"]["name"="{_ql_str(name)}"]'
            f'["admin_level"~"^(6|7|8|9)$"](area.s);out bb;')


def _from_overpass(data: dict) -> BBox | None:
    best = None
    for el in (data or {}).get("elements", []):
        b = el.get("bounds")
        if not b:
            continue
        level = str((el.get("tags") or {}).get("admin_level", ""))
        rank = {"8": 0, "7": 1, "9": 2, "6": 3}.get(level, 4)
        box = BBox(float(b["minlat"]), float(b["minlon"]), float(b["maxlat"]), float(b["maxlon"]))
        if best is None or rank < best[0]:
            best = (rank, box)
    return best[1] if best else None


def resolve_area(conn: sqlite3.Connection, city: str, transport: GeoTransport | None = None,
                 overpass: osm.Transport | None = None) -> Area:
    """City text ("Austin TX", "chicago, illinois") -> Area. Raises GeocodeError."""
    key, display, state = normalise(city)
    if not key:
        raise GeocodeError("No city given. Add one, e.g. \"Chicago, IL\".")
    name = key.split(",")[0].strip()

    preset = _preset(key, state)
    if preset:
        pkey, bbox = preset
        pname, _, pstate = pkey.partition(",")
        pdisplay = presets.title_city(pname) + (f", {pstate.strip().upper()}" if pstate else "")
        return Area(pkey, pdisplay, bbox, "preset")

    row = db.geocache_get(conn, key)
    if row:
        return Area(key, row["display"], BBox(row["south"], row["west"], row["north"],
                                              row["east"]), "cache")

    problems: list[str] = []
    kinds: list[str] = []
    failures = 0          # lookups that errored (offline?) rather than found nothing
    bbox: BBox | None = None
    source = ""
    get = transport or http_transport()
    try:
        found = _from_nominatim(get(nominatim_url(presets.title_city(name), state)))
        if found:
            bbox, found_state = found
            source = "nominatim"
            if state is None and found_state:
                state = found_state
        else:
            problems.append("Nominatim found nothing")
    except Exception as e:  # a broken transport should still allow the fallback
        failures += 1
        problems.append(f"Nominatim failed: {getattr(e, 'detail', '') or e}")
        kinds.append(osm.classify_failure(e.__cause__ or e)[0]
                     if not isinstance(e, GeocodeError) else _osm_kind(e))

    if bbox is None:
        send = overpass or osm.http_transport()
        try:
            data = send(overpass_query(presets.title_city(name), state))
            remark = osm.remark_error(data)
            if remark:
                raise osm.OSMError(osm.friendly_message([osm.remark_kind(remark)]),
                                   f"remark: {remark}")
            bbox = _from_overpass(data)
            source = "overpass"
            if bbox is None:
                problems.append("Overpass found no boundary")
        except Exception as e:
            failures += 1
            problems.append(f"Overpass failed: {getattr(e, 'detail', '') or e}")
            kinds.append(osm.classify_failure(e)[0] if not isinstance(e, osm.OSMError)
                         else _osm_kind(e))

    if bbox is None and failures == 2:
        if "cert" in kinds:
            msg = osm.MSG_CERT
        elif all(k == "unreachable" for k in kinds):
            msg = "Can't reach the map services. Check your internet connection."
        elif "busy" in kinds or "partial" in kinds:
            msg = "The free map services are busy right now. Wait a minute and try again."
        elif "slow" in kinds:
            msg = "The map services took too long to answer. Try again in a minute."
        elif "broken" in kinds:
            msg = osm.MSG_BROKEN
        else:
            msg = f"I couldn't look up \"{display}\" right now. Try again in a minute."
        raise GeocodeError(msg, "; ".join(problems))
    if bbox is None:
        hint = "" if state else " Adding the state can help, e.g. \"Springfield, IL\"."
        raise GeocodeError(f"I couldn't find the city \"{display}\"." + hint,
                           "; ".join(problems))

    display = presets.title_city(name) + (f", {state}" if state else "")
    bbox = _check_size(bbox, display)
    db.geocache_put(conn, key, display, bbox.south, bbox.west, bbox.north, bbox.east, source)
    full_key = display.lower()
    if full_key != key:
        db.geocache_put(conn, full_key, display, bbox.south, bbox.west, bbox.north, bbox.east,
                        source)
    return Area(key, display, bbox, source)


def _osm_kind(e: osm.OSMError) -> str:
    msg = str(e)
    for kind, text in (("cert", osm.MSG_CERT), ("broken", osm.MSG_BROKEN),
                       ("unreachable", osm.MSG_UNREACHABLE), ("busy", osm.MSG_BUSY),
                       ("partial", osm.MSG_PARTIAL), ("slow", osm.MSG_SLOW)):
        if msg == text:
            return kind
    return "other"
