from dataclasses import dataclass
from pathlib import Path

import pytest

from autosite import db, osm
from autosite.geocode import GeocodeError
from autosite.nlq import parse_query
from autosite.qualify import chain_match, classify
from autosite.service import run_search


@dataclass(frozen=True)
class S:
    api_key: str = ""
    db_path: Path = Path(":memory:")
    daily_limit: int = 32
    monthly_limit: int = 900


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


def el(i, **tags):
    return {"type": "node", "id": i, "lat": 30.3, "lon": -97.7, "tags": tags}


class FakeOverpass:
    def __init__(self, elements):
        self.elements, self.queries = elements, []

    def __call__(self, q):
        self.queries.append(q)
        return {"elements": self.elements}


AUSTIN = [{"boundingbox": ["30.0987", "30.5168", "-97.9384", "-97.5605"],
           "display_name": "Austin, Travis County, Texas, United States"}]

PLUMBERS = [
    el(1, name="Lone Star Plumbing", phone="512-555-0001", craft="plumber"),
    el(2, name="Pipe Pros", website="https://pipepros.example", craft="plumber"),
    el(3, name="Roto-Rooter", phone="512-555-0003", craft="plumber"),
    el(4, name="Quick Drain", brand="Mr. Drain", craft="plumber"),
    el(5, name="Gone Plumbing", **{"disused:craft": "plumber"}),
    el(6, name="No Phone Plumbing", craft="plumber"),
]


def test_osm_search_end_to_end(conn):
    run_id = db.create_run(conn, query="plumbers in Austin TX")
    over = FakeOverpass(PLUMBERS)
    logs = []
    s = run_search(conn, S(), parse_query("plumbers in Austin TX with phone numbers"),
                   run_id=run_id, osm_transport=over, geo_transport=lambda url: AUSTIN,
                   log=logs.append)
    assert s["source"] == "osm" and s["area"] == "Austin, TX"
    assert s["found"] == 5 and s["new"] == 5 and s["skipped_closed"] == 1
    assert s["qualified"] == 2 and s["has_website"] == 1 and s["disqualified"] == 2
    assert s["matching"] == 1  # qualified/no website AND has a phone
    assert "unverified" in s["note"]
    assert s["filters"] == {"run_id": run_id, "website": "none", "has_phone": True}
    assert '["craft"="plumber"]' in over.queries[0] and "30.0987" in over.queries[0]
    rows, total = db.query_leads(conn, {"run_id": run_id})
    assert total == 5 and {r["city"] for r in rows} == {"Austin, TX"}
    brand = next(r for r in rows if r["name"] == "Quick Drain")
    assert brand["status"] == "disqualified" and brand["status_reason"] == \
        "chain or franchise (Mr. Drain)"
    assert logs and logs[-1].startswith("Done")


def test_second_run_keeps_earlier_runs_leads(conn):
    geo = lambda url: AUSTIN  # noqa: E731
    over = FakeOverpass(PLUMBERS)
    r1 = db.create_run(conn, query="a")
    run_search(conn, S(), parse_query("plumbers in austin tx"), run_id=r1,
               osm_transport=over, geo_transport=geo)
    r2 = db.create_run(conn, query="b")
    s = run_search(conn, S(), parse_query("plumbers in austin tx"), run_id=r2,
                   osm_transport=over, geo_transport=geo)
    assert s["new"] == 0 and s["updated"] == 5
    assert db.query_leads(conn, {"run_id": r2})[1] == 5
    # Run 1 still shows its leads: membership, not "last run wins".
    assert db.query_leads(conn, {"run_id": r1})[1] == 5


