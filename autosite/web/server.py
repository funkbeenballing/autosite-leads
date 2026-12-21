"""Local HTTP server for the AutoSite app.

Standard library only. Binds to 127.0.0.1, serves the single-page app from
``static/`` and a small JSON API under ``/api``. A search runs in one
background thread (one at a time); the page polls ``/api/runs/<id>`` for its
log lines.

Security, since any web page the user visits could try to talk to a local
port: requests must carry a Host header naming this server (stops DNS
rebinding), POST/PATCH bodies must be ``application/json`` (a cross-site
form can't send that without a CORS preflight, which we never answer), and a
foreign Origin header is refused.
"""

from __future__ import annotations

import difflib
import io
import json
import re
import sqlite3
import sys
import threading
import time
import traceback
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from autosite import counties as counties_mod
from autosite import db, export, nlq, presets, service

STATIC_DIR = Path(__file__).resolve().parent / "static"
FILTER_KEYS = ("status", "niche", "city", "source", "website", "has_phone", "q", "run_id", "favorite")
MAX_BODY = 1 << 20
MAX_LOG_LINES = 500
KEEP_LOGS_FOR_RUNS = 30
IDLE_TIMEOUT = 15 * 60.0     # pages ping every 20 s; this is a long safety net
QUIT_GRACE = 5.0             # a closed window waits this long for another ping
CLOCK_JUMP = 60.0            # a longer gap between watcher ticks means sleep/resume

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
}
_STATIC_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class HTTPError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


# ---------------------------------------------------------------- app state

class AppState:
    """Everything the request handlers share. One per server."""

    def __init__(self, settings, transports: dict | None, idle_timeout: float):
        self.settings = settings
        self.db_path = settings.db_path
        self.transports = dict(transports or {})
        self.search_lock = threading.Lock()
        self.current_run: int | None = None
        self.search_thread: threading.Thread | None = None
        self.logs: dict[int, list[str]] = {}
        self.progress: dict[int, dict] = {}
        self.last_seen = time.monotonic()
        self.idle_timeout = idle_timeout
        self.quit_grace = QUIT_GRACE
        self.exit_on_close = False          # set by serve() when the app owns a window
        self.guard = threading.Lock()       # protects current_run / cancelled / quit_timer
        self.cancelled: set[int] = set()
        self.quit_timer: threading.Timer | None = None

    def connect(self) -> sqlite3.Connection:
        conn = db.connect(self.db_path)
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    def touch(self) -> None:
        self.last_seen = time.monotonic()
        with self.guard:
            if self.quit_timer is not None:     # any request means a window is still open
                self.quit_timer.cancel()
                self.quit_timer = None

    def add_log(self, run_id: int, line: str) -> None:
        if run_id in self.cancelled:
            raise _Cancelled()
        lines = self.logs.setdefault(run_id, [])
        lines.append(str(line))
        if len(lines) > MAX_LOG_LINES:
            del lines[: len(lines) - MAX_LOG_LINES]

    def set_progress(self, run_id: int, p: dict) -> None:
        if run_id in self.cancelled:
            raise _Cancelled()
        self.progress[run_id] = dict(p)

    def forget_old_logs(self) -> None:
        for rid in sorted(self.logs)[:-KEEP_LOGS_FOR_RUNS]:
            self.logs.pop(rid, None)
        for rid in sorted(self.progress)[:-KEEP_LOGS_FOR_RUNS]:
            self.progress.pop(rid, None)


def niche_list() -> list[dict]:
    return [{"key": k, "label": cfg.get("label") or k, "osm": bool(cfg.get("osm")),
             "google": bool(cfg.get("type") or cfg.get("query"))}
            for k, cfg in presets.NICHES.items()]


def _slug(text: str | None) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:40].strip("-")


class _Cancelled(Exception):
    """Raised inside a search thread whose run the user cancelled."""


_RAW_TEXT = re.compile(r"\[Errno|urlopen error|Traceback|WinError|<[A-Za-z]+[ >]")


