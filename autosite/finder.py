"""T2: find businesses in a niche and city and save them as leads.

Strategy: tile the city's bounding box into grid cells and run one Text Search
per cell, restricted to that cell. If a cell comes back saturated (60 results,
the API ceiling), split it into four and search those too. Every page is
checked against the local budget before it is requested.
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

from autosite import db, osm
from autosite.places import SKU, BBox, Transport, search_text
from autosite.presets import DEFAULT_GRID, area_bbox, niche_config

MIN_CELL_DEG = 0.01  # about 1 km; never split below this


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    """Caps billable requests: per run, per UTC day and per calendar month."""
    conn: sqlite3.Connection
    max_requests: int
    daily_limit: int
    monthly_limit: int
    used: int = 0

    def remaining(self) -> int:
        now = datetime.now(timezone.utc)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month_start = day_start.replace(day=1)
        today = db.api_calls_since(self.conn, day_start.isoformat())
        month = db.api_calls_since(self.conn, month_start.isoformat())
        return min(self.max_requests - self.used,
                   self.daily_limit - today,
                   self.monthly_limit - month)

    def check(self) -> None:
        if self.remaining() <= 0:
            raise BudgetExceeded(
                f"request cap reached (run {self.used}/{self.max_requests}, "
                f"daily limit {self.daily_limit}, monthly limit {self.monthly_limit})"
            )


@dataclass
class FindResult:
    requests: int = 0
    seen: int = 0
    inserted: int = 0
    updated: int = 0
    duplicates: int = 0
    skipped_closed: int = 0
    cells_searched: int = 0
    cells_skipped: int = 0
    cells_split: int = 0
    stopped_early: str | None = None
    saturated_cells: list[str] = field(default_factory=list)
    failed_areas: list[str] = field(default_factory=list)


_STATE_ZIP = re.compile(r"^[A-Z]{2}(?:\s+\d{5}(?:-\d{4})?)?$")


def town_from_address(address: str | None) -> str | None:
    """The town in a Google formattedAddress: "123 Main St, Evanston, IL 60201, USA"
    -> "Evanston". None when the address doesn't have that shape."""
    parts = [p.strip() for p in (address or "").split(",") if p.strip()]
    if parts and parts[-1].upper() in ("USA", "US", "UNITED STATES"):
        parts.pop()
    if len(parts) < 2 or not _STATE_ZIP.match(parts[-1]):
        return None
    town = parts[-2]
    if len(parts) == 2 and any(ch.isdigit() for ch in town):
        return None  # "123 Main St, IL 60201": no town given
    return town if town and not town[0].isdigit() else None


def find(
    conn: sqlite3.Connection,
    transport: Transport,
    *,
    niche: str,
    city: str,
    budget: Budget,
    grid: tuple[int, int] | None = None,
    fresh_days: int = 7,
    log: Callable[[str], None] = lambda _m: None,
    bbox: BBox | None = None,
    run_id: int | None = None,
) -> FindResult:
    """Grid search one niche in one city. `bbox` (e.g. from geocode) is used
    instead of the preset area when given; `run_id` is stored on every lead
    the run touches."""
    cfg = niche_config(niche)
    query_base = f"{cfg['query']} in {city}"
    bbox = bbox or area_bbox(city)
    result = FindResult()
    fresh_since = prune_cutoff(fresh_days) if fresh_days > 0 else None

    def before_request() -> None:
        budget.check()
        db.record_api_call(conn, SKU, query_base)
        budget.used += 1
        result.requests += 1

    def save(places: list[dict], query_label: str) -> None:
        for p in places:
            result.seen += 1
            if p.get("business_status") == "CLOSED_PERMANENTLY" or not p["name"]:
                result.skipped_closed += 1
                continue
            outcome = db.upsert_lead(conn, {
                **p, "niche": niche, "source_query": query_label, "area": city,
                "city": town_from_address(p.get("address")) or city, "last_run_id": run_id})
            if outcome == "inserted":
                result.inserted += 1
            elif outcome == "updated":
                result.updated += 1
            else:
                result.duplicates += 1
        conn.commit()

    try:
        if bbox is None:
            log(f"No preset area for {city!r}; running one plain query (max 60 results).")
            places, saturated = search_text(
                transport, query_base, included_type=cfg["type"],
                before_request=before_request,
                on_page=lambda batch: save(batch, query_base))
            result.cells_searched = 1
            if saturated:
                result.saturated_cells.append(city)
            return result

        rows, cols = grid or DEFAULT_GRID
        queue: deque[BBox] = deque(bbox.grid(rows, cols))
        while queue:
            cell = queue.popleft()
            done = fresh_since and db.recent_search(conn, query_base, cell.label(), fresh_since)
            if done:
                # Searched recently (an earlier run); reuse it, but still
                # descend into its sub-cells if it was saturated.
                result.cells_skipped += 1
                if run_id is not None:
                    # Its leads are already saved: they still belong to this run.
                    db.add_leads_to_run(conn, run_id, f"{query_base} [{cell.label()}]")
                if done["saturated"] and (cell.north - cell.south) / 2 >= MIN_CELL_DEG:
                    queue.extend(cell.split())
                continue
            label = f"{query_base} [{cell.label()}]"
            places, saturated = search_text(
                transport, query_base, bbox=cell, included_type=cfg["type"],
                before_request=before_request,
                on_page=lambda batch, label=label: save(batch, label))
            result.cells_searched += 1
            db.record_search(conn, query_base, cell.label(), len(places), saturated)
            log(f"cell {cell.label()}: {len(places)} results"
                f"{' (saturated, splitting)' if saturated else ''}")
            if saturated:
                if (cell.north - cell.south) / 2 >= MIN_CELL_DEG:
                    queue.extend(cell.split())
                    result.cells_split += 1
                else:
                    result.saturated_cells.append(cell.label())
    except BudgetExceeded as e:
        result.stopped_early = str(e)
        log(f"Stopped: {e}")
    return result


