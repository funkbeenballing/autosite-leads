"""OpenStreetMap lead source, through the free Overpass API.

No key, no billing. One query returns every matching business in the area,
so there is no paging or grid. Coverage is the catch: small shops are often
missing from OSM, and a shop with no `website` tag may still have a site.
OSM leads with no website are marked "unverified" so someone checks them.

Data is (c) OpenStreetMap contributors, ODbL. Credit it wherever leads from
it are shown publicly.
Usage policy: https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from autosite import net
from autosite.places import BBox

OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
USER_AGENT = "autosite-lead-finder/0.1 (+https://github.com/funkbeenballing/autosite-leads)"

Transport = Callable[[str], dict]


MSG_UNREACHABLE = "Can't reach OpenStreetMap. Check your internet connection."
MSG_BUSY = "OpenStreetMap's free server is busy right now. Wait a minute and try again."
MSG_SLOW = "OpenStreetMap took too long to answer. Try again in a minute."
MSG_PARTIAL = ("OpenStreetMap only gave a partial answer, so the results would be "
               "incomplete. Wait a minute and try again.")
MSG_CERT = ("Your computer couldn't verify OpenStreetMap's security certificate. Run: "
            ".venv\\Scripts\\python -m pip install --upgrade certifi  then try again.")
MSG_BROKEN = "OpenStreetMap's servers are having problems right now. Try again later."
MSG_OTHER = "OpenStreetMap didn't give a usable answer. Try again in a minute."

QUERY_TIMEOUT = 180      # seconds the Overpass server may spend on a query
CLIENT_TIMEOUT = 120.0   # seconds we wait per mirror
BUSY_RETRY_WAIT = 5.0    # seconds before retrying the main server once after 'busy'


class OSMError(RuntimeError):
    """A failure with a plain-English message; technical text is in `.detail`."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.detail = detail


def remark_error(data) -> str | None:
    """Overpass answers 200 with a "remark" when it ran out of time or memory;
    the elements are then incomplete. Returns the remark if it reports an error."""
    remark = data.get("remark") if isinstance(data, dict) else None
    if isinstance(remark, str) and "error" in remark.lower():
        return remark
    return None


def remark_kind(remark: str) -> str:
    low = remark.lower()
    busy = any(w in low for w in ("timed out", "timeout", "out of memory", "too busy",
                                  "rate_limit"))
    return "busy" if busy else "partial"


class BadBody(ValueError):
    """The server answered 200 but the body wasn't Overpass JSON (an error page)."""


def _is_cert_error(exc: BaseException) -> bool:
    return isinstance(exc, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(exc)


def classify_failure(exc: BaseException) -> tuple[str, str]:
    """-> (kind, technical detail).
    kind: cert | broken | unreachable | busy | slow | other."""
    detail = f"{type(exc).__name__}: {exc}"
    if _is_cert_error(exc) or (isinstance(exc, urllib.error.URLError)
                               and _is_cert_error(exc.reason)):
        return "cert", detail
    if isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError, BadBody)) \
            or (isinstance(exc, ValueError) and "runtime error" in str(exc)):
        return "broken", detail
    if isinstance(exc, urllib.error.HTTPError):
        return ("busy" if exc.code in (429, 502, 503, 504) else "other"), f"HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, BaseException):
        return classify_failure(exc.reason)[0], detail
    if isinstance(exc, TimeoutError):
        return "slow", detail
    if isinstance(exc, (socket.gaierror, ConnectionError, urllib.error.URLError)):
        return "unreachable", detail
    if isinstance(exc, (ValueError, http.client.HTTPException)):
        return "other", detail
    if isinstance(exc, OSError):
        return "unreachable", detail
    return "other", detail


def friendly_message(kinds: list[str]) -> str:
    """One plain-English sentence for the mix of failures seen."""
    for kind, msg in (("cert", MSG_CERT), ("busy", MSG_BUSY), ("partial", MSG_PARTIAL),
                      ("slow", MSG_SLOW), ("broken", MSG_BROKEN)):
        if kind in kinds:
            return msg
    if kinds and all(k == "unreachable" for k in kinds):
        return MSG_UNREACHABLE
    return MSG_OTHER


def _fetch(url: str, data: bytes, timeout: float) -> dict:
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"User-Agent": USER_AGENT})
    with net.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    try:
        body = json.loads(raw)
    except ValueError as e:
        snippet = " ".join(raw.split())[:200]
        raise BadBody(f"answer was not JSON ({e}): {snippet}") from e
    if not isinstance(body, dict):
        raise ValueError("unexpected answer")
    return body


