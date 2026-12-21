"""SQLite storage: one leads table shared by every pipeline stage."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id      TEXT UNIQUE,          -- Google place id; the dedupe key
    name          TEXT NOT NULL,
    phone         TEXT,
    address       TEXT,
    category      TEXT,
    rating        REAL,
    review_count  INTEGER,
    website       TEXT,
    status        TEXT NOT NULL DEFAULT 'new',
    status_reason TEXT,
    maps_url      TEXT,
    niche         TEXT,
    source        TEXT NOT NULL DEFAULT 'google',  -- google | osm
    source_query  TEXT,
    fetched_at    TEXT,                 -- when Places content was last pulled
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(phone);

-- One row per billable Places request, so local caps can be enforced.
CREATE TABLE IF NOT EXISTS api_calls (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    sku       TEXT NOT NULL,
    query     TEXT,
    called_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_api_calls_time ON api_calls(called_at);

-- One row per finished grid cell, so a run that hit its cap can resume.
CREATE TABLE IF NOT EXISTS searches (
    query       TEXT NOT NULL,
    cell        TEXT NOT NULL,
    results     INTEGER NOT NULL,
    saturated   INTEGER NOT NULL,
    searched_at TEXT NOT NULL,
    PRIMARY KEY (query, cell)
);

-- City name -> bounding box, so each city is geocoded once.
CREATE TABLE IF NOT EXISTS geocache (
    key        TEXT PRIMARY KEY,        -- normalised lowercase "chicago, il"
    display    TEXT NOT NULL,           -- "Chicago, IL"
    south      REAL NOT NULL,
    west       REAL NOT NULL,
    north      REAL NOT NULL,
    east       REAL NOT NULL,
    source     TEXT NOT NULL,           -- nominatim | overpass
    created_at TEXT NOT NULL
);

-- Which leads each search found or refreshed (a lead can belong to many runs).
CREATE TABLE IF NOT EXISTS run_leads (
    run_id  INTEGER NOT NULL,
    lead_id INTEGER NOT NULL,
    PRIMARY KEY (run_id, lead_id)
);
CREATE INDEX IF NOT EXISTS idx_run_leads_lead ON run_leads(lead_id);

-- One row per search started from the app (or CLI).
CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    query         TEXT,
    niche         TEXT,
    city          TEXT,
    source        TEXT,
    website       TEXT,
    require_phone INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'running',  -- running | done | error
    message       TEXT,
    found         INTEGER,
    new           INTEGER,
    qualified     INTEGER,
    summary       TEXT,                 -- JSON of service.run_search's result
    started_at    TEXT NOT NULL,
    finished_at   TEXT
);

-- Named groups of counties the user draws on the map (JSON list of FIPS codes).
CREATE TABLE IF NOT EXISTS regions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    counties   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

LEAD_STATUSES = (
    "new", "qualified", "has_website", "disqualified",
    "site_built", "contacted", "won", "lost", "opted_out",
)

# Places-derived columns that prune() clears once they are older than the
# allowed caching window. place_id may be kept.
PLACES_CONTENT_COLUMNS = (
    "phone", "address", "category", "rating", "review_count", "website", "maps_url",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: Path | str) -> sqlite3.Connection:
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    tune(conn)
    return conn


def tune(conn: sqlite3.Connection) -> None:
    """Concurrency settings: the web app, its search thread and the CLI may
    share one database file. WAL lets readers and a writer overlap."""
    conn.execute("PRAGMA busy_timeout=15000")
    file_db = any(r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main")
    if file_db:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")


def init_db(conn: sqlite3.Connection) -> None:
    tune(conn)
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a database was first created."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(leads)")}
    if "source" not in cols:
        conn.execute("ALTER TABLE leads ADD COLUMN source TEXT NOT NULL DEFAULT 'google'")
    for name, decl in (("city", "TEXT"), ("brand", "TEXT"), ("notes", "TEXT"),
                       ("last_run_id", "INTEGER"), ("area", "TEXT")):
        if name not in cols:
            conn.execute(f"ALTER TABLE leads ADD COLUMN {name} {decl}")
            if name == "area":
                # Before this column, city held the search-area label.
                conn.execute("UPDATE leads SET area = city WHERE city IS NOT NULL")
    run_cols = {r["name"] for r in conn.execute("PRAGMA table_info(runs)")}
    if "summary" not in run_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN summary TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_run ON leads(last_run_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_city ON leads(city)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_niche ON leads(niche)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_area ON leads(area)")
    if not conn.execute("SELECT 1 FROM run_leads LIMIT 1").fetchone():
        # Databases from before run membership: one run per lead is all we know.
        conn.execute("INSERT OR IGNORE INTO run_leads (run_id, lead_id) "
                     "SELECT last_run_id, id FROM leads WHERE last_run_id IS NOT NULL")


def normalize_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits or None


# Statuses the pipeline sets by itself; qualify_all may reclassify them.
AUTO_STATUSES = ("new", "qualified", "has_website", "disqualified")
MANUAL_REASON = "set by hand"


def _join_run(conn: sqlite3.Connection, run_id, lead_id: int) -> None:
    if run_id is not None:
        conn.execute("INSERT OR IGNORE INTO run_leads (run_id, lead_id) VALUES (?,?)",
                     (int(run_id), int(lead_id)))


def _reset_if_changed(conn: sqlite3.Connection, old: sqlite3.Row, website, brand) -> None:
    """A refresh that changes website or brand sends an automatically
    classified lead back to 'new' so qualify_all reclassifies it. Statuses
    set by hand or by later pipeline stages are never touched."""
    if old["status"] not in AUTO_STATUSES or old["status_reason"] == MANUAL_REASON:
        return
    site_changed = (old["website"] or "") != (website or "")
    brand_changed = bool(brand) and (old["brand"] or "") != brand
    if (site_changed or brand_changed) and old["status"] != "new":
        conn.execute("UPDATE leads SET status='new', status_reason=NULL WHERE id=?",
                     (old["id"],))


def upsert_lead(conn: sqlite3.Connection, lead: dict) -> str:
    """Insert or refresh a lead. Returns 'inserted', 'updated' or 'duplicate'.

    Dedupes on place_id first, then on phone number (the same shop often has
    two listings). A refresh updates Places fields but never touches status,
    except that a changed website or brand on an automatically classified
    lead resets it to 'new'. Optional keys: city (the business's own town,
    kept if already set), area (the search-area label), brand, last_run_id
    (the lead joins that run's membership in run_leads).
    """
    ts = now_iso()
    phone = normalize_phone(lead.get("phone"))
    run_id = lead.get("last_run_id")
    row = conn.execute(
        "SELECT id, status, status_reason, website, brand FROM leads WHERE place_id = ?",
        (lead["place_id"],)
    ).fetchone()
    if row:
        conn.execute(
            """UPDATE leads SET name=?, phone=?, address=?, category=?, rating=?,
                   review_count=?, website=?, maps_url=?, fetched_at=?, updated_at=?,
                   city=COALESCE(city, ?), area=COALESCE(area, ?), brand=COALESCE(?, brand),
                   last_run_id=COALESCE(?, last_run_id)
               WHERE id=?""",
            (lead["name"], phone, lead.get("address"), lead.get("category"),
             lead.get("rating"), lead.get("review_count"), lead.get("website"),
             lead.get("maps_url"), ts, ts, lead.get("city"), lead.get("area"),
             lead.get("brand"), run_id, row["id"]),
        )
        _reset_if_changed(conn, row, lead.get("website"), lead.get("brand"))
        _join_run(conn, run_id, row["id"])
        return "updated"
    if phone:
        same = conn.execute(
            "SELECT id, status, status_reason, website, brand FROM leads WHERE phone = ?",
            (phone,)).fetchone()
        if same:
            # Same shop under another listing or source: only fill gaps.
            conn.execute(
                """UPDATE leads SET address=COALESCE(address, ?),
                       website=COALESCE(website, ?), rating=COALESCE(rating, ?),
                       review_count=COALESCE(review_count, ?),
                       city=COALESCE(city, ?), area=COALESCE(area, ?),
                       brand=COALESCE(brand, ?),
                       last_run_id=COALESCE(?, last_run_id), updated_at=?
                   WHERE id=?""",
                (lead.get("address"), lead.get("website"), lead.get("rating"),
                 lead.get("review_count"), lead.get("city"), lead.get("area"),
                 lead.get("brand"), run_id, ts, same["id"]),
            )
            _reset_if_changed(conn, same, same["website"] or lead.get("website"),
                              None if same["brand"] else lead.get("brand"))
            _join_run(conn, run_id, same["id"])
            return "duplicate"
    cur = conn.execute(
        """INSERT INTO leads (place_id, name, phone, address, category, rating,
               review_count, website, maps_url, niche, source, source_query,
               fetched_at, created_at, updated_at, city, area, brand, last_run_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (lead["place_id"], lead["name"], phone, lead.get("address"),
         lead.get("category"), lead.get("rating"), lead.get("review_count"),
         lead.get("website"), lead.get("maps_url"), lead.get("niche"),
         lead.get("source", "google"), lead.get("source_query"), ts, ts, ts,
         lead.get("city"), lead.get("area"), lead.get("brand"), run_id),
    )
    _join_run(conn, run_id, cur.lastrowid)
    return "inserted"


def add_leads_to_run(conn: sqlite3.Connection, run_id: int, source_query: str) -> int:
    """Put every lead saved by `source_query` into a run (used when a search
    cell is skipped because it was fetched recently)."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO run_leads (run_id, lead_id) "
        "SELECT ?, id FROM leads WHERE source_query = ?", (int(run_id), source_query))
    return cur.rowcount


def record_api_call(conn: sqlite3.Connection, sku: str, query: str) -> None:
    conn.execute(
        "INSERT INTO api_calls (sku, query, called_at) VALUES (?,?,?)",
        (sku, query, now_iso()),
    )
    conn.commit()


def api_calls_since(conn: sqlite3.Connection, since_iso: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM api_calls WHERE called_at >= ?", (since_iso,)
    ).fetchone()[0]


def status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM leads GROUP BY status ORDER BY n DESC"
    ).fetchall()
    return {r["status"]: r["n"] for r in rows}


def prune_places_content(conn: sqlite3.Connection, older_than_iso: str) -> int:
    """Blank Google Places fields fetched before the cutoff. Keeps place_id,
    name, status and anything we added ourselves. OpenStreetMap rows are
    left alone: their licence (ODbL) allows keeping them."""
    sets = ", ".join(f"{c}=NULL" for c in PLACES_CONTENT_COLUMNS)
    cur = conn.execute(
        f"UPDATE leads SET {sets}, fetched_at=NULL, updated_at=? "
        "WHERE source = 'google' AND fetched_at IS NOT NULL AND fetched_at < ?",
        (now_iso(), older_than_iso),
    )
    conn.commit()
    return cur.rowcount


def record_search(conn: sqlite3.Connection, query: str, cell: str,
                  results: int, saturated: bool) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO searches (query, cell, results, saturated, searched_at) "
        "VALUES (?,?,?,?,?)",
        (query, cell, results, int(saturated), now_iso()),
    )
    conn.commit()


def recent_search(conn: sqlite3.Connection, query: str, cell: str,
                  since_iso: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT results, saturated FROM searches "
        "WHERE query=? AND cell=? AND searched_at >= ?",
        (query, cell, since_iso),
    ).fetchone()


# ---------------------------------------------------------------- app queries

# Filter keys accepted by query_leads / all_matching_leads. All optional.
LEAD_FILTERS = {
    "status": "status name or comma-separated list (or a list)",
    "niche": "niche key, exact (case-insensitive)",
    "city": 'town or search area, exact or its name before the comma ("Chicago" matches "Chicago, IL")',
    "source": "google | osm",
    "website": "none (qualified, or new with no website) | has (real site) | any",
    "has_phone": "true -> phone present, false -> no phone, empty -> either",
    "q": "text search on name, address, phone, category, notes",
    "run_id": "leads found or refreshed by that run (run_leads)",
}

# Sort key -> SQL expression. Only these are ever put into SQL.
SORT_COLUMNS = {
    "name": "name COLLATE NOCASE",
    "city": "city COLLATE NOCASE",
    "niche": "niche COLLATE NOCASE",
    "status": "status",
    "phone": "phone",
    "rating": "rating",
    "review_count": "review_count",
    "created_at": "created_at",
    "updated_at": "updated_at",
    "source": "source",
}

_TRUE = {"1", "true", "yes", "on", "y", "t"}
_FALSE = {"0", "false", "no", "off", "n", "f"}
# "No website": qualified (no site, or only a social/directory page), or a
# brand-new lead with no website at all. Never a chain (disqualified), a lead
# with a real site, or anyone already contacted/opted out.
_WEBSITE_NONE_SQL = ("(status = 'qualified' OR "
                     "(status = 'new' AND (website IS NULL OR website = '')))")
# A real website: not qualified (social-only), not a chain.
_WEBSITE_HAS_SQL = ("(website IS NOT NULL AND website <> '' "
                    "AND status NOT IN ('qualified', 'disqualified'))")


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        items = [str(v) for v in value]
    else:
        items = str(value).split(",")
    return [i.strip() for i in items if i and i.strip()]


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _bool_filter(value) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    v = str(value).strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    return None


def _where(filters: dict | None, *, include_opted_out: bool = False) -> tuple[str, list]:
    """WHERE clause for the filters. Opted-out leads (the suppression list)
    are never returned unless the status filter names opted_out, or the
    caller passes include_opted_out (status counts)."""
    f = filters or {}
    clauses: list[str] = []
    params: list = []
    statuses = _as_list(f.get("status"))
    if statuses:
        clauses.append(f"status IN ({','.join('?' * len(statuses))})")
        params += statuses
    if "opted_out" not in statuses and not include_opted_out:
        clauses.append("status <> 'opted_out'")
    niches = _as_list(f.get("niche"))
    if niches:
        clauses.append(f"lower(niche) IN ({','.join('?' * len(niches))})")
        params += [n.lower() for n in niches]
    city = (f.get("city") or "").strip() if isinstance(f.get("city"), str) else ""
    if city:
        clauses.append("(city = ? COLLATE NOCASE OR city LIKE ? ESCAPE '\\' "
                       "OR area = ? COLLATE NOCASE OR area LIKE ? ESCAPE '\\')")
        params += [city, _like_escape(city) + ",%"] * 2
    sources = _as_list(f.get("source"))
    if sources:
        clauses.append(f"source IN ({','.join('?' * len(sources))})")
        params += [s.lower() for s in sources]
    website = (str(f.get("website") or "any")).strip().lower()
    if website == "none":
        clauses.append(_WEBSITE_NONE_SQL)
    elif website == "has":
        clauses.append(_WEBSITE_HAS_SQL)
    has_phone = _bool_filter(f.get("has_phone"))
    if has_phone is True:
        clauses.append("(phone IS NOT NULL AND phone <> '')")
    elif has_phone is False:
        clauses.append("(phone IS NULL OR phone = '')")
    q = str(f.get("q") or "").strip()
    if q:
        like = "%" + _like_escape(q) + "%"
        parts = ["name LIKE ? ESCAPE '\\'", "address LIKE ? ESCAPE '\\'",
                 "category LIKE ? ESCAPE '\\'", "notes LIKE ? ESCAPE '\\'",
                 "city LIKE ? ESCAPE '\\'", "phone LIKE ? ESCAPE '\\'"]
        params += [like] * len(parts)
        digits = re.sub(r"\D", "", q)
        if len(digits) >= 3:
            parts.append("phone LIKE ?")
            params.append(f"%{digits}%")
        clauses.append("(" + " OR ".join(parts) + ")")
    run_id = f.get("run_id")
    if run_id not in (None, ""):
        try:
            rid = int(run_id)
        except (TypeError, ValueError):
            clauses.append("0")  # not a run id: matches nothing
        else:
            clauses.append("id IN (SELECT lead_id FROM run_leads WHERE run_id = ?)")
            params.append(rid)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def _lead_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    pid = d.get("place_id") or ""
    d["osm_url"] = ("https://www.openstreetmap.org/" + pid[4:]) if pid.startswith("osm:") else None
    # OSM rows with no website tag may still have a site: someone checks by hand.
    d["unverified"] = bool(d.get("source") == "osm" and d.get("status") == "qualified"
                           and not d.get("website"))
    return d


def _order(sort: str, direction: str) -> str:
    expr = SORT_COLUMNS.get(sort or "name", SORT_COLUMNS["name"])
    dirn = "DESC" if str(direction).lower() == "desc" else "ASC"
    col = expr.split()[0]
    # Empty values last either way, then a stable tiebreak.
    return f" ORDER BY ({col} IS NULL OR {col} = '') ASC, {expr} {dirn}, id ASC"


def query_leads(conn: sqlite3.Connection, filters: dict | None, *, sort: str = "name",
                direction: str = "asc", limit: int | None = 100,
                offset: int = 0) -> tuple[list[dict], int]:
    """One page of leads matching the filters, and the total match count."""
    where, params = _where(filters)
    total = conn.execute(f"SELECT COUNT(*) FROM leads{where}", params).fetchone()[0]
    sql = f"SELECT * FROM leads{where}{_order(sort, direction)}"
    page_params = list(params)
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        page_params += [max(1, min(int(limit), 10000)), max(0, int(offset or 0))]
    rows = [_lead_dict(r) for r in conn.execute(sql, page_params)]
    return rows, total


def all_matching_leads(conn: sqlite3.Connection, filters: dict | None, *,
                       sort: str = "name", direction: str = "asc") -> list[dict]:
    """Every lead matching the filters (for export), no paging."""
    return query_leads(conn, filters, sort=sort, direction=direction, limit=None)[0]


def get_lead(conn: sqlite3.Connection, lead_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM leads WHERE id = ?", (int(lead_id),)).fetchone()
    return _lead_dict(row) if row else None


_FACETS = (("statuses", "status", "status"), ("niches", "niche", "niche"),
           ("cities", "COALESCE(NULLIF(area, ''), city)", "city"),
           ("sources", "source", "source"))


def facets(conn: sqlite3.Connection, filters: dict | None = None) -> dict:
    """Counts per status, niche, city (search area) and source, for filter
    dropdowns. With `filters`, each facet's counts honour every other filter
    but not its own, so the status counts ignore the status filter."""
    out = {}
    for key, expr, filter_key in _FACETS:
        others = {k: v for k, v in (filters or {}).items() if k != filter_key}
        where, params = _where(others, include_opted_out=(key == "statuses"))
        sep = " AND " if where else " WHERE "
        rows = conn.execute(
            f"SELECT {expr} AS v, COUNT(*) AS n FROM leads{where}{sep}"
            f"{expr} IS NOT NULL AND {expr} <> '' GROUP BY v ORDER BY n DESC, v",
            params).fetchall()
        out[key] = {r["v"]: r["n"] for r in rows}
    return out


def stats(conn: sqlite3.Connection) -> dict:
    """Headline numbers for the app."""
    month_start = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    return {
        "total": conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0],
        "statuses": status_counts(conn),
        "runs": conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0],
        "places_calls_this_month": api_calls_since(conn, month_start),
    }


def update_lead(conn: sqlite3.Connection, lead_id: int, *, status: str | None = None,
                notes: str | None = None) -> dict | None:
    """Change a lead's status and/or notes. Returns the row, or None if missing.
    Raises ValueError for an unknown status."""
    if status is not None and status not in LEAD_STATUSES:
        raise ValueError(f"unknown status {status!r}; use one of {', '.join(LEAD_STATUSES)}")
    if get_lead(conn, lead_id) is None:
        return None
    sets, params = [], []
    if status is not None:
        sets += ["status = ?", "status_reason = ?"]
        params += [status, "set by hand"]
    if notes is not None:
        sets.append("notes = ?")
        params.append(str(notes))
    if sets:
        sets.append("updated_at = ?")
        params += [now_iso(), int(lead_id)]
        conn.execute(f"UPDATE leads SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit()
    return get_lead(conn, lead_id)


# ---------------------------------------------------------------- runs

RUN_FIELDS = ("query", "niche", "city", "source", "website", "require_phone", "status",
              "message", "found", "new", "qualified", "summary", "started_at",
              "finished_at")


def _run_values(fields: dict) -> dict:
    bad = set(fields) - set(RUN_FIELDS)
    if bad:
        raise ValueError(f"unknown run fields: {', '.join(sorted(bad))}")
    out = dict(fields)
    if "summary" in out and not isinstance(out["summary"], (str, type(None))):
        out["summary"] = json.dumps(out["summary"])
    if "require_phone" in out:
        out["require_phone"] = int(bool(out["require_phone"]))
    return out


def create_run(conn: sqlite3.Connection, **fields) -> int:
    vals = _run_values(fields)
    vals.setdefault("status", "running")
    vals.setdefault("started_at", now_iso())
    cols = list(vals)  # every name checked against RUN_FIELDS above
    cur = conn.execute(
        f"INSERT INTO runs ({', '.join(f'[{c}]' for c in cols)}) "
        f"VALUES ({', '.join('?' * len(cols))})", [vals[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def update_run(conn: sqlite3.Connection, run_id: int, **fields) -> None:
    vals = _run_values(fields)
    if not vals:
        return
    conn.execute(f"UPDATE runs SET {', '.join(f'[{c}] = ?' for c in vals)} WHERE id = ?",
                 [*vals.values(), int(run_id)])
    conn.commit()


def finish_run(conn: sqlite3.Connection, run_id: int, **fields) -> None:
    """Mark a run finished (status 'done' unless given) and store counts."""
    fields.setdefault("status", "done")
    fields.setdefault("finished_at", now_iso())
    update_run(conn, run_id, **fields)


def _run_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["require_phone"] = bool(d.get("require_phone"))
    try:
        d["summary"] = json.loads(d["summary"]) if d.get("summary") else None
    except ValueError:
        d["summary"] = None
    return d


def get_run(conn: sqlite3.Connection, run_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM runs WHERE id = ?", (int(run_id),)).fetchone()
    return _run_dict(row) if row else None


def list_runs(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?",
                        (max(1, int(limit)),)).fetchall()
    return [_run_dict(r) for r in rows]


# ---------------------------------------------------------------- geocache

def geocache_get(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM geocache WHERE key = ?", (key,)).fetchone()


def geocache_put(conn: sqlite3.Connection, key: str, display: str, south: float,
                 west: float, north: float, east: float, source: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO geocache (key, display, south, west, north, east, source, "
        "created_at) VALUES (?,?,?,?,?,?,?,?)",
        (key, display, south, west, north, east, source, now_iso()))
    conn.commit()


# ---------------------------------------------------------------- regions

MAX_REGION_NAME = 60


class DuplicateRegion(ValueError):
    """A region with that name already exists."""


def _region_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    try:
        d["counties"] = [str(x) for x in json.loads(d["counties"])]
    except ValueError:
        d["counties"] = []
    return d


def _clean_region(name, counties) -> tuple[str, list[str]]:
    from autosite import counties as cmod
    name = " ".join(str(name or "").split())
    if not name or len(name) > MAX_REGION_NAME:
        raise ValueError(f"Give the region a name of 1 to {MAX_REGION_NAME} characters.")
    codes = cmod.normalize_fips(counties if counties is not None else [])
    if not codes:
        raise ValueError("Pick at least one county for the region.")
    if len(codes) > cmod.MAX_REGION_COUNTIES:
        raise ValueError(f"Pick at most {cmod.MAX_REGION_COUNTIES} counties for a region.")
    return name, codes


def list_regions(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM regions ORDER BY name COLLATE NOCASE").fetchall()
    return [_region_dict(r) for r in rows]


def get_region(conn: sqlite3.Connection, region_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM regions WHERE id = ?", (int(region_id),)).fetchone()
    return _region_dict(row) if row else None


def create_region(conn: sqlite3.Connection, name: str, counties: list[str]) -> dict:
    name, codes = _clean_region(name, counties)
    ts = now_iso()
    try:
        cur = conn.execute(
            "INSERT INTO regions (name, counties, created_at, updated_at) VALUES (?,?,?,?)",
            (name, json.dumps(codes), ts, ts))
    except sqlite3.IntegrityError:
        raise DuplicateRegion(f"You already have a region called \"{name}\". "
                         "Pick another name.") from None
    conn.commit()
    return get_region(conn, cur.lastrowid)


def update_region(conn: sqlite3.Connection, region_id: int, name: str | None = None,
                  counties: list[str] | None = None) -> dict | None:
    """None when there is no such region."""
    old = get_region(conn, region_id)
    if old is None:
        return None
    new_name, codes = _clean_region(old["name"] if name is None else name,
                                    old["counties"] if counties is None else counties)
    try:
        conn.execute("UPDATE regions SET name=?, counties=?, updated_at=? WHERE id=?",
                     (new_name, json.dumps(codes), now_iso(), int(region_id)))
    except sqlite3.IntegrityError:
        raise DuplicateRegion(f"You already have a region called \"{new_name}\". "
                         "Pick another name.") from None
    conn.commit()
    return get_region(conn, region_id)


def delete_region(conn: sqlite3.Connection, region_id: int) -> bool:
    cur = conn.execute("DELETE FROM regions WHERE id = ?", (int(region_id),))
    conn.commit()
    return cur.rowcount > 0
