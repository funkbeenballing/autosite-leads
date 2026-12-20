import itertools

import pytest

from autosite import db
from autosite.cli import main
from autosite.finder import Budget, find
from autosite.places import BBox, search_text
from autosite.qualify import chain_match, classify, qualify_all, website_is_real

_ids = itertools.count(1)


def make_place(name=None, website=None, phone=None, status="OPERATIONAL", pid=None):
    n = next(_ids)
    return {
        "id": pid or f"place{n}",
        "displayName": {"text": name or f"Shop {n}"},
        "formattedAddress": f"{n} Main St, Milwaukee, WI",
        "nationalPhoneNumber": phone or f"(414) 555-{n:04d}",
        "websiteUri": website,
        "rating": 4.5,
        "userRatingCount": n,
        "primaryTypeDisplayName": {"text": "Auto repair shop"},
        "businessStatus": status,
    }


class FakePlaces:
    """Returns `per_query` places for each fresh query, paged 20 at a time."""

    def __init__(self, per_query=25):
        self.per_query = per_query
        self.calls = []

    def __call__(self, body):
        self.calls.append(body)
        page = int(body.get("pageToken", "0"))
        if page == 0:
            self.current = [make_place() for _ in range(self.per_query)]
        chunk = self.current[page * 20:(page + 1) * 20]
        out = {"places": chunk}
        if (page + 1) * 20 < len(self.current):
            out["nextPageToken"] = str(page + 1)
        return out


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


def budget(conn, max_requests=100, daily=100, monthly=900):
    return Budget(conn, max_requests=max_requests, daily_limit=daily, monthly_limit=monthly)


# --- T1 ---------------------------------------------------------------------

def test_init_creates_db(tmp_path, monkeypatch):
    path = tmp_path / "data" / "leads.db"
    monkeypatch.setenv("AUTOSITE_DB", str(path))
    assert main(["init"]) == 0
    c = db.connect(path)
    cols = {r["name"] for r in c.execute("PRAGMA table_info(leads)")}
    assert {"id", "name", "phone", "address", "category", "rating", "review_count",
            "website", "status", "created_at"} <= cols


# --- T2 ---------------------------------------------------------------------

def test_search_follows_pages_and_flags_saturation():
    fake = FakePlaces(per_query=70)
    places, saturated = search_text(fake, "auto repair in X")
    assert len(places) == 60 and saturated
    assert len(fake.calls) == 3

    fake = FakePlaces(per_query=25)
    places, saturated = search_text(fake, "auto repair in X")
    assert len(places) == 25 and not saturated


def test_page_requests_repeat_the_original_parameters():
    fake = FakePlaces(per_query=45)
    search_text(fake, "q", bbox=BBox(1, 2, 3, 4), included_type="car_repair")
    first, second = fake.calls[0], fake.calls[1]
    assert second["pageToken"] == "1"
    assert {k: v for k, v in second.items() if k != "pageToken"} == first
    assert first["strictTypeFiltering"] is True


def test_find_saves_50_plus_leads_and_dedupes(conn):
    fake = FakePlaces(per_query=10)
    r = find(conn, fake, niche="auto repair", city="Milwaukee, WI", budget=budget(conn))
    assert r.cells_searched == 12            # 4x3 grid
    assert r.inserted == 120
    assert conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] >= 50
    assert r.requests == conn.execute("SELECT COUNT(*) FROM api_calls").fetchone()[0]


def test_saturated_cells_are_split(conn):
    calls = {"n": 0}
    inner = FakePlaces(per_query=70)

    def transport(body):
        # Only the very first cell is dense.
        if "pageToken" not in body:
            calls["n"] += 1
            inner.per_query = 70 if calls["n"] == 1 else 5
        return inner(body)

    r = find(conn, transport, niche="auto repair", city="Milwaukee, WI",
             budget=budget(conn), grid=(1, 1))
    assert r.cells_split == 1
    assert r.cells_searched == 5


def test_duplicates_by_place_id_and_phone(conn):
    a = make_place(name="Al's Garage", pid="dup", phone="(414) 555-1111")
    b = make_place(name="Al's Garage", pid="dup", phone="(414) 555-1111")
    c = make_place(name="Al's Garage LLC", pid="other", phone="+1 414-555-1111")

    def transport(body):
        return {"places": [a, b, c]}

    r = find(conn, transport, niche="auto repair", city="Nowhere, ZZ", budget=budget(conn))
    assert r.inserted == 1 and r.updated == 1 and r.duplicates == 1