def _friendly_error(exc: BaseException) -> str:
    """One plain sentence for the page. Technical detail goes to stderr only."""
    msg = str(exc).strip()
    if isinstance(exc, (ValueError, RuntimeError)) and msg and not _RAW_TEXT.search(msg):
        return msg    # ValueError, GeocodeError, OSMError, BudgetExceeded: already plain
    if isinstance(exc, TimeoutError):
        return "The map service took too long to answer. Try again in a minute."
    if isinstance(exc, OSError) or _RAW_TEXT.search(msg):
        return "Couldn't reach the internet. Check your connection and try again."
    return "Something unexpected went wrong. Try again, and if it keeps happening, restart the app."


def _retryable(exc: BaseException) -> bool:
    """False for errors that trying the same search again can't fix."""
    from autosite import geocode
    return not isinstance(exc, (ValueError, geocode.GeocodeError)) and \
        type(exc).__name__ != "BudgetExceeded"


def suggest_niches(text: str | None, n: int = 3) -> list[dict]:
    """The n built-in business types closest to free text like "dog walkers"."""
    text = (text or "").strip().lower()
    names = {k: k for k in presets.NICHES}
    for k, cfg in presets.NICHES.items():
        for a in cfg.get("aliases") or []:
            names.setdefault(str(a).lower(), k)
    found: list[str] = []

    def add(key):
        if key not in found:
            found.append(key)
    if text:
        for hit in difflib.get_close_matches(text, list(names), n=10, cutoff=0.45):
            add(names[hit])
        words = [w for w in re.split(r"\W+", text) if len(w) > 2]
        for w in words:
            for hit in difflib.get_close_matches(w, list(names), n=5, cutoff=0.6):
                add(names[hit])
        for alias, key in names.items():
            if any(w in alias for w in words):
                add(key)
    for key in presets.NICHES:      # fall back to the first few built-in types
        if len(found) >= n:
            break
        add(key)
    return [{"key": k, "label": presets.NICHES[k].get("label") or k} for k in found[:n]]


# ---------------------------------------------------------------- search thread

def _clean_niche(text) -> str | None:
    niche = str(text).strip().lower()[:80]
    if not niche:
        return None
    return niche if niche in presets.NICHES else (presets.match_niche(niche) or niche)


def _build_parsed(body: dict, conn=None) -> nlq.ParsedQuery:
    """Search request body -> ParsedQuery. Area is a city OR counties (or a
    saved region); business types come as `niches` (list) or `niche` (text,
    maybe comma separated). Raises HTTPError(400) in plain English."""
    q = str(body.get("q") or "").strip()[:300]
    parsed = nlq.parse_query(q) if q else nlq.ParsedQuery(raw="")
    raw_niches = body.get("niches")
    if raw_niches is None and body.get("niche") is not None:
        raw_niches = str(body["niche"]).split(",")
    if raw_niches is not None:
        if isinstance(raw_niches, str):
            raw_niches = raw_niches.split(",")
        if not isinstance(raw_niches, list):
            raise HTTPError(400, "Business types must be a list.")
        keys: list[str] = []
        for n in raw_niches:
            k = _clean_niche(n) if isinstance(n, str) else None
            if k and k not in keys:
                keys.append(k)
        parsed.niches = keys
        parsed.niche = keys[0] if keys else None
    elif parsed.niche and not parsed.niches:
        parsed.niches = [parsed.niche]
    if len(parsed.niches) > service.MAX_NICHES:
        raise HTTPError(400, f"Pick at most {service.MAX_NICHES} business types "
                             f"(you picked {len(parsed.niches)}).")
    if body.get("city") is not None:
        city = str(body["city"]).strip()[:120] or None
        parsed.city = city
        if city:
            parsed.counties, parsed.region_id, parsed.region_name = [], None, None
    region_id = body.get("region_id")
    if region_id not in (None, ""):
        try:
            region_id = int(region_id)
        except (TypeError, ValueError):
            raise HTTPError(400, "region_id must be a number.") from None
        region = (conn and db.get_region(conn, region_id))
        if not region:
            raise HTTPError(400, "That saved region doesn't exist any more. "
                                 "Pick its counties again.")
        parsed.counties = list(region["counties"])
        parsed.region_id, parsed.region_name = region["id"], region["name"]
        parsed.city = None
    elif body.get("counties") is not None:
        raw = body["counties"]
        if not isinstance(raw, list):
            raise HTTPError(400, "Counties must be a list of county codes.")
        if raw:
            try:
                parsed.counties = counties_mod.normalize_fips(
                    raw, maximum=counties_mod.MAX_REGION_COUNTIES)
            except ValueError as e:
                raise HTTPError(400, str(e)) from None
            parsed.region_id = parsed.region_name = None
            parsed.city = None
    if len(parsed.counties) > counties_mod.MAX_REGION_COUNTIES:
        raise HTTPError(400, f"Pick at most {counties_mod.MAX_REGION_COUNTIES} counties "
                             f"(you picked {len(parsed.counties)}).")
    if body.get("website") is not None:
        parsed.website = str(body["website"]).strip().lower()
    if body.get("source") is not None:
        parsed.source = str(body["source"]).strip().lower()
    if body.get("require_phone") is not None:
        parsed.require_phone = bool(body["require_phone"])
    parsed.niche_known = any(k in presets.NICHES for k in parsed.niches)
    if parsed.website not in nlq.WEBSITE_VALUES:
        raise HTTPError(400, "Website must be none, has or any.")
    if parsed.source not in nlq.SOURCE_VALUES:
        raise HTTPError(400, "Source must be auto, osm or google.")
    if not parsed.niches:
        raise HTTPError(400, "Tell me what kind of business to look for, e.g. \"restaurants\".")
    if not parsed.city and not parsed.counties:
        raise HTTPError(400, "Tell me which city to search, e.g. \"in Chicago\", "
                             "or pick counties on the map.")
    return parsed


