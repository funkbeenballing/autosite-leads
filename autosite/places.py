"""Minimal client for Google Places API (New) Text Search.

Docs: https://developers.google.com/maps/documentation/places/web-service/text-search
Every page requested here is one billable "Text Search Enterprise" event,
because the field mask includes websiteUri, phone and rating.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Protocol

from autosite import net

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
SKU = "text_search_enterprise"
PAGE_SIZE = 20          # API maximum per page
MAX_PAGES = 3           # API returns at most 60 results per query

FIELD_MASK = ",".join([
    "places.id",
    "places.displayName",
    "places.formattedAddress",
    "places.nationalPhoneNumber",
    "places.websiteUri",
    "places.rating",
    "places.userRatingCount",
    "places.primaryType",
    "places.primaryTypeDisplayName",
    "places.businessStatus",
    "places.googleMapsUri",
    "nextPageToken",
])


class PlacesError(RuntimeError):
    pass


class Transport(Protocol):
    def __call__(self, body: dict) -> dict: ...


@dataclass(frozen=True)
class BBox:
    south: float
    west: float
    north: float
    east: float

    def split(self) -> list["BBox"]:
        """Quarter the box (used when a cell hits the 60-result ceiling)."""
        mid_lat = (self.south + self.north) / 2
        mid_lng = (self.west + self.east) / 2
        return [
            BBox(self.south, self.west, mid_lat, mid_lng),
            BBox(self.south, mid_lng, mid_lat, self.east),
            BBox(mid_lat, self.west, self.north, mid_lng),
            BBox(mid_lat, mid_lng, self.north, self.east),
        ]

    def grid(self, rows: int, cols: int) -> list["BBox"]:
        dlat = (self.north - self.south) / rows
        dlng = (self.east - self.west) / cols
        return [
            BBox(self.south + r * dlat, self.west + c * dlng,
                 self.south + (r + 1) * dlat, self.west + (c + 1) * dlng)
            for r in range(rows) for c in range(cols)
        ]

    def to_restriction(self) -> dict:
        return {"rectangle": {
            "low": {"latitude": round(self.south, 6), "longitude": round(self.west, 6)},
            "high": {"latitude": round(self.north, 6), "longitude": round(self.east, 6)},
        }}

    def label(self) -> str:
        return f"{self.south:.3f},{self.west:.3f}..{self.north:.3f},{self.east:.3f}"


def http_transport(api_key: str, timeout: float = 30.0) -> Transport:
    def send(body: dict) -> dict:
        req = urllib.request.Request(
            SEARCH_URL,
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
        )
        try:
            with net.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:500]
            raise PlacesError(f"Places API HTTP {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise PlacesError(f"Places API unreachable: {e.reason}") from e
    return send


def parse_place(p: dict) -> dict:
    return {
        "place_id": p["id"],
        "name": (p.get("displayName") or {}).get("text", "").strip(),
        "phone": p.get("nationalPhoneNumber"),
        "address": p.get("formattedAddress"),
        "category": (p.get("primaryTypeDisplayName") or {}).get("text")
                    or p.get("primaryType"),
        "rating": p.get("rating"),
        "review_count": p.get("userRatingCount"),
        "website": p.get("websiteUri"),
        "maps_url": p.get("googleMapsUri"),
        "business_status": p.get("businessStatus"),
    }


def search_text(
    transport: Transport,
    query: str,
    *,
    bbox: BBox | None = None,
    included_type: str | None = None,
    before_request: Callable[[], None] | None = None,
    on_page: Callable[[list[dict]], None] | None = None,
    max_pages: int = MAX_PAGES,
) -> tuple[list[dict], bool]:
    """Run one Text Search, following page tokens.

    Returns (places, saturated). saturated is True when every page came back
    full, meaning there are probably more results than the API will return
    for this query and the area should be split.
    before_request is called before each billable request; it may raise to
    stop (that is how the budget cap works). on_page receives each page's
    places as soon as it arrives, so nothing paid for is lost if a later
    page is stopped.
    """
    body: dict = {"textQuery": query, "pageSize": PAGE_SIZE}
    if bbox:
        body["locationRestriction"] = bbox.to_restriction()
    if included_type:
        body["includedType"] = included_type
        body["strictTypeFiltering"] = True

    results: list[dict] = []
    pages = 0
    saturated = False
    while pages < max_pages:
        if before_request:
            before_request()
        data = transport(body)
        pages += 1
        batch = data.get("places", [])
        parsed = [parse_place(p) for p in batch]
        results.extend(parsed)
        if on_page:
            on_page(parsed)
        token = data.get("nextPageToken")
        if not token or len(batch) < PAGE_SIZE:
            break
        if pages == max_pages:
            saturated = True
            break
        body = {**body, "pageToken": token}
    return results, saturated
