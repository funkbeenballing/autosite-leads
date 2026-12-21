"""One search from start to finish, shared by the web app and the CLI.

parsed query -> city bounding box -> OpenStreetMap or Google Places ->
qualify -> summary. A caller that tracks runs (the web app) creates
the `runs` row with db.create_run, passes its id here and calls
db.finish_run itself. Without a run_id, run_search records and finishes its
own run.
"""

from __future__ import annotations

import sqlite3
from dataclasses import fields as dc_fields
from typing import Callable

from autosite import counties as counties_mod
from autosite import db, geocode, osm, presets
from autosite.finder import Budget, FindResult, find, find_osm_areas
from autosite.nlq import ParsedQuery
from autosite.places import http_transport as places_http_transport
from autosite.qualify import qualify_all

GOOGLE_MAX_REQUESTS = 60   # per search from the app; daily/monthly caps still apply
MAX_NICHES = 12            # business types in one search
MAX_REGION_COUNTIES = counties_mod.MAX_REGION_COUNTIES   # counties in one search or region
MAX_QUERIES = 60           # OpenStreetMap queries (county tiles) in one search
OSM_SECONDS_LOW, OSM_SECONDS_HIGH = 4, 20    # per Overpass query, rough
PLAN_PAUSE = 2                               # seconds between queries, for the estimate

OSM_NOTE = ("OpenStreetMap leads with no website are unverified: OSM often just lacks "
            "the tag. Check each one with its Maps link before reaching out.")


def pick_source(settings, requested: str) -> str:
    """'auto' means Google when a Places key is set, else OpenStreetMap."""
    requested = (requested or "auto").lower()
    has_key = bool(getattr(settings, "api_key", ""))
    if requested == "google":
        if not has_key:
            raise ValueError("Google Places needs an API key. Add GOOGLE_PLACES_API_KEY to "
                             "the .env file, or search with OpenStreetMap (free).")
        return "google"
    if requested == "osm":
        return "osm"
    if requested != "auto":
        raise ValueError(f"Unknown source {requested!r}; use auto, osm or google.")
    return "google" if has_key else "osm"

def _canon_niches(parsed: ParsedQuery) -> list[str]:
    raw = list(parsed.niches or ([parsed.niche] if parsed.niche else []))
    out: list[str] = []
    for n in raw:
        n = (n or "").strip()
        if not n:
            continue
        if n.lower() in presets.NICHES:
            n = n.lower()
        elif parsed.niche_known:
            n = presets.match_niche(n) or n
        if n not in out:
            out.append(n)
    if not out:
        raise ValueError("Tell me what kind of business to look for, "
                         "e.g. \"restaurants\" or \"plumbers\".")
    if len(out) > MAX_NICHES:
        raise ValueError(f"Pick at most {MAX_NICHES} business types (you picked {len(out)}).")
    return out


def _check_osm(settings, niches: list[str], source: str) -> None:
    if source != "osm":
        return
    for niche in niches:
        cfg = presets.niche_config(niche)
        if not cfg.get("osm"):
            fix = ("choose Google as the source." if getattr(settings, "api_key", "") else
                   "add a Google Places key (GOOGLE_PLACES_API_KEY) to .env and search with Google.")
            raise ValueError(f"OpenStreetMap has no reliable tag for "
                             f"\"{cfg.get('label') or niche}\", so a free search can't find "
                             f"them. To search it, {fix}")


def _county_areas(fips: list[str], source: str) -> list[tuple]:
    """(label, bbox, county) per query. OpenStreetMap queries are tiled so a big
    county doesn't time out; Google's own grid handles size, so one per county."""
    codes = counties_mod.normalize_fips(fips, maximum=MAX_REGION_COUNTIES)
    areas: list[tuple] = []
    for code in codes:
        c = counties_mod.get(code)
        if source != "osm":
            areas.append((c.display, c.bbox, c))
            continue
        tiles = counties_mod.tiles(c)
        for k, t in enumerate(tiles, start=1):
            label = c.display if len(tiles) == 1 else f"{c.display} (part {k} of {len(tiles)})"
            areas.append((label, t, c))
        if len(areas) > MAX_QUERIES:
            break
    if source == "osm" and len(areas) > MAX_QUERIES:
        raise ValueError(f"That would take {len(areas)} map searches and the most is "
                         f"{MAX_QUERIES}. Pick fewer or smaller counties.")
    return areas