def region_json(region: dict) -> dict:
    """A saved region with its counties spelled out, so the page never needs FIPS codes."""
    out = []
    for code in region["counties"]:
        c = counties_mod.get(code)
        if c:
            out.append({"fips": c.fips, "name": c.name, "display": c.display, "state": c.state})
    return {**region, "counties": out}


def _run_search_thread(state: AppState, run_id: int, parsed: nlq.ParsedQuery) -> None:
    conn = None
    fields: dict = {}
    try:
        conn = state.connect()
        log = lambda m: state.add_log(run_id, m)  # noqa: E731
        t = state.transports
        summary = service.run_search(
            conn, state.settings, parsed, run_id=run_id,
            osm_transport=t.get("osm"), places_transport=t.get("places"),
            geo_transport=t.get("geo"), log=log,
            progress=lambda p: state.set_progress(run_id, p),
            osm_pause=t.get("osm_pause"), sleep=t.get("sleep"))
        summary = dict(summary or {})
        fields = {"status": "done", "summary": summary}
        for k in ("found", "new", "qualified"):
            if isinstance(summary.get(k), int):
                fields[k] = summary[k]
        if summary.get("source") in ("osm", "google"):
            fields["source"] = summary["source"]
        area = summary.get("area")
        if isinstance(area, dict):
            area = area.get("display")
        if isinstance(area, str) and area:
            fields["city"] = area
        if summary.get("note"):
            fields["message"] = str(summary["note"])
    except _Cancelled:
        fields = {}
    except Exception as exc:  # report every failure to the page
        msg = _friendly_error(exc)
        if run_id not in state.cancelled:
            try:
                state.add_log(run_id, f"Stopped: {msg}")
                detail = getattr(exc, "detail", "")
                if detail:
                    state.add_log(run_id, f"Details: {str(detail)[:1000]}")
            except _Cancelled:
                pass
        if sys.stderr:     # the technical detail goes to app.log, never to the page
            print(f"[search {run_id}] {type(exc).__name__}: {exc}", file=sys.stderr)
            if not isinstance(exc, (ValueError, RuntimeError, OSError)):
                traceback.print_exc(file=sys.stderr)
        fields = {"status": "error", "message": msg,
                  "summary": {"retryable": _retryable(exc)}}
    finally:
        # One place decides who owns the lock, so a cancel and a late result
        # can't both release it or overwrite each other.
        with state.guard:
            if run_id not in state.cancelled:
                try:
                    if fields:
                        if conn is None:
                            conn = state.connect()
                        db.finish_run(conn, run_id, **fields)
                except Exception:
                    pass
                state.current_run = None
                state.search_lock.release()
        if conn is not None:
            conn.close()


# ---------------------------------------------------------------- handler

