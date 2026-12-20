"""Run membership, website/suppression filters, refresh resets, facets, pragmas."""

import pytest

from autosite import db
from autosite.finder import Budget, find, town_from_address
from autosite.qualify import qualify_all
from autosite.places import BBox


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


def lead(pid, **kw):
    base = {"place_id": pid, "name": f"Biz {pid}", "niche": "restaurants", "source": "osm"}
    base.update(kw)
    return base


# ---------------------------------------------------------------- item 2

def test_website_filter_one_lead_per_status(conn):
    spec = {
        "new_nosite": ("new", None), "new_site": ("new", "https://a.example"),
        "qualified": ("qualified", None), "qualified_fb": ("qualified", "https://facebook.com/x"),
        "has": ("has_website", "https://b.example"), "chain": ("disqualified", None),
        "chain_site": ("disqualified", "https://c.example"),
        "built": ("site_built", None), "contacted": ("contacted", None),
        "won": ("won", None), "lost": ("lost", None), "opted": ("opted_out", None),
        "opted_site": ("opted_out", "https://d.example"),
    }
    for pid, (status, site) in spec.items():
        db.upsert_lead(conn, lead(pid, website=site))
        conn.execute("UPDATE leads SET status=? WHERE place_id=?", (status, pid))
    names = lambda f: {r["place_id"] for r in db.query_leads(conn, f)[0]}  # noqa: E731
    assert names({"website": "none"}) == {"new_nosite", "qualified", "qualified_fb"}
    assert names({"website": "has"}) == {"new_site", "has"}
    assert names({}) == set(spec) - {"opted", "opted_site"}
    assert names({"website": "any"}) == set(spec) - {"opted", "opted_site"}
    # Only an explicit status filter reveals opted-out leads.
    assert names({"status": "opted_out"}) == {"opted", "opted_site"}
    assert names({"status": "opted_out,qualified", "website": "none"}) == {"qualified", "qualified_fb"}
    assert names({"q": "Biz"}) == set(spec) - {"opted", "opted_site"}
    assert {r["place_id"] for r in db.all_matching_leads(conn, {"website": "none"})} \
        == {"new_nosite", "qualified", "qualified_fb"}


# ---------------------------------------------------------------- item 3

def test_run_membership_all_three_paths(conn):
    db.upsert_lead(conn, lead("a", phone="414-555-0001", last_run_id=1))        # insert
    db.upsert_lead(conn, lead("a", phone="414-555-0001", last_run_id=2))        # update
    db.upsert_lead(conn, lead("b", phone="414-555-0001", last_run_id=3))        # phone dup
    db.upsert_lead(conn, lead("c", last_run_id=3))
    db.upsert_lead(conn, lead("d"))                                             # no run
    for rid, n in ((1, 1), (2, 1), (3, 2), (4, 0)):
        assert db.query_leads(conn, {"run_id": rid})[1] == n, rid
    assert conn.execute("SELECT COUNT(*) FROM run_leads").fetchone()[0] == 4


def test_run_leads_backfilled_from_last_run_id(tmp_path):
    path = tmp_path / "old.db"
    c = db.connect(path)
    db.init_db(c)
    db.upsert_lead(c, lead("a", last_run_id=7))
    c.execute("DELETE FROM run_leads")
    c.execute("DROP TABLE run_leads")
    c.commit()
    db.init_db(c)
    assert db.query_leads(c, {"run_id": 7})[1] == 1


def test_area_backfilled_from_old_city(tmp_path):
    c = db.connect(tmp_path / "old.db")
    db.init_db(c)
    db.upsert_lead(c, lead("a", city="Chicago, IL"))
    c.execute("DROP INDEX idx_leads_area")
    c.execute("ALTER TABLE leads DROP COLUMN area")
    c.commit()
    db.init_db(c)
    assert c.execute("SELECT area FROM leads").fetchone()[0] == "Chicago, IL"


def test_skipped_fresh_cell_still_joins_run(conn):
    place = {"id": "g1", "displayName": {"text": "Joe's"}, "formattedAddress":
             "1 Main St, Evanston, IL 60201, USA", "nationalPhoneNumber": "(847) 555-0101",
             "businessStatus": "OPERATIONAL"}
    calls = []

    def transport(body):
        calls.append(body)
        return {"places": [place]}
    bbox = BBox(41.8, -87.7, 41.9, -87.6)
    b = lambda: Budget(conn, max_requests=50, daily_limit=50, monthly_limit=900)  # noqa: E731
    r1, r2 = db.create_run(conn, query="a"), db.create_run(conn, query="b")
    find(conn, transport, niche="restaurants", city="Chicago, IL", budget=b(), bbox=bbox,
         grid=(1, 1), run_id=r1)
    n = len(calls)
    res = find(conn, transport, niche="restaurants", city="Chicago, IL", budget=b(),
               bbox=bbox, grid=(1, 1), run_id=r2)
    assert len(calls) == n and res.cells_skipped == 1  # no new billable request
    assert db.query_leads(conn, {"run_id": r1})[1] == 1
    assert db.query_leads(conn, {"run_id": r2})[1] == 1


# ---------------------------------------------------------------- item 6