def test_google_search_uses_budget_and_bbox(conn):
    calls = []

    def places(body):
        calls.append(body)
        n = len(calls)
        return {"places": [{"id": f"g{n}", "displayName": {"text": f"Taqueria {n}"},
                            "nationalPhoneNumber": f"(312) 555-{n:04d}",
                            "businessStatus": "OPERATIONAL"}]}
    s = run_search(conn, S(api_key="k"), parse_query("restaurants in chicago"),
                   places_transport=places, geo_transport=lambda u: pytest.fail("geocoded"))
    assert s["source"] == "google" and s["area"] == "Chicago, IL"
    assert s["requests"] == len(calls) == 12  # one per starting grid cell
    assert all(c["includedType"] == "restaurant" for c in calls)
    assert "locationRestriction" in calls[0]
    assert conn.execute("SELECT COUNT(*) FROM api_calls").fetchone()[0] == 12
    assert s["matching"] == 12 and s["qualified"] == 12
    # No run_id given: the search records and finishes its own run.
    run = db.get_run(conn, s["run_id"])
    assert run["status"] == "done" and run["found"] == 12 and run["city"] == "Chicago, IL"
    assert run["summary"]["requests"] == 12


def test_google_budget_stops_early(conn):
    s = run_search(conn, S(api_key="k", daily_limit=3), parse_query("restaurants in chicago"),
                   places_transport=lambda b: {"places": []})
    assert s["requests"] == 3 and s["stopped_early"] and "Stopped early" in s["note"]


def test_errors_are_plain_english(conn):
    geo = lambda url: AUSTIN  # noqa: E731
    with pytest.raises(ValueError, match="kind of business"):
        run_search(conn, S(), parse_query("in Austin TX"), geo_transport=geo)
    with pytest.raises(ValueError, match="which city"):
        run_search(conn, S(), parse_query("plumbers"), geo_transport=geo)
    with pytest.raises(ValueError, match="no reliable tag.*Google Places key"):
        run_search(conn, S(), parse_query("dog walkers in Austin TX"), geo_transport=geo)
    with pytest.raises(ValueError, match="no reliable tag.*choose Google"):
        run_search(conn, S(api_key="k"), parse_query("pressure washing in Austin TX using osm"),
                   geo_transport=geo)
    with pytest.raises(ValueError, match="API key"):
        run_search(conn, S(), parse_query("plumbers in Austin TX using google"),
                   geo_transport=geo)
    with pytest.raises(GeocodeError):
        run_search(conn, S(), parse_query("plumbers in Atlantis"),
                   geo_transport=lambda u: [], osm_transport=FakeOverpass([]))
    assert db.list_runs(conn)[0]["status"] == "error"


def test_overpass_failure_bubbles_up(conn):
    def down(q):
        raise osm.OSMError("Overpass API unavailable: timeout")
    with pytest.raises(osm.OSMError):
        run_search(conn, S(), parse_query("plumbers in Austin TX"),
                   geo_transport=lambda u: AUSTIN, osm_transport=down)


def test_unknown_niche_goes_to_google_by_name(conn):
    calls = []

    def places(body):
        calls.append(body)
        return {"places": []}
    run_search(conn, S(api_key="k"), parse_query("dog walkers in Austin TX"),
               places_transport=places, geo_transport=lambda u: AUSTIN)
    assert calls[0]["textQuery"] == "dog walkers in Austin, TX"
    assert "includedType" not in calls[0]


def test_osm_brand_and_chain_patterns():
    p = osm.parse_element(el(1, name="Corner Joe", brand="Starbucks"), "Cafe")
    assert p["brand"] == "Starbucks"
    p = osm.parse_element(el(2, name="X", **{"brand:wikidata": "Q1"}), "Cafe")
    assert p["brand"] == "chain"
    assert osm.parse_element(el(3, name="Indie"), "Cafe")["brand"] is None
    assert classify("Corner Joe", None, "osm", "Starbucks") == \
        ("disqualified", "chain or franchise (Starbucks)")
    for name in ("McDonald's", "Starbucks Coffee", "Great Clips", "Planet Fitness",
                 "Culver's #512", "Wendy's", "Dunkin'", "Jimmy John's", "Portillo's"):
        assert chain_match(name), name
    for name in ("Wendy's Hair Studio", "Denny's Plumbing", "Joe's Honda Repair",
                 "Lone Star Plumbing"):
        assert chain_match(name) is None, name