class Handler(BaseHTTPRequestHandler):
    server_version = "AutoSite"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    @property
    def state(self) -> AppState:
        return self.server.app  # type: ignore[attr-defined]

    # quiet: pythonw.exe has no console, and access logs are noise
    def log_message(self, format, *args):  # noqa: A002
        pass

    # --------------------------------------------------- plumbing

    def _send(self, status: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        body = json.dumps(data, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def _error(self, status: int, message: str, **extra) -> None:
        self._json({"error": message, **extra}, status)

    def _allowed_hosts(self) -> set[str]:
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _guard(self) -> None:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self._allowed_hosts():
            raise HTTPError(403, "Forbidden host.")
        origin = self.headers.get("Origin")
        if origin and origin.lower() not in {f"http://{h}" for h in self._allowed_hosts()}:
            raise HTTPError(403, "Forbidden origin.")

    def _body(self) -> dict:
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise HTTPError(415, "Send JSON (Content-Type: application/json).")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise HTTPError(400, "Bad Content-Length.") from None
        if length > MAX_BODY:
            raise HTTPError(413, "Request too large.")
        raw = self.rfile.read(length) if length else b""
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HTTPError(400, "Body is not valid JSON.") from None
        if not isinstance(data, dict):
            raise HTTPError(400, "Body must be a JSON object.")
        return data

    def _dispatch(self, method: str) -> None:
        try:
            self._guard()
            self.state.touch()
            parts = urlsplit(self.path)
            path = parts.path
            query = {k: v[-1] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
            if path.startswith("/api/"):
                self._api(method, path, query)
            elif method in ("GET", "HEAD"):
                self._static(path)
            else:
                raise HTTPError(405, "Method not allowed.")
        except HTTPError as e:
            if e.status in (413, 415, 400) and method in ("POST", "PATCH", "PUT"):
                self.close_connection = True
            self._error(e.status, e.message, **e.extra)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as e:
            if sys.stderr:
                traceback.print_exc(file=sys.stderr)
            try:
                self._error(500, f"Something went wrong on our side: {_friendly_error(e)}")
            except OSError:
                self.close_connection = True

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_HEAD(self):  # noqa: N802
        self._dispatch("HEAD")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_PATCH(self):  # noqa: N802
        self._dispatch("PATCH")

    def do_PUT(self):  # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self):  # noqa: N802
        self._dispatch("DELETE")

    # --------------------------------------------------- static files

    def _static(self, path: str) -> None:
        if path in ("/", "/index.html"):
            name = "index.html"
        elif path == "/favicon.ico":
            name = "autosite.ico" if (STATIC_DIR / "autosite.ico").is_file() else "favicon.svg"
        elif path.startswith("/static/"):
            name = path[len("/static/"):]
        else:
            raise HTTPError(404, "Not found.")
        if not _STATIC_NAME.match(name) or ".." in name:
            raise HTTPError(404, "Not found.")
        file = (STATIC_DIR / name).resolve()
        if file.parent != STATIC_DIR or not file.is_file():
            raise HTTPError(404, "Not found.")
        ctype = CONTENT_TYPES.get(file.suffix.lower(), "application/octet-stream")
        headers = {"Cache-Control": "no-cache"}
        if file.suffix == ".html":
            headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            headers["X-Frame-Options"] = "DENY"
        self._send(200, file.read_bytes(), ctype, headers)

    # --------------------------------------------------- API

    def _api(self, method: str, path: str, query: dict) -> None:
        route = path[len("/api/"):].rstrip("/")
        m = re.fullmatch(r"runs/(\d+)/cancel", route)
        if m:
            if method != "POST":
                raise HTTPError(405, "Method not allowed.")
            return self._cancel(int(m.group(1)))
        m = re.fullmatch(r"leads/(\d+)/(favorite|notes)", route)
        if m:
            lead_id = int(m.group(1))
            if m.group(2) == "favorite" and method == "PUT":
                return self._set_favorite(lead_id)
            if m.group(2) == "notes" and method == "GET":
                return self._list_notes(lead_id)
            if m.group(2) == "notes" and method == "POST":
                return self._add_note(lead_id)
            raise HTTPError(405, "Method not allowed.")
        m = re.fullmatch(r"notes/(\d+)(?:/(restore))?", route)
        if m:
            note_id = int(m.group(1))
            if m.group(2) == "restore":
                if method != "POST":
                    raise HTTPError(405, "Method not allowed.")
                return self._note_change(note_id, db.restore_note)
            if method == "PATCH":
                return self._edit_note(note_id)
            if method == "DELETE":
                return self._note_change(note_id, db.delete_note)
            raise HTTPError(405, "Method not allowed.")
        m = re.fullmatch(r"regions/(\d+)", route)
        if m:
            if method == "PUT":
                return self._update_region(int(m.group(1)))
            if method == "DELETE":
                return self._delete_region(int(m.group(1)))
            raise HTTPError(405, "Method not allowed.")
        m = re.fullmatch(r"(runs|leads)/(\d+)", route)
        if m:
            kind, ident = m.group(1), int(m.group(2))
            if kind == "runs" and method == "GET":
                return self._get_run(ident)
            if kind == "leads" and method == "GET":
                return self._get_lead(ident)
            if kind == "leads" and method == "PATCH":
                return self._patch_lead(ident)
            raise HTTPError(405, "Method not allowed.")
        table: dict[tuple[str, str], Callable] = {
            ("GET", "health"): lambda: self._json({"ok": True, "app": "autosite"}),
            ("POST", "parse"): self._parse,
            ("POST", "search"): self._search,
            ("POST", "plan"): self._plan,
            ("GET", "regions"): self._list_regions,
            ("POST", "regions"): self._create_region,
            ("GET", "runs"): lambda: self._runs(query),
            ("GET", "leads"): lambda: self._leads(query),
            ("GET", "facets"): lambda: self._facets(query),
            ("GET", "stats"): self._stats,
            ("GET", "niches"): lambda: self._json({"niches": niche_list()}),
            ("GET", "export.csv"): lambda: self._export(query, "csv"),
            ("GET", "export.xlsx"): lambda: self._export(query, "xlsx"),
            ("POST", "ping"): self._ping,
            ("POST", "quit"): self._quit,
        }
        fn = table.get((method, route))
        if fn is None:
            if any(r == route for (_m, r) in table):
                raise HTTPError(405, "Method not allowed.")
            raise HTTPError(404, "No such API endpoint.")
        fn()

    def _with_conn(self, fn):
        conn = self.state.connect()
        try:
            return fn(conn)
        finally:
            conn.close()

    def _parse(self) -> None:
        body = self._body()
        text = str(body.get("q") or "")[:300]
        parsed = nlq.parse_query(text)
        d = parsed.to_dict()
        d["suggestions"] = (suggest_niches(parsed.niche)
                            if parsed.niche and not d.get("osm_supported") else [])
        d["google_key"] = bool(getattr(self.state.settings, "api_key", ""))
        # `niches` = the business types found in the text; the full catalogue is `known_niches`.
        self._json({**d, "known_niches": niche_list()})

    def _check_search(self, body: dict) -> nlq.ParsedQuery:
        """Parse and validate a search body; HTTPError(400) says what to fix."""
        state = self.state
        parsed = self._with_conn(lambda c: _build_parsed(body, c))
        try:
            source = service.pick_source(state.settings, parsed.source)
        except ValueError as e:
            raise HTTPError(400, str(e), reason="no_key") from None
        if source == "osm":
            for niche in parsed.niches:
                if not presets.niche_config(niche).get("osm"):
                    raise HTTPError(
                        400, f"I can't search OpenStreetMap for \"{niche}\" yet. "
                             "Pick one of the built-in business types"
                             + (" or use Google (needs an API key)." if not state.settings.api_key
                                else " or choose Google as the source."),
                        reason="unknown_niche", suggestions=suggest_niches(niche))
        try:
            service.plan_search(parsed, state.settings)
        except ValueError as e:
            raise HTTPError(400, str(e)) from None
        return parsed

    def _plan(self) -> None:
        """What a search would cost, with no network and no run recorded."""
        parsed = self._check_search(self._body())
        self._json(service.plan_search(parsed, self.state.settings))

    def _search(self) -> None:
        body = self._body()
        parsed = self._check_search(body)
        state = self.state
        if not state.search_lock.acquire(blocking=False):
            raise HTTPError(409, "A search is already running. Wait for it to finish.",
                            run_id=state.current_run)
        try:
            niche_text = ",".join(parsed.niches)
            area = service.area_name(parsed)
            label = (str(body.get("q") or "").strip()[:300]
                     or f"{niche_text} in {area}")
            run_id = self._with_conn(lambda c: db.create_run(
                c, query=label, niche=niche_text, city=area, source=parsed.source,
                website=parsed.website, require_phone=parsed.require_phone))
            with state.guard:
                state.current_run = run_id
            state.logs[run_id] = []
            state.forget_old_logs()
            t = threading.Thread(target=_run_search_thread, args=(state, run_id, parsed),
                                 name=f"autosite-search-{run_id}", daemon=True)
            state.search_thread = t
            t.start()
        except BaseException:
            with state.guard:
                state.current_run = None
            state.search_lock.release()
            raise
        self._json({"run_id": run_id, "query": parsed.to_dict()}, 202)

    # --------------------------------------------------- regions

    def _list_regions(self) -> None:
        regions = self._with_conn(db.list_regions)
        self._json({"regions": [region_json(r) for r in regions]})

    @staticmethod
    def _region_error(e: ValueError) -> HTTPError:
        return HTTPError(409 if isinstance(e, db.DuplicateRegion) else 400, str(e))

    def _create_region(self) -> None:
        body = self._body()

        def do(c):
            try:
                return db.create_region(c, body.get("name"), body.get("counties"))
            except ValueError as e:
                raise self._region_error(e) from None
        self._json({"region": region_json(self._with_conn(do))}, 201)

    def _update_region(self, region_id: int) -> None:
        body = self._body()
        if "name" not in body and "counties" not in body:
            raise HTTPError(400, "Nothing to change: send a name and/or counties.")

        def do(c):
            try:
                return db.update_region(c, region_id, body.get("name"), body.get("counties"))
            except ValueError as e:
                raise self._region_error(e) from None
        region = self._with_conn(do)
        if region is None:
            raise HTTPError(404, "No such region.")
        self._json({"region": region_json(region)})

    def _delete_region(self, region_id: int) -> None:
        if not self._with_conn(lambda c: db.delete_region(c, region_id)):
            raise HTTPError(404, "No such region.")
        self._json({"ok": True})

    def _runs(self, query: dict) -> None:
        try:
            limit = max(1, min(int(query.get("limit") or 20), 500))
        except ValueError:
            limit = 20
        runs = self._with_conn(lambda c: db.list_runs(c, limit))
        self._json({"runs": runs, "running": self.state.current_run})

    def _get_run(self, run_id: int) -> None:
        run = self._with_conn(lambda c: db.get_run(c, run_id))
        if run is None:
            raise HTTPError(404, "No such search.")
        run["log"] = list(self.state.logs.get(run_id, []))
        run["progress"] = self.state.progress.get(run_id)
        self._json(run)

    @staticmethod
    def _filters(query: dict) -> dict:
        return {k: query[k] for k in FILTER_KEYS if query.get(k) not in (None, "")}

    @staticmethod
    def _int(query: dict, key: str, default: int, lo: int, hi: int) -> int:
        try:
            return max(lo, min(int(query.get(key) or default), hi))
        except ValueError:
            return default

    def _leads(self, query: dict) -> None:
        filters = self._filters(query)
        page = self._int(query, "page", 1, 1, 10**6)
        per_page = self._int(query, "per_page", 50, 1, 500)
        sort = query.get("sort") or "name"
        direction = "desc" if (query.get("dir") or "").lower() == "desc" else "asc"
        rows, total = self._with_conn(lambda c: db.query_leads(
            c, filters, sort=sort, direction=direction, limit=per_page,
            offset=(page - 1) * per_page))
        self._json({"rows": rows, "total": total, "page": page, "per_page": per_page})

    def _get_lead(self, lead_id: int) -> None:
        lead = self._with_conn(lambda c: db.get_lead(c, lead_id))
        if lead is None:
            raise HTTPError(404, "No such lead.")
        self._json(lead)

    def _patch_lead(self, lead_id: int) -> None:
        body = self._body()
        status = body.get("status")
        notes = body.get("notes")
        if status is not None and status not in db.LEAD_STATUSES:
            raise HTTPError(400, f"Unknown status. Use one of: {', '.join(db.LEAD_STATUSES)}.")
        if notes is not None:
            if not isinstance(notes, str):
                raise HTTPError(400, "Notes must be text.")
            if len(notes) > 20000:
                raise HTTPError(400, "Notes are too long (20,000 characters max).")
        if status is None and notes is None:
            raise HTTPError(400, "Nothing to change: send status and/or notes.")

        def do(c):
            try:
                return db.update_lead(c, lead_id, status=status, notes=notes)
            except ValueError as e:
                raise HTTPError(400, str(e)) from None
        lead = self._with_conn(do)
        if lead is None:
            raise HTTPError(404, "No such lead.")
        self._json({"lead": lead})

    def _set_favorite(self, lead_id: int) -> None:
        value = self._body().get("favorite")
        if not isinstance(value, bool):
            raise HTTPError(400, "Send favorite as true or false.")
        lead = self._with_conn(lambda c: db.set_favorite(c, lead_id, value))
        if lead is None:
            raise HTTPError(404, "No such lead.")
        self._json({"lead": lead})

    def _list_notes(self, lead_id: int) -> None:
        def do(c):
            return None if db.get_lead(c, lead_id) is None else db.list_notes(c, lead_id)
        notes = self._with_conn(do)
        if notes is None:
            raise HTTPError(404, "No such lead.")
        self._json({"notes": notes})

    @staticmethod
    def _note_body(body: dict) -> str:
        text = body.get("body")
        if not isinstance(text, str):
            raise HTTPError(400, "Send the note as text in \"body\".")
        return text

    def _note_reply(self, c, note: dict | None, status: int = 200) -> None:
        if note is None:
            raise HTTPError(404, "No such note.")
        self._json({"note": note, "lead": db.get_lead(c, note["lead_id"])}, status)

    def _add_note(self, lead_id: int) -> None:
        text = self._note_body(self._body())

        def do(c):
            try:
                note = db.add_note(c, lead_id, text)
            except ValueError as e:
                raise HTTPError(400, str(e)) from None
            if note is None:
                raise HTTPError(404, "No such lead.")
            self._note_reply(c, note, 201)
        self._with_conn(do)

    def _edit_note(self, note_id: int) -> None:
        text = self._note_body(self._body())

        def do(c):
            try:
                note = db.update_note(c, note_id, text)
            except ValueError as e:
                raise HTTPError(400, str(e)) from None
            self._note_reply(c, note)
        self._with_conn(do)

    def _note_change(self, note_id: int, fn) -> None:
        if fn is db.restore_note:
            self._body()        # POST: JSON content type required, like cancel
        self._with_conn(lambda c: self._note_reply(c, fn(c, note_id)))

    def _cancel(self, run_id: int) -> None:
        self._body()
        state = self.state
        with state.guard:
            if state.current_run != run_id or run_id in state.cancelled:
                run = self._with_conn(lambda c: db.get_run(c, run_id))
                if run is None:
                    raise HTTPError(404, "No such search.")
                return self._json({"ok": True, "status": run["status"]})   # already over
            state.cancelled.add(run_id)
            state.current_run = None
            state.search_lock.release()     # the next search can start right away
            self._with_conn(lambda c: db.finish_run(
                c, run_id, status="cancelled", message="Cancelled before it finished."))
        self._json({"ok": True, "status": "cancelled"})

    def _facets(self, query: dict) -> None:
        filters = self._filters(query)
        self._json(self._with_conn(lambda c: db.facets(c, filters)))

    def _stats(self) -> None:
        s = self._with_conn(db.stats)
        s.update({
            "google_key": bool(getattr(self.state.settings, "api_key", "")),
            "db_path": str(self.state.db_path),
            "running": self.state.current_run,
            "niches": niche_list(),
        })
        try:
            from autosite import __version__ as v  # type: ignore[attr-defined]
            s["version"] = v
        except ImportError:
            pass
        self._json(s)

    def _export_name(self, conn, filters: dict, ext: str) -> str:
        city, niche = filters.get("city"), filters.get("niche")
        if filters.get("run_id") and not (city and niche):
            try:
                run = db.get_run(conn, int(filters["run_id"]))
            except ValueError:
                run = None
            if run:
                city = city or run.get("city")
                niche = niche or run.get("niche")
        city = (city or "").split(",")[0]
        bits = [b for b in (_slug(city), _slug(niche)) if b]
        return "-".join(["leads", *bits, date.today().isoformat()]) + "." + ext

    def _export(self, query: dict, fmt: str) -> None:
        filters = self._filters(query)
        sort = query.get("sort") or "name"
        direction = "desc" if (query.get("dir") or "").lower() == "desc" else "asc"

        def build(conn):
            rows = db.all_matching_leads(conn, filters, sort=sort, direction=direction)
            return rows, self._export_name(conn, filters, fmt)
        rows, filename = self._with_conn(build)
        if fmt == "csv":
            buf = io.StringIO(newline="")
            export.write_csv(rows, buf)
            body = buf.getvalue().encode("utf-8")
            if not body.startswith(b"\xef\xbb\xbf"):
                body = b"\xef\xbb\xbf" + body   # Excel needs the BOM to read UTF-8
            ctype = "text/csv; charset=utf-8"
        else:
            body = export.xlsx_bytes(rows)
            ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        self._send(200, body, ctype, {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        })

    def _ping(self) -> None:
        self._body()
        self._json({"ok": True, "running": self.state.current_run,
                    "exit_on_close": self.state.exit_on_close})

    def _quit(self) -> None:
        """Sent when a window closes. Waits a few seconds for another window
        (or a reload) to ping, so closing one of two windows doesn't stop the app."""
        self._body()
        state = self.state
        server = self.server

        def stop():
            if state.current_run is None:
                server.shutdown()

        with state.guard:
            if state.quit_timer is not None:
                state.quit_timer.cancel()
            timer = threading.Timer(state.quit_grace, stop)
            timer.daemon = True
            state.quit_timer = timer
            timer.start()
        self._json({"ok": True})


# ---------------------------------------------------------------- server

class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False   # never share the port with another process

    app: AppState

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/"

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionError, TimeoutError)):
            return
        if sys.stderr:
            super().handle_error(request, client_address)

    def start_idle_watch(self, poll: float = 5.0) -> threading.Thread:
        """Shut down after ``idle_timeout`` seconds with no requests, unless a
        search is running. Used when the desktop shortcut starts the app, so
        closing the window also stops the server."""
        def watch():
            last = time.monotonic()
            while True:
                time.sleep(poll)
                now = time.monotonic()
                if now - last > max(CLOCK_JUMP, poll * 10):
                    self.app.touch()      # the computer slept; the window couldn't ping
                last = now
                idle = now - self.app.last_seen
                if idle > self.app.idle_timeout and self.app.current_run is None:
                    self.shutdown()
                    return
        t = threading.Thread(target=watch, name="autosite-idle", daemon=True)
        t.start()
        return t


def _recover_stale_runs(conn) -> None:
    """Runs left 'running' by a previous process that died mid-search."""
    for run in db.list_runs(conn, 500):
        if run.get("status") == "running":
            db.finish_run(conn, run["id"], status="error",
                          message="The app closed before this search finished.")


def make_server(settings, port: int = 0, *, transports: dict | None = None,
                idle_timeout: float = IDLE_TIMEOUT,
                quit_grace: float | None = None) -> AppServer:
    """Create (but don't start) the server on 127.0.0.1.

    ``transports`` may hold fakes for tests: {"osm": ..., "places": ...,
    "geo": ...}; they are passed into ``service.run_search``.
    """
    conn = db.connect(settings.db_path)
    try:
        db.init_db(conn)
        _recover_stale_runs(conn)
    finally:
        conn.close()
    server = AppServer(("127.0.0.1", port), Handler)
    server.app = AppState(settings, transports, idle_timeout)
    if quit_grace is not None:
        server.app.quit_grace = quit_grace
    return server


def serve(settings, port: int = 8765, open_window: bool = True, idle_exit: bool = False,
          *, on_ready: Callable[[str], None] | None = None,
          transports: dict | None = None) -> None:
    """Run the app until it is closed (Ctrl+C, POST /api/quit, or idle exit).

    ``on_ready(url)`` is called once the server is listening; the launcher
    uses it to print the address and open the app window. The server never
    opens a browser itself, so ``open_window`` is informational only.
    ``idle_exit`` makes closing the window stop the app: the page sends
    /api/quit as it closes, and an idle timeout (15 minutes) is the backstop."""
    server = make_server(settings, port, transports=transports)
    server.app.exit_on_close = bool(idle_exit)
    try:
        if idle_exit:
            server.start_idle_watch()
        if on_ready is not None:
            threading.Thread(target=on_ready, args=(server.url,), daemon=True).start()
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