def test_refresh_with_new_website_reclassifies(conn):
    db.upsert_lead(conn, lead("a", name="Joe Cafe"))
    qualify_all(conn)
    assert conn.execute("SELECT status FROM leads").fetchone()[0] == "qualified"
    db.upsert_lead(conn, lead("a", name="Joe Cafe", website="https://joescafe.com"))
    assert conn.execute("SELECT status FROM leads").fetchone()[0] == "new"
    qualify_all(conn)
    assert conn.execute("SELECT status FROM leads").fetchone()[0] == "has_website"
    # Unchanged refresh leaves it alone.
    db.upsert_lead(conn, lead("a", name="Joe Cafe", website="https://joescafe.com"))
    assert conn.execute("SELECT status FROM leads").fetchone()[0] == "has_website"


def test_refresh_with_new_brand_reclassifies_chain_status(conn):
    db.upsert_lead(conn, lead("a", name="Joe Cafe"))
    qualify_all(conn)
    db.upsert_lead(conn, lead("a", name="Joe Cafe", brand="BigCo"))
    qualify_all(conn)
    row = conn.execute("SELECT status FROM leads").fetchone()
    assert row[0] == "disqualified"
    # ...and a website removal on an automatic chain flips back to new.
    db.upsert_lead(conn, lead("a", name="Joe Cafe", brand="BigCo", website="https://x.example"))
    assert conn.execute("SELECT status FROM leads").fetchone()[0] == "new"


def test_manual_and_later_statuses_are_never_reset(conn):
    for pid, status in (("m", "qualified"), ("c", "contacted"), ("w", "won"),
                        ("o", "opted_out"), ("s", "site_built")):
        db.upsert_lead(conn, lead(pid))
        conn.execute("UPDATE leads SET status=? WHERE place_id=?", (status, pid))
    conn.execute("UPDATE leads SET status_reason='set by hand' WHERE place_id='m'")
    conn.execute("UPDATE leads SET status='disqualified', status_reason='set by hand' "
                 "WHERE place_id='o'")
    conn.execute("UPDATE leads SET status='opted_out' WHERE place_id='o'")
    for pid in "mcwos":
        db.upsert_lead(conn, lead(pid, website="https://new.example", brand="B"))
    got = dict(conn.execute("SELECT place_id, status FROM leads").fetchall())
    assert got == {"m": "qualified", "c": "contacted", "w": "won", "o": "opted_out",
                   "s": "site_built"}


def test_phone_duplicate_gaining_website_resets(conn):
    db.upsert_lead(conn, lead("a", phone="4145550101"))
    qualify_all(conn)
    assert db.upsert_lead(conn, lead("b", phone="4145550101", website="https://z.example")) \
        == "duplicate"
    assert conn.execute("SELECT status FROM leads").fetchone()[0] == "new"


# ---------------------------------------------------------------- item 7

def test_pragmas(tmp_path):
    c = db.connect(tmp_path / "x.db")
    db.init_db(c)
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert c.execute("PRAGMA synchronous").fetchone()[0] == 1   # NORMAL
    assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 15000
    m = db.connect(":memory:")
    db.init_db(m)
    assert m.execute("PRAGMA journal_mode").fetchone()[0] == "memory"
    assert m.execute("PRAGMA busy_timeout").fetchone()[0] == 15000


# ---------------------------------------------------------------- item 8

def test_town_from_address():
    f = town_from_address
    assert f("123 Main St, Evanston, IL 60201, USA") == "Evanston"
    assert f("1 A St, Suite 5, Oak Park, IL 60301, USA") == "Oak Park"
    assert f("Chicago, IL 60601, USA") == "Chicago"
    assert f("123 Main St, IL 60201, USA") is None
    assert f("somewhere") is None and f(None) is None


def test_city_filter_matches_town_or_area_and_facets_use_area(conn):
    db.upsert_lead(conn, lead("a", city="Evanston", area="Chicago, IL"))
    db.upsert_lead(conn, lead("b", city="Chicago", area="Chicago, IL"))
    db.upsert_lead(conn, lead("c", city="Madison, WI"))          # no area: falls back
    n = lambda city: db.query_leads(conn, {"city": city})[1]  # noqa: E731
    assert n("Chicago") == 2 and n("Chicago, IL") == 2 and n("evanston") == 1
    assert n("Madison") == 1
    assert db.facets(conn)["cities"] == {"Chicago, IL": 2, "Madison, WI": 1}


# ---------------------------------------------------------------- item 10

def test_facets_honour_other_filters(conn):
    rows = [("a", "restaurants", "osm", "qualified"), ("b", "restaurants", "osm", "has_website"),
            ("c", "plumbers", "osm", "qualified"), ("d", "plumbers", "google", "qualified"),
            ("e", "plumbers", "osm", "opted_out")]
    for pid, niche, src, status in rows:
        db.upsert_lead(conn, lead(pid, niche=niche, source=src, city="X", area="X, IL"))
        conn.execute("UPDATE leads SET status=? WHERE place_id=?", (status, pid))
    plain = db.facets(conn)
    assert plain["niches"] == {"plumbers": 2, "restaurants": 2}   # opted-out hidden
    assert plain["statuses"]["opted_out"] == 1                    # but countable
    f = db.facets(conn, {"niche": "plumbers", "status": "qualified"})
    assert f["statuses"] == {"qualified": 2, "opted_out": 1}      # ignores status filter
    assert f["niches"] == {"restaurants": 1, "plumbers": 2}       # ignores niche filter
    assert f["sources"] == {"google": 1, "osm": 1}                # honours both others
    assert f["cities"] == {"X, IL": 2}
    g = db.facets(conn, {"source": "google", "website": "none"})
    assert g["niches"] == {"plumbers": 1} and g["sources"] == {"osm": 2, "google": 1}