def area_name(parsed: ParsedQuery, city: str | None = None) -> str:
    """How a search's area reads in History: the region's name, the one county
    or city, or "Milwaukee County, WI + 3 more"."""
    if parsed.counties:
        if parsed.region_name:
            return parsed.region_name
        names = [counties_mod.get(c).display for c in parsed.counties if counties_mod.get(c)]
        if names:
            return names[0] if len(names) == 1 else f"{names[0]} + {len(names) - 1} more"
    return city or parsed.city or ""


def _area_label(parsed: ParsedQuery, areas: list[tuple], counties: list[str]) -> str:
    return area_name(parsed, areas[0][0]) if not counties else area_name(parsed)


def plan_search(parsed: ParsedQuery, settings=None) -> dict:
    """What a search would do, with no network: how many queries and about how
    long. Raises the same ValueErrors as run_search for input that can't work."""
    niches = _canon_niches(parsed)
    counties = counties_mod.normalize_fips(parsed.counties or [], maximum=MAX_REGION_COUNTIES)
    if not counties and not (parsed.city or "").strip():
        raise ValueError("Tell me which city to search, e.g. \"Chicago, IL\", "
                         "or pick counties on the map.")
    source = pick_source(settings, parsed.source) if settings is not None else (
        "google" if (parsed.source or "").lower() == "google" else "osm")
    _check_osm(settings, niches, source)
    if counties:
        areas = _county_areas(counties, source)
        labels = [a[0] for a in areas]
    else:
        labels = [parsed.city.strip()]
    n_areas = len(labels)
    if source == "osm":
        queries = n_areas
        low = queries * OSM_SECONDS_LOW + max(0, queries - 1) * PLAN_PAUSE
        high = queries * OSM_SECONDS_HIGH + max(0, queries - 1) * PLAN_PAUSE
    else:
        queries = len(niches) * n_areas
        low, high = queries * 2, queries * 8     # "up to": each is one or more pages
    return {"queries": queries, "areas": labels, "niches": niches,
            "est_seconds_low": int(low), "est_seconds_high": int(high), "source": source,
            "area_count": n_areas, "max_google_requests": GOOGLE_MAX_REQUESTS}


def _merge(total: FindResult, part: FindResult) -> None:
    for f in dc_fields(FindResult):
        a, b = getattr(total, f.name), getattr(part, f.name)
        if isinstance(a, int):
            setattr(total, f.name, a + b)
        elif isinstance(a, list):
            a.extend(b)
        elif f.name == "stopped_early" and b:
            total.stopped_early = b


def run_search(conn: sqlite3.Connection, settings, parsed: ParsedQuery, *,
               run_id: int | None = None, osm_transport=None, places_transport=None,
               geo_transport=None, log: Callable[[str], None] = lambda m: None,
               progress: Callable[[dict], None] = lambda p: None,
               osm_pause: float | None = None,
               sleep: Callable[[float], None] | None = None) -> dict:
    """Run one search. Raises ValueError, GeocodeError or OSMError with a
    plain-English message when it can't. `progress` gets {"done", "total",
    "current", "found"} dicts as queries start and finish."""
    niches = _canon_niches(parsed)
    counties = counties_mod.normalize_fips(parsed.counties or [], maximum=MAX_REGION_COUNTIES)
    if not counties and not (parsed.city or "").strip():
        raise ValueError("Tell me which city to search, e.g. \"Chicago, IL\", "
                         "or pick counties on the map.")
    source = pick_source(settings, parsed.source)
    _check_osm(settings, niches, source)
    areas = _county_areas(counties, source) if counties else None
    niche_text = ",".join(niches)

    own_run = run_id is None
    if own_run:
        # Called without a run (the CLI): record one so History shows it and
        # the counts below cover exactly the leads this search touched.
        run_id = db.create_run(
            conn, query=parsed.raw or f"{niche_text} in {parsed.city or 'counties'}",
            niche=niche_text, city=parsed.city or "", source=source,
            website=parsed.website, require_phone=parsed.require_phone)
    try:
        summary = _search(conn, settings, parsed, niches, counties, areas, source, run_id,
                          osm_transport, places_transport, geo_transport, log, progress,
                          osm_pause, sleep)
    except Exception as e:
        if own_run:
            db.finish_run(conn, run_id, status="error", message=str(e))
        raise
    if own_run:
        db.finish_run(conn, run_id, summary=summary, found=summary["found"],
                      new=summary["new"], qualified=summary["qualified"],
                      city=summary["area"], message=summary["note"] or None)
    return summary