def test_refresh_keeps_status(conn):
    p = make_place(pid="keep")
    find(conn, lambda b: {"places": [p]}, niche="auto repair", city="Nowhere, ZZ",
         budget=budget(conn))
    conn.execute("UPDATE leads SET status='contacted' WHERE place_id='keep'")
    find(conn, lambda b: {"places": [p]}, niche="auto repair", city="Nowhere, ZZ",
         budget=budget(conn))
    assert conn.execute("SELECT status FROM leads").fetchone()[0] == "contacted"


def test_closed_places_skipped(conn):
    places = [make_place(status="CLOSED_PERMANENTLY"), make_place()]
    r = find(conn, lambda b: {"places": places}, niche="auto repair",
             city="Nowhere, ZZ", budget=budget(conn))
    assert r.inserted == 1 and r.skipped_closed == 1


def test_budget_stops_run_and_persists(conn):
    fake = FakePlaces(per_query=10)
    r = find(conn, fake, niche="auto repair", city="Milwaukee, WI",
             budget=budget(conn, max_requests=5))
    assert r.requests == 5 and r.stopped_early
    assert len(fake.calls) == 5
    # The daily cap counts calls already made today, across runs.
    r2 = find(conn, fake, niche="auto repair", city="Milwaukee, WI",
              budget=budget(conn, daily=7))
    assert r2.requests == 2


def test_find_without_key_fails_cleanly(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOSITE_DB", str(tmp_path / "x.db"))
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "")
    assert main(["find", "--source", "google", "--niche", "auto repair",
                 "--city", "Milwaukee, WI"]) == 2
    assert "GOOGLE_PLACES_API_KEY" in capsys.readouterr().err


# --- T3 ---------------------------------------------------------------------

@pytest.mark.parametrize("url,real", [
    (None, False), ("", False),
    ("https://www.facebook.com/alsgarage", False),
    ("http://m.facebook.com/alsgarage", False),
    ("https://www.yelp.com/biz/als", False),
    ("https://als-garage.business.site/", False),
    ("https://alsgarage.com", True),
    ("alsgarage.com", True),
])
def test_website_is_real(url, real):
    assert website_is_real(url) is real


@pytest.mark.parametrize("name,chain", [
    ("Midas", True), ("Jiffy Lube #123", True), ("Russ Darrow Toyota", True),
    ("Toyota of Milwaukee", True), ("Joe's Honda & Toyota Repair", False),
    ("Griffin's Auto Repair", False), ("Enterprise Auto Service", False),
    ("Bay View Auto Clinic", False), ("Sam's Garage", False),
])
def test_chain_match(name, chain):
    assert (chain_match(name) is not None) is chain


def test_qualify_counts(conn):
    rows = [("A", None), ("B", "https://facebook.com/b"), ("C", "https://c.com"), ("Midas", None)]
    for i, (name, site) in enumerate(rows):
        db.upsert_lead(conn, {"place_id": str(i), "name": name, "website": site,
                              "phone": f"414555000{i}"})
    assert qualify_all(conn) == {"qualified": 2, "has_website": 1, "disqualified": 1}
    assert db.status_counts(conn)["qualified"] == 2
    assert classify("A", None) == ("qualified", "no website")


def test_prune_clears_old_places_content(conn):
    db.upsert_lead(conn, {"place_id": "p", "name": "A", "phone": "4145550000",
                          "website": "https://a.com"})
    conn.execute("UPDATE leads SET fetched_at='2000-01-01T00:00:00+00:00', status='qualified'")
    assert db.prune_places_content(conn, "2020-01-01T00:00:00+00:00") == 1
    row = conn.execute("SELECT * FROM leads").fetchone()
    assert row["phone"] is None and row["place_id"] == "p" and row["status"] == "qualified"


def test_rerun_resumes_where_cap_stopped(conn):
    fake = FakePlaces(per_query=10)
    r1 = find(conn, fake, niche="auto repair", city="Milwaukee, WI",
              budget=budget(conn, max_requests=5))
    assert r1.cells_searched == 5
    r2 = find(conn, fake, niche="auto repair", city="Milwaukee, WI", budget=budget(conn))
    assert r2.cells_skipped == 5 and r2.cells_searched == 7
    assert conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 120
    r3 = find(conn, fake, niche="auto repair", city="Milwaukee, WI", budget=budget(conn),
              fresh_days=0)
    assert r3.cells_searched == 12


def test_pages_fetched_before_cap_are_kept(conn):
    fake = FakePlaces(per_query=70)
    r = find(conn, fake, niche="auto repair", city="Milwaukee, WI",
             budget=budget(conn, max_requests=2), grid=(1, 1))
    assert r.requests == 2 and r.inserted == 40
    # The unfinished cell is not marked done, so the next run redoes it.
    assert conn.execute("SELECT COUNT(*) FROM searches").fetchone()[0] == 0