def http_transport(timeout: float = CLIENT_TIMEOUT, sleep: Callable[[float], None] | None = None,
                   busy_wait: float = BUSY_RETRY_WAIT) -> Transport:
    def send(query: str) -> dict:
        nap = sleep or time.sleep   # looked up per call so tests can patch it
        data = urllib.parse.urlencode({"data": query}).encode("utf-8")
        kinds: list[str] = []
        details: list[str] = []
        for i, url in enumerate(OVERPASS_URLS):
            retried = False
            while True:
                try:
                    body = _fetch(url, data, timeout)
                except (OSError, http.client.HTTPException, ValueError) as e:
                    kind, detail = classify_failure(e)
                    if (kind == "busy" and i == 0 and not retried
                            and isinstance(e, urllib.error.HTTPError)):
                        retried = True      # the main server is often only briefly busy
                        nap(busy_wait)
                        continue
                    kinds.append(kind)
                    details.append(f"{url}: {detail}")
                    break  # busy or down: try the next public instance
                remark = remark_error(body)
                if remark:
                    kinds.append(remark_kind(remark))
                    details.append(f"{url}: remark: {remark}")
                    break
                return body
        raise OSMError(friendly_message(kinds), "; ".join(details))
    return send


def build_query(tags: list[str], bbox: BBox, timeout: int = QUERY_TIMEOUT) -> str:
    box = f"({bbox.south},{bbox.west},{bbox.north},{bbox.east})"
    parts = "".join(f"nwr{t}{box};" for t in tags)
    return f"[out:json][timeout:{timeout}];({parts});out center tags;"


def _first(tags: dict, *keys: str) -> str | None:
    for k in keys:
        v = (tags.get(k) or "").strip()
        if v:
            return v.split(";")[0].strip()
    return None


def _address(tags: dict) -> str | None:
    street = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
    city = tags.get("addr:city")
    state = tags.get("addr:state")
    zip_ = tags.get("addr:postcode")
    tail = " ".join(x for x in (state, zip_) if x)
    parts = [p for p in (street, city, tail) if p]
    return ", ".join(parts) or None


def parse_element(el: dict, category: str, city: str = "") -> dict | None:
    tags = el.get("tags") or {}
    name = (tags.get("name") or "").strip()
    if not name:
        return None
    osm_type, osm_id = el["type"], el["id"]
    address = _address(tags)
    # Anything tagged as gone or disused is treated as closed.
    closed = any(k.startswith(("disused:", "abandoned:", "was:")) for k in tags) \
        or tags.get("opening_hours") == "closed"
    return {
        "place_id": f"osm:{osm_type}/{osm_id}",
        "name": name,
        "phone": _first(tags, "phone", "contact:phone"),
        "address": address,
        "category": category,
        "town": (tags.get("addr:city") or "").strip() or None,
        "rating": None,
        "review_count": None,
        "website": _first(tags, "website", "contact:website", "url"),
        # A Google Maps search link, the quickest way to check by hand
        # whether the shop really has no website.
        "maps_url": "https://www.google.com/maps/search/?api=1&query="
                    + urllib.parse.quote_plus(f"{name} {address or city}".strip()),
        "osm_url": f"https://www.openstreetmap.org/{osm_type}/{osm_id}",
        "business_status": "CLOSED_PERMANENTLY" if closed else "OPERATIONAL",
        # A brand tag means a chain or franchise branch.
        "brand": _brand(tags),
    }


def _brand(tags: dict) -> str | None:
    brand = _first(tags, "brand")
    if brand:
        return brand
    if (tags.get("brand:wikidata") or "").strip():
        return "chain"
    return None


def search(transport: Transport, tags: list[str], bbox: BBox, category: str,
           city: str = "") -> list[dict]:
    data = transport(build_query(tags, bbox))
    out = []
    for el in data.get("elements", []):
        p = parse_element(el, category, city)
        if p:
            out.append(p)
    return out


_FILTER_PAIR = re.compile(r'\["([^"]+)"="([^"]*)"\]')


def match_filter(tags: dict, flt: str) -> bool:
    """Does an element's tags satisfy one filter like ["shop"="beauty"]["beauty"="nails"]?
    Every pair must match. A filter with no readable pair never matches."""
    pairs = _FILTER_PAIR.findall(flt)
    return bool(pairs) and all((tags or {}).get(k) == v for k, v in pairs)


def _latlon(el: dict) -> tuple[float, float] | None:
    if "lat" in el and "lon" in el:
        return el["lat"], el["lon"]
    c = el.get("center") or {}
    if "lat" in c and "lon" in c:
        return c["lat"], c["lon"]
    return None


def search_multi(transport: Transport, niche_filters: dict[str, list[str]], bbox: BBox,
                 labels: dict[str, str], city: str = "") -> list[tuple[str, dict, float, float]]:
    """ONE Overpass query for several business types: the union of every
    type's filters. Each element goes to the first type (in the order given)
    whose filter matches it. -> [(niche_key, place, lat, lon)]; elements with
    no name or no position are dropped."""
    tags: list[str] = []
    for flts in niche_filters.values():
        for f in flts:
            if f not in tags:
                tags.append(f)
    data = transport(build_query(tags, bbox))
    out = []
    for el in data.get("elements", []):
        etags = el.get("tags") or {}
        key = next((k for k, flts in niche_filters.items()
                    if any(match_filter(etags, f) for f in flts)), None)
        if key is None and len(niche_filters) == 1:
            key = next(iter(niche_filters))     # e.g. a disused place Overpass returned
        if key is None:
            continue
        pos = _latlon(el)
        place = parse_element(el, labels.get(key) or key, city)
        if place and pos:
            out.append((key, place, pos[0], pos[1]))
    return out