def _labels(niches: list[str]) -> str:
    names = [presets.niche_config(n).get("label") or n for n in niches]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _search(conn, settings, parsed, niches, counties, areas, source, run_id, osm_transport,
            places_transport, geo_transport, log, progress, osm_pause, sleep) -> dict:
    area_source = "census"
    if areas is None:
        log(f"Looking up {parsed.city}...")
        area = geocode.resolve_area(conn, parsed.city, transport=geo_transport,
                                    overpass=osm_transport)
        b = area.bbox
        log(f"Area: {area.display} ({b.south:.3f},{b.west:.3f} to {b.north:.3f},{b.east:.3f}, "
            f"from {area.source}).")
        areas = [(area.display, b, None)]
        area_source = area.source
    else:
        log(f"Searching {len(counties)} count{'y' if len(counties) == 1 else 'ies'} "
            f"in {len(areas)} map quer{'y' if len(areas) == 1 else 'ies'}.")
    area_label = _area_label(parsed, areas, counties)

    note = ""
    failed: list[str] = []
    if source == "osm":
        log(f"Searching OpenStreetMap for {_labels(niches)}...")
        result = find_osm_areas(
            conn, osm_transport or osm.http_transport(), niches=niches, areas=areas,
            run_id=run_id, log=log, progress=progress, pause=osm_pause, sleep=sleep)
        queries = len(areas)
        failed = list(result.failed_areas)
        note = OSM_NOTE
        if failed:
            note += (f" These areas were skipped because OpenStreetMap didn't answer: "
                     f"{', '.join(failed)}. Run the search again later to fill them in.")
    else:
        # Google has no polygon filter: the county's bounding box is only a
        # rectangle, so results can spill a little over the county line.
        log(f"Searching Google Places for {_labels(niches)} "
            f"(at most {GOOGLE_MAX_REQUESTS} billable requests)...")
        budget = Budget(conn, max_requests=GOOGLE_MAX_REQUESTS,
                        daily_limit=settings.daily_limit, monthly_limit=settings.monthly_limit)
        transport = places_transport or places_http_transport(settings.api_key)
        result = FindResult()
        total = len(niches) * len(areas)
        done = 0
        for label, bbox, _county in areas:
            for niche in niches:
                progress({"done": done, "total": total, "current": label,
                          "found": result.seen})
                part = find(conn, transport, niche=niche, city=label, budget=budget,
                            bbox=bbox, run_id=run_id, log=log)
                _merge(result, part)
                done += 1
                progress({"done": done, "total": total, "current": label,
                          "found": result.seen})
                if part.stopped_early:
                    break
            if result.stopped_early:
                break
        queries = done
        if result.stopped_early:
            note = (f"Stopped early: {result.stopped_early}. Run the same search again "
                    "later to continue where it left off.")

    log("Checking websites and chains...")
    qualify_all(conn)

    # The filters that show this search's results in the app.
    view = {"run_id": run_id, "website": parsed.website,
            "has_phone": bool(parsed.require_phone)}
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM leads WHERE id IN "
        "(SELECT lead_id FROM run_leads WHERE run_id = ?) GROUP BY status",
        (run_id,)).fetchall()
    counts = {r["status"]: r["n"] for r in rows}
    matching = db.query_leads(conn, {**view, "has_phone": view["has_phone"] or None},
                              limit=1)[1]

    found = result.inserted + result.updated + result.duplicates
    summary = {
        "run_id": run_id,
        "source": source,
        "area": area_label,
        "area_source": area_source,
        "niche": ",".join(niches),
        "niches": list(niches),
        "counties": list(counties),
        "region_name": parsed.region_name,
        "areas": [a[0] for a in areas],
        "queries": queries,
        "failed_areas": failed,
        "found": found,
        "new": result.inserted,
        "updated": result.updated + result.duplicates,
        "skipped_closed": result.skipped_closed,
        "requests": result.requests,
        "qualified": counts.get("qualified", 0),
        "has_website": counts.get("has_website", 0),
        "disqualified": counts.get("disqualified", 0),
        "matching": matching,
        "filters": view,
        "stopped_early": result.stopped_early,
        "note": note,
    }
    log(f"Done: {found} businesses, {summary['qualified']} without a real website.")
    return summary