def prune_cutoff(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()


def find_osm(
    conn: sqlite3.Connection,
    transport: osm.Transport,
    *,
    niche: str,
    city: str,
    log: Callable[[str], None] = lambda _m: None,
    bbox: BBox | None = None,
    run_id: int | None = None,
) -> FindResult:
    """Find leads in OpenStreetMap. Free, one request per run. `bbox` and
    `run_id` work as in find()."""
    cfg = niche_config(niche)
    if not cfg.get("osm"):
        raise ValueError(f"OpenStreetMap has no reliable tag for {niche!r}; "
                         "use --source google for this niche.")
    bbox = bbox or area_bbox(city)
    if bbox is None:
        raise ValueError(f"No preset area for {city!r}. Add its bounding box to "
                         "autosite/presets.py AREAS.")
    query_label = f"osm {' '.join(cfg['osm'])} in {city}"
    places = osm.search(transport, cfg["osm"], bbox, cfg.get("label") or niche, city)
    result = FindResult(requests=1, cells_searched=1)
    for p in places:
        result.seen += 1
        if p["business_status"] == "CLOSED_PERMANENTLY":
            result.skipped_closed += 1
            continue
        outcome = db.upsert_lead(conn, {**p, "niche": niche, "source": "osm",
                                        "source_query": query_label, "area": city,
                                        "city": p.get("town") or city, "last_run_id": run_id})
        if outcome == "inserted":
            result.inserted += 1
        elif outcome == "updated":
            result.updated += 1
        else:
            result.duplicates += 1
    conn.commit()
    log(f"OpenStreetMap returned {len(places)} named places.")
    return result


OSM_PAUSE = 2.0        # seconds between Overpass queries (fair use)
OSM_RETRY_WAIT = 20.0  # seconds before retrying a failed query once


def find_osm_areas(
    conn: sqlite3.Connection,
    transport: osm.Transport,
    *,
    niches: list[str],
    areas: list,
    run_id: int | None = None,
    log: Callable[[str], None] = lambda _m: None,
    progress: Callable[[dict], None] = lambda _p: None,
    pause: float | None = None,
    sleep: Callable[[float], None] | None = None,
    retry_wait: float | None = None,
) -> FindResult:
    """OpenStreetMap search for several business types over several areas.

    `areas` is a list of (label, bbox, county_or_None). One Overpass query per
    area covers every type. Queries run one after another with a pause between
    them. A failed query is retried once after a wait; if it fails again its
    label goes to result.failed_areas and the search carries on. If every area
    failed, the last OSMError is raised. When a county is given, places outside
    its boundary (the bbox is only a rectangle) are dropped.
    """
    from autosite import counties as cmod
    # Defaults are looked up per call so tests can shrink them.
    pause = OSM_PAUSE if pause is None else pause
    retry_wait = OSM_RETRY_WAIT if retry_wait is None else retry_wait
    sleep = sleep or time.sleep
    filters, labels = {}, {}
    for n in niches:
        cfg = niche_config(n)
        if not cfg.get("osm"):
            raise ValueError(f"OpenStreetMap has no reliable tag for {n!r}; "
                             "use Google for this type.")
        filters[n] = cfg["osm"]
        labels[n] = cfg.get("label") or n
    result = FindResult()
    total = len(areas)
    last_error: osm.OSMError | None = None
    ok = 0
    seen_ids: set[str] = set()   # tiles and county edges overlap; count each place once
    for i, (label, bbox, county) in enumerate(areas, start=1):
        if i > 1:
            sleep(pause)
        progress({"done": i - 1, "total": total, "current": label, "found": result.seen})
        places = None
        for attempt in (1, 2):
            try:
                places = osm.search_multi(transport, filters, bbox, labels, label)
                break
            except osm.OSMError as e:
                last_error = e
                if attempt == 1:
                    log(f"{label}: OpenStreetMap didn't answer. Waiting {int(retry_wait)} "
                        "seconds, then trying once more...")
                    sleep(retry_wait)
        result.requests += 1
        result.cells_searched += 1
        if places is None:
            result.failed_areas.append(label)
            log(f"{label}: skipped (OpenStreetMap kept failing).")
            progress({"done": i, "total": total, "current": label, "found": result.seen,
                      "failed": list(result.failed_areas)})
            continue
        ok += 1
        kept = 0
        for key, p, lat, lon in places:
            if county is not None and not cmod.contains(county, lat, lon):
                continue
            if p["place_id"] in seen_ids:
                continue
            seen_ids.add(p["place_id"])
            kept += 1
            result.seen += 1
            if p["business_status"] == "CLOSED_PERMANENTLY":
                result.skipped_closed += 1
                continue
            outcome = db.upsert_lead(conn, {
                **p, "niche": key, "source": "osm", "category": labels[key],
                "source_query": f"osm {' '.join(filters[key])} in {label}", "area": label,
                "city": p.get("town") or label, "last_run_id": run_id})
            if outcome == "inserted":
                result.inserted += 1
            elif outcome == "updated":
                result.updated += 1
            else:
                result.duplicates += 1
        conn.commit()
        log(f"{label}: {kept} named places.")
        progress({"done": i, "total": total, "current": label, "found": result.seen,
                  "failed": list(result.failed_areas)})
    if total and ok == 0 and last_error is not None:
        raise last_error
    return result
