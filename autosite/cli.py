"""Command line entry point: python -m autosite <command>."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from autosite import db
from autosite.config import Settings
from autosite import osm
from autosite.finder import Budget, find, find_osm, prune_cutoff
from autosite.places import PlacesError, http_transport
from autosite.qualify import qualify_all


def _conn(settings: Settings):
    conn = db.connect(settings.db_path)
    db.init_db(conn)
    return conn


def cmd_init(args, settings: Settings) -> int:
    _conn(settings)
    print(f"Database ready at {settings.db_path}")
    return 0


def _find_multi(args, settings: Settings, niches: list[str]) -> int:
    """Several business types and/or counties or a saved region: one service search."""
    from autosite import counties as counties_mod
    from autosite import nlq, service

    conn = _conn(settings)
    try:
        codes: list[str] = []
        for text in args.county or []:
            c = counties_mod.find(text)
            if c is None:
                print(f"Error: I couldn't find a county called \"{text}\". Write it like "
                      "\"Milwaukee County, WI\".", file=sys.stderr)
                return 2
            codes.append(c.fips)
        parsed = nlq.ParsedQuery(raw="", niche=niches[0], niches=niches, niche_known=True,
                                 source=args.source, website="any")
        if args.region:
            region = next((r for r in db.list_regions(conn)
                           if r["name"].lower() == args.region.strip().lower()), None)
            if region is None:
                print(f"Error: no saved region called \"{args.region}\".", file=sys.stderr)
                return 2
            codes += region["counties"]
            parsed.region_name = region["name"]
        parsed.counties = counties_mod.normalize_fips(codes) if codes else []
        parsed.city = None if parsed.counties else args.city
        if not parsed.counties and not parsed.city:
            print("Error: give --city, --county or --region.", file=sys.stderr)
            return 2

        def progress(p):
            if args.verbose:
                print(f"query {min(p['done'] + 1, p['total'])} of {p['total']}: {p['current']}")
        summary = service.run_search(conn, settings, parsed, progress=progress,
                                     log=print if args.verbose else lambda _m: None)
    except (ValueError, RuntimeError, osm.OSMError, PlacesError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Searched {summary['area']} for {', '.join(summary['niches'])} "
          f"using {summary['source']} ({summary['queries']} queries).")
    print(f"Found {summary['found']} ({summary['new']} new, {summary['updated']} updated): "
          f"{summary['qualified']} without a website.")
    if summary.get("failed_areas"):
        print("Skipped (OpenStreetMap didn't answer): " + ", ".join(summary["failed_areas"]))
    if summary.get("note"):
        print(summary["note"])
    return 0


def cmd_find(args, settings: Settings) -> int:
    niches = [n.strip() for n in args.niche.split(",") if n.strip()]
    if not niches:
        print("Error: --niche needs at least one business type.", file=sys.stderr)
        return 2
    if len(niches) > 1 or args.county or args.region:
        return _find_multi(args, settings, niches)
    if not args.city:
        print("Error: give --city (or --county / --region).", file=sys.stderr)
        return 2
    args.niche = niches[0]
    source = args.source
    if source == "auto":
        source = "google" if settings.api_key else "osm"
    print(f"Source: {'Google Places' if source == 'google' else 'OpenStreetMap (free)'}")
    if source == "osm":
        return _find_osm(args, settings)
    if not settings.api_key:
        print("GOOGLE_PLACES_API_KEY is not set. Copy .env.example to .env and add it.",
              file=sys.stderr)
        return 2
    conn = _conn(settings)
    budget = Budget(conn, max_requests=args.max_requests,
                    daily_limit=settings.daily_limit, monthly_limit=settings.monthly_limit)
    print(f"Budget: up to {budget.remaining()} billable requests this run.")
    grid = tuple(int(x) for x in args.grid.lower().split("x")) if args.grid else None
    try:
        r = find(conn, http_transport(settings.api_key), niche=args.niche, city=args.city,
                 budget=budget, grid=grid,
                 fresh_days=0 if args.refresh else args.fresh_days, log=print if args.verbose else lambda _m: None)
    except PlacesError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Requests: {r.requests}  cells searched: {r.cells_searched}  "
          f"skipped (done recently): {r.cells_skipped}  splits: {r.cells_split}")
    print(f"Results: {r.seen} seen, {r.inserted} new, {r.updated} refreshed, "
          f"{r.duplicates} duplicate phones, {r.skipped_closed} closed or unnamed")
    if r.saturated_cells:
        print(f"Still saturated (may be missing results): {', '.join(r.saturated_cells)}")
    if r.stopped_early:
        print(f"Stopped early: {r.stopped_early}. Run the same command again "
              "tomorrow to continue where it stopped.")
    if not args.no_qualify:
        _print_counts(qualify_all(conn), conn)
    return 0


def _find_osm(args, settings: Settings) -> int:
    conn = _conn(settings)
    try:
        r = find_osm(conn, osm.http_transport(), niche=args.niche, city=args.city,
                     log=print if args.verbose else lambda _m: None)
    except (ValueError, osm.OSMError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Results: {r.seen} seen, {r.inserted} new, {r.updated} refreshed, "
          f"{r.duplicates} duplicate phones, {r.skipped_closed} closed")
    print("Note: OpenStreetMap misses many small shops, and a missing website tag "
          "doesn't prove there is no site. Check each lead's Maps link.")
    if not args.no_qualify:
        _print_counts(qualify_all(conn), conn)
    return 0


def _print_counts(changed: dict[str, int], conn) -> None:
    if changed:
        print("Classified: " + ", ".join(f"{k} {v}" for k, v in sorted(changed.items())))
    print("Leads by status:")
    for status, n in db.status_counts(conn).items():
        print(f"  {status:<14}{n}")


def cmd_qualify(args, settings: Settings) -> int:
    conn = _conn(settings)
    _print_counts(qualify_all(conn, recheck=args.recheck), conn)
    return 0


def cmd_stats(args, settings: Settings) -> int:
    conn = _conn(settings)
    _print_counts({}, conn)
    from datetime import datetime, timezone
    month = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = db.api_calls_since(conn, month.isoformat())
    print(f"Places requests this month: {used} / local cap {settings.monthly_limit}")
    return 0


EXPORT_COLUMNS = ["id", "name", "phone", "address", "category", "rating",
                  "review_count", "website", "status", "status_reason", "maps_url",
                  "source"]


def export_format(out: str, fmt: str | None) -> str:
    """csv or xlsx: --format wins, else the --out extension, else csv."""
    if fmt:
        return fmt
    return "xlsx" if Path(out).suffix.lower() == ".xlsx" else "csv"


def _export_rows(conn, status: str | None) -> list[dict]:
    if hasattr(db, "all_matching_leads"):
        return db.all_matching_leads(conn, {"status": status} if status else {})
    sql = "SELECT * FROM leads"
    params: tuple = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    sql += " ORDER BY review_count DESC NULLS LAST, name"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def cmd_export(args, settings: Settings) -> int:
    from autosite import export  # lazy: only this command needs it

    fmt = export_format(args.out, args.format)
    out = Path(args.out)
    if out.suffix.lower() != f".{fmt}":
        out = out.with_suffix(f".{fmt}")
    conn = _conn(settings)
    rows = _export_rows(conn, args.status)
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "xlsx":
        out.write_bytes(export.xlsx_bytes(rows))
    else:
        with out.open("w", newline="", encoding="utf-8") as f:
            export.write_csv(rows, f)
    print(f"Wrote {len(rows)} leads to {out}")
    return 0


def cmd_search(args, settings: Settings) -> int:
    from autosite import nlq, service  # lazy: keeps other commands independent

    parsed = nlq.parse_query(args.query)
    if args.source:
        parsed.source = args.source
    print("Understood: " + ", ".join(f"{k}={v}" for k, v in (
        ("business", parsed.niche), ("city", parsed.city), ("website", parsed.website),
        ("phone required", parsed.require_phone), ("source", parsed.source))))
    for w in parsed.warnings:
        print(f"Note: {w}")
    if not parsed.niche or not parsed.city:
        print('Error: I need a business type and a city, e.g. '
              '"Chicago restaurants without websites".', file=sys.stderr)
        return 2
    conn = _conn(settings)
    try:
        summary = service.run_search(conn, settings, parsed,
                                     log=print if args.verbose else lambda _m: None)
    except (ValueError, RuntimeError, osm.OSMError, PlacesError, OSError) as e:
        # service raises plain-English ValueError / GeocodeError / OSMError
        print(f"Error: {e}", file=sys.stderr)
        return 1
    area = summary.get("area")
    area = getattr(area, "display", area)
    print(f"Searched {area} using {summary.get('source')}.")
    print(f"Found {summary.get('found', 0)} ({summary.get('new', 0)} new, "
          f"{summary.get('updated', 0)} updated): {summary.get('qualified', 0)} without a website, "
          f"{summary.get('has_website', 0)} with one, "
          f"{summary.get('disqualified', 0)} skipped (chains etc.).")
    if summary.get("stopped_early"):
        print(f"Stopped early: {summary['stopped_early']}")
    if summary.get("note"):
        print(summary["note"])
    print("Open them with:  python -m autosite app   (or export: python -m autosite export --status qualified --out exports/leads.xlsx)")
    return 0


def cmd_app(args, settings: Settings) -> int:
    from autosite import launcher

    return launcher.run_app(settings, port=args.port, open_window=not args.no_window)


def cmd_shortcut(args, settings: Settings) -> int:
    from autosite import launcher

    return launcher.create_shortcuts(desktop=not args.no_desktop,
                                     start_menu=not args.no_start_menu)


def cmd_prune(args, settings: Settings) -> int:
    conn = _conn(settings)
    n = db.prune_places_content(conn, prune_cutoff(args.days))
    print(f"Cleared Places content on {n} leads fetched more than {args.days} days ago.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="autosite", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the leads database").set_defaults(func=cmd_init)

    f = sub.add_parser("find", help="find businesses (Google Places or OpenStreetMap)")
    f.add_argument("--niche", required=True,
                   help='e.g. "auto repair"; several types with commas: "plumbers,electricians"')
    f.add_argument("--city", help='e.g. "Milwaukee, WI" (or use --county / --region)')
    f.add_argument("--county", action="append",
                   help='e.g. "Milwaukee County, WI"; repeat for more counties')
    f.add_argument("--region", help="the name of a region saved in the app")
    f.add_argument("--source", choices=["auto", "osm", "google"], default="auto",
                   help="lead source: google needs GOOGLE_PLACES_API_KEY; osm is free. "
                        "auto (default) uses google when a key is set, else osm")
    f.add_argument("--max-requests", type=int, default=60,
                   help="cap on billable Places requests this run (default 60)")
    f.add_argument("--grid", help="starting tiles as ROWSxCOLS, e.g. 4x3")
    f.add_argument("--fresh-days", type=int, default=7,
                   help="skip grid cells searched in the last N days (default 7), "
                        "so a run that hit its cap picks up where it stopped")
    f.add_argument("--refresh", action="store_true",
                   help="search every cell again, ignoring earlier runs")
    f.add_argument("--no-qualify", action="store_true", help="skip the website check")
    f.add_argument("-v", "--verbose", action="store_true")
    f.set_defaults(func=cmd_find)

    q = sub.add_parser("qualify", help="mark leads with no real website as qualified")
    q.add_argument("--recheck", action="store_true",
                   help="also re-classify leads already classified")
    q.set_defaults(func=cmd_qualify)

    sub.add_parser("stats", help="lead counts and API usage").set_defaults(func=cmd_stats)

    e = sub.add_parser("export", help="write leads to CSV or Excel (.xlsx)")
    e.add_argument("--status", help="only this status, e.g. qualified")
    e.add_argument("--out", default="exports/leads.csv",
                   help="output file; a .xlsx name makes an Excel file")
    e.add_argument("--format", choices=["csv", "xlsx"],
                   help="file type (default: from the --out extension, else csv)")
    e.set_defaults(func=cmd_export)

    se = sub.add_parser("search", help='plain-English search, e.g. '
                        '"Chicago restaurants without websites"')
    se.add_argument("query", help="what to look for, in quotes")
    se.add_argument("--source", choices=["auto", "osm", "google"],
                    help="override the source the query implies")
    se.add_argument("-v", "--verbose", action="store_true")
    se.set_defaults(func=cmd_search)

    a = sub.add_parser("app", help="open the AutoSite app window")
    a.add_argument("--port", type=int, default=8765, help="local port (default 8765)")
    a.add_argument("--no-window", action="store_true",
                   help="only start the server; open the printed address yourself")
    a.set_defaults(func=cmd_app)

    sc = sub.add_parser("shortcut", help="add AutoSite Leads to the Desktop and Start Menu "
                        "(Windows, hotkey Ctrl+Alt+L)")
    sc.add_argument("--no-desktop", action="store_true", help="skip the Desktop shortcut")
    sc.add_argument("--no-start-menu", action="store_true", help="skip the Start Menu shortcut")
    sc.set_defaults(func=cmd_shortcut)

    pr = sub.add_parser("prune", help="clear Places content older than N days")
    pr.add_argument("--days", type=int, default=30)
    pr.set_defaults(func=cmd_prune)
    return p


def main(argv: list[str] | None = None) -> int:
    from autosite import launcher

    launcher.redirect_output_if_windowless()   # first: pythonw has no console to print to
    args = build_parser().parse_args(argv)
    return args.func(args, Settings.from_env())
