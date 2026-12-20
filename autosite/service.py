"""One search from start to finish, shared by the web app and the CLI.

parsed query -> city bounding box -> OpenStreetMap or Google Places ->
qualify -> summary. A caller that tracks runs (the web app) creates
the `runs` row with db.create_run, passes its id here and calls
db.finish_run itself. Without a run_id, run_search records and finishes its
own run.
"""

from __future__ import annotations

import sqlite3
from typing import Callable

from autosite import db, geocode, osm, presets
from autosite.finder import Budget, find, find_osm
from autosite.nlq import ParsedQuery
from autosite.places import http_transport as places_http_transport
from autosite.qualify import qualify_all

GOOGLE_MAX_REQUESTS = 60   # per search from the app; daily/monthly caps still apply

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


def run_search(conn: sqlite3.Connection, settings, parsed: ParsedQuery, *,
               run_id: int | None = None, osm_transport=None, places_transport=None,
               geo_transport=None, log: Callable[[str], None] = lambda m: None) -> dict:
    """Run one search. Raises ValueError, GeocodeError or OSMError with a
    plain-English message when it can't."""
    niche = (parsed.niche or "").strip()
    if not niche:
        raise ValueError("Tell me what kind of business to look for, "
                         "e.g. \"restaurants\" or \"plumbers\".")
    if not (parsed.city or "").strip():
        raise ValueError("Tell me which city to search, e.g. \"Chicago, IL\".")
    if niche.lower() in presets.NICHES:
        niche = niche.lower()
    elif parsed.niche_known:
        niche = presets.match_niche(niche) or niche
    cfg = presets.niche_config(niche)
    source = pick_source(settings, parsed.source)
    if source == "osm" and not cfg.get("osm"):
        fix = ("choose Google as the source." if getattr(settings, "api_key", "") else
               "add a Google Places key (GOOGLE_PLACES_API_KEY) to .env and search with Google.")
        raise ValueError(f"OpenStreetMap has no reliable tag for \"{cfg.get('label') or niche}\", "
                         f"so a free search can't find them. To search it, {fix}")

    own_run = run_id is None
    if own_run:
        # Called without a run (the CLI): record one so History shows it and
        # the counts below cover exactly the leads this search touched.
        run_id = db.create_run(conn, query=parsed.raw or f"{niche} in {parsed.city}",
                               niche=niche, city=parsed.city, source=source,
                               website=parsed.website, require_phone=parsed.require_phone)
    try:
        summary = _search(conn, settings, parsed, niche, cfg, source, run_id, osm_transport,
                          places_transport, geo_transport, log)
    except Exception as e:
        if own_run:
            db.finish_run(conn, run_id, status="error", message=str(e))
        raise
    if own_run:
        db.finish_run(conn, run_id, summary=summary, found=summary["found"],
                      new=summary["new"], qualified=summary["qualified"],
                      city=summary["area"], message=summary["note"] or None)
    return summary


def _search(conn, settings, parsed, niche, cfg, source, run_id, osm_transport,
            places_transport, geo_transport, log) -> dict:
    log(f"Looking up {parsed.city}...")
    area = geocode.resolve_area(conn, parsed.city, transport=geo_transport,
                                overpass=osm_transport)
    b = area.bbox
    log(f"Area: {area.display} ({b.south:.3f},{b.west:.3f} to {b.north:.3f},{b.east:.3f}, "
        f"from {area.source}).")

    note = ""
    if source == "osm":
        log(f"Searching OpenStreetMap for {cfg.get('label') or niche}...")
        result = find_osm(conn, osm_transport or osm.http_transport(), niche=niche,
                          city=area.display, bbox=b, run_id=run_id, log=log)
        note = OSM_NOTE
    else:
        log(f"Searching Google Places for {cfg.get('label') or niche} "
            f"(at most {GOOGLE_MAX_REQUESTS} billable requests)...")
        budget = Budget(conn, max_requests=GOOGLE_MAX_REQUESTS,
                        daily_limit=settings.daily_limit, monthly_limit=settings.monthly_limit)
        result = find(conn, places_transport or places_http_transport(settings.api_key),
                      niche=niche, city=area.display, budget=budget, bbox=b, run_id=run_id,
                      log=log)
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
        "area": area.display,
        "area_source": area.source,
        "niche": niche,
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
