"""Several business types, county areas, progress: fake transports only."""

import threading
import time
from types import SimpleNamespace

import pytest

from autosite import counties, db, finder, nlq, osm, service
from autosite.places import BBox
from test_server import jreq
from autosite.web import server as web

MKE = counties.get("55079")
WAUK = counties.get("55133")


def el(i, name, lat=43.04, lon=-87.91, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": {"name": name, **tags}}


class Fake:
    """An Overpass fake: replies with `elements` (or per call), records queries."""

    def __init__(self, elements=None, fail=0, per_call=None):
        self.elements = elements or []
        self.fail = fail
        self.per_call = per_call
        self.queries = []

    def __call__(self, query):
        self.queries.append(query)
        if self.fail:
            self.fail -= 1
            raise osm.OSMError("OpenStreetMap is busy.")
        if self.per_call:
            return {"elements": self.per_call(len(self.queries))}
        return {"elements": self.elements}


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


class Sleeps:
    def __init__(self):
        self.calls = []

    def __call__(self, s):
        self.calls.append(s)


MIXED = [
    el(1, "Pho Place", amenity="restaurant", phone="414-555-0001"),
    el(2, "Java Joe", amenity="cafe", phone="414-555-0002"),
    el(3, "Nail Bar", shop="beauty", beauty="nails"),
    el(4, "Plain Beauty", shop="beauty"),
]


# ---------------------------------------------------------------- osm

def test_match_filter():
    assert osm.match_filter({"shop": "car_repair"}, '["shop"="car_repair"]')
    assert not osm.match_filter({"shop": "bakery"}, '["shop"="car_repair"]')
    nails = '["shop"="beauty"]["beauty"="nails"]'
    assert osm.match_filter({"shop": "beauty", "beauty": "nails"}, nails)
    assert not osm.match_filter({"shop": "beauty"}, nails)
    assert not osm.match_filter({}, "garbage")


def test_search_multi_one_query_and_assignment():
    over = Fake(MIXED + [{"type": "way", "id": 9, "center": {"lat": 43.1, "lon": -87.9},
                          "tags": {"name": "Way Cafe", "amenity": "cafe"}}])
    filters = {"restaurants": ['["amenity"="restaurant"]'],
               "cafes": ['["amenity"="cafe"]'],
               "nail salons": ['["shop"="beauty"]["beauty"="nails"]']}
    labels = {"restaurants": "Restaurant", "cafes": "Cafe", "nail salons": "Nail salon"}
    out = osm.search_multi(over, filters, BBox(42.8, -88.1, 43.2, -87.8), labels, "Milwaukee")
    assert len(over.queries) == 1
    q = over.queries[0]
    assert all(f in q for fl in filters.values() for f in fl)
    got = {p["name"]: (k, p["category"]) for k, p, _la, _lo in out}
    assert got == {"Pho Place": ("restaurants", "Restaurant"), "Java Joe": ("cafes", "Cafe"),
                   "Nail Bar": ("nail salons", "Nail salon"), "Way Cafe": ("cafes", "Cafe")}
    way = next(t for t in out if t[1]["name"] == "Way Cafe")
    assert (way[2], way[3]) == (43.1, -87.9)          # position from center


def test_search_multi_first_selected_niche_wins():
    both = {"hair salons": ['["shop"="hairdresser"]'],
            "barbers": ['["shop"="hairdresser"]["hairdresser"="barber"]']}
    over = Fake([el(1, "Cuts", shop="hairdresser", hairdresser="barber")])
    out = osm.search_multi(over, both, BBox(0, 0, 1, 1), {})
    assert out[0][0] == "hair salons"
    out = osm.search_multi(over, dict(reversed(list(both.items()))), BBox(0, 0, 1, 1), {})
    assert out[0][0] == "barbers"


# ---------------------------------------------------------------- finder

def areas_for(*counties_):
    return [(c.display, c.bbox, c) for c in counties_]


def test_find_osm_areas_pause_progress_and_niche_assignment(conn):
    over = Fake(MIXED[:2])
    sleep, seen = Sleeps(), []
    r = finder.find_osm_areas(conn, over, niches=["restaurants", "cafes"],
                              areas=areas_for(MKE, WAUK), run_id=None, progress=seen.append,
                              pause=1.5, sleep=sleep)
    assert len(over.queries) == 2
    assert sleep.calls == [1.5]                        # between queries, not before the first
    assert r.failed_areas == [] and r.requests == 2
    rows = {x["name"]: x for x in conn.execute("SELECT * FROM leads")}
    assert rows["Pho Place"]["niche"] == "restaurants" and rows["Java Joe"]["niche"] == "cafes"
    assert rows["Pho Place"]["source"] == "osm"
    # the Waukesha query found the same two places (inside no Waukesha polygon): dropped
    assert seen[0] == {"done": 0, "total": 2, "current": MKE.display, "found": 0}
    assert seen[1]["done"] == 1 and seen[1]["found"] == 2
    assert seen[2]["done"] == 1 and seen[2]["current"] == WAUK.display
    assert seen[-1]["done"] == 2 and seen[-1]["total"] == 2


def test_polygon_filter_drops_points_outside_county(conn):
    over = Fake([el(1, "Inside", amenity="restaurant", lat=43.04, lon=-87.91),
                 el(2, "Madison Diner", amenity="restaurant", lat=43.07, lon=-89.40)])
    r = finder.find_osm_areas(conn, over, niches=["restaurants"], areas=areas_for(MKE),
                              sleep=Sleeps())
    names = [x["name"] for x in conn.execute("SELECT name FROM leads")]
    assert names == ["Inside"] and r.seen == 1


def test_city_area_has_no_polygon_filter(conn):
    over = Fake([el(2, "Anywhere", amenity="restaurant", lat=10, lon=10)])
    finder.find_osm_areas(conn, over, niches=["restaurants"],
                          areas=[("Somewhere", BBox(0, 0, 20, 20), None)], sleep=Sleeps())
    assert conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 1


def test_place_in_two_overlapping_areas_counts_once(conn):
    over = Fake([el(1, "Edge Cafe", amenity="cafe")])
    box = BBox(42, -89, 44, -87)
    r = finder.find_osm_areas(conn, over, niches=["cafes"],
                              areas=[("Tile 1", box, None), ("Tile 2", box, None)],
                              sleep=Sleeps())
    assert len(over.queries) == 2
    assert r.seen == 1 and r.inserted == 1 and r.duplicates == 0
    assert conn.execute("SELECT area FROM leads").fetchone()[0] == "Tile 1"


def test_retry_once_then_succeed(conn):
    over = Fake(MIXED[:1], fail=1)
    sleep = Sleeps()
    r = finder.find_osm_areas(conn, over, niches=["restaurants"], areas=areas_for(MKE),
                              sleep=sleep, retry_wait=20.0)
    assert sleep.calls == [20.0] and r.failed_areas == [] and len(over.queries) == 2
    assert r.inserted == 1


def test_failed_area_is_recorded_and_search_continues(conn):
    calls = {"n": 0}

    def flaky(q):
        calls["n"] += 1
        if calls["n"] in (1, 2):                       # first area fails twice
            raise osm.OSMError("busy")
        return {"elements": MIXED[:1]}
    sleep = Sleeps()
    r = finder.find_osm_areas(conn, flaky, niches=["restaurants"],
                              areas=areas_for(MKE, MKE), sleep=sleep, pause=2.0, retry_wait=20.0)
    assert r.failed_areas == [MKE.display] and r.inserted == 1
    assert sleep.calls == [20.0, 2.0]


def test_all_areas_failed_raises(conn):
    with pytest.raises(osm.OSMError, match="busy"):
        finder.find_osm_areas(conn, Fake(fail=99), niches=["restaurants"],
                              areas=areas_for(MKE, WAUK), sleep=Sleeps())


def test_find_osm_areas_rejects_type_without_osm_tag(conn):
    with pytest.raises(ValueError, match="no reliable tag"):
        finder.find_osm_areas(conn, Fake(), niches=["lawyers"], areas=areas_for(MKE),
                              sleep=Sleeps())


# ---------------------------------------------------------------- nlq

def test_nlq_several_types():
    p = nlq.parse_query("plumbers and electricians in Austin TX")
    assert p.niches == ["plumbers", "electricians"] and p.niche == "plumbers"
    assert p.city == "Austin, TX" and p.counties == []
    p = nlq.parse_query("restaurants, bars and cafes in Chicago")
    assert p.niches == ["restaurants", "bars", "cafes"]
    assert p.to_dict()["niches"] == ["restaurants", "bars", "cafes"]


def test_nlq_county_as_area():
    p = nlq.parse_query("hair salons in Milwaukee County, WI without websites")
    assert p.counties == ["55079"] and p.city is None and p.niches == ["hair salons"]
    assert p.website == "none"
    p = nlq.parse_query("barbers near Waukesha County Wisconsin")
    assert p.counties == ["55133"] and p.city is None
    assert not any("couldn't find a city" in w for w in p.warnings)
    d = nlq.parse_query("plumbers in Austin TX").to_dict()
    assert d["counties"] == [] and d["region_id"] is None and d["region_name"] is None


# ---------------------------------------------------------------- service

S = SimpleNamespace(api_key="", daily_limit=32, monthly_limit=900)


def parsed(**kw):
    base = dict(raw="", niche="restaurants", niches=["restaurants"], niche_known=True,
                source="osm")
    base.update(kw)
    return nlq.ParsedQuery(**base)


def test_run_search_counties_summary(conn):
    over = Fake(MIXED[:3])
    logs, seen, sleep = [], [], Sleeps()
    pq = parsed(niche="restaurants", niches=["restaurants", "cafes"],
                counties=["55079", "55133"], region_name="Milwaukee metro")
    s = service.run_search(conn, S, pq, osm_transport=over, log=logs.append,
                           progress=seen.append, sleep=sleep, osm_pause=0.5)
    assert s["niches"] == ["restaurants", "cafes"] and s["niche"] == "restaurants,cafes"
    assert s["counties"] == ["55079", "55133"] and s["region_name"] == "Milwaukee metro"
    assert s["area"] == "Milwaukee metro"
    assert s["areas"] == [MKE.display, WAUK.display] and s["queries"] == 2
    assert s["failed_areas"] == [] and s["found"] == 2          # Milwaukee only; Waukesha polygon
    assert len(over.queries) == 2 and sleep.calls == [0.5]
    assert seen and seen[-1]["done"] == 2
    assert db.list_runs(conn, 5)[0]["niche"] == "restaurants,cafes"


def test_area_names():
    assert service.area_name(parsed(counties=["55079"])) == "Milwaukee County, WI"
    assert service.area_name(parsed(counties=["55079", "55133", "55131"])) == \
        "Milwaukee County, WI + 2 more"
    assert service.area_name(parsed(counties=["55079"], region_name="Metro")) == "Metro"
    assert service.area_name(parsed(city="Austin, TX")) == "Austin, TX"


def test_run_search_failed_area_note(conn):
    calls = {"n": 0}

    def flaky(q):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise osm.OSMError("busy")
        return {"elements": MIXED[:1]}
    s = service.run_search(conn, S, parsed(counties=["55079", "55133"]), osm_transport=flaky,
                           sleep=Sleeps(), osm_pause=0)
    assert s["failed_areas"] == [MKE.display]
    assert MKE.display in s["note"] and "again later" in s["note"]


def test_city_with_several_types_is_one_query(conn):
    over = Fake([el(1, "Pho", amenity="restaurant", lat=41.88, lon=-87.63),
                 el(2, "Joe", amenity="cafe", lat=41.88, lon=-87.63)])
    pq = parsed(niches=["restaurants", "cafes"], city="Chicago, IL")
    s = service.run_search(conn, S, pq, osm_transport=over, sleep=Sleeps())
    assert len(over.queries) == 1 and s["queries"] == 1 and s["found"] == 2
    assert s["area"] == "Chicago, IL"


def test_big_county_is_tiled_and_labelled(conn):
    over = Fake([])
    s = service.run_search(conn, S, parsed(counties=["06071"]), osm_transport=over,
                           sleep=Sleeps(), osm_pause=0)
    n = len(counties.tiles(counties.get("06071")))
    assert n > 1 and s["queries"] == n == len(over.queries)
    assert s["areas"][0] == "San Bernardino County, CA (part 1 of %d)" % n


def test_plan_search():
    p = service.plan_search(parsed(niches=["restaurants", "cafes"], counties=["55079", "55133"]))
    assert p["queries"] == 2 and p["source"] == "osm" and p["niches"] == ["restaurants", "cafes"]
    assert p["areas"] == [MKE.display, WAUK.display]
    assert 0 < p["est_seconds_low"] < p["est_seconds_high"]
    c = service.plan_search(parsed(niches=["restaurants", "cafes", "bars"], city="Austin, TX"))
    assert c["queries"] == 1 and c["areas"] == ["Austin, TX"]
    g = service.plan_search(parsed(niches=["restaurants", "cafes"], counties=["55079"],
                                   source="google"))
    assert g["source"] == "google" and g["queries"] == 2


def test_limits_and_validation():
    many_types = list(__import__("autosite.presets", fromlist=["x"]).NICHES)[:13]
    with pytest.raises(ValueError, match="at most 12"):
        service.plan_search(parsed(niches=many_types))
    thirty_one = [c.fips for c in counties.all_counties()[:31]]
    with pytest.raises(ValueError, match="at most 30 counties"):
        service.plan_search(parsed(counties=thirty_one))
    with pytest.raises(ValueError, match="which city"):
        service.plan_search(parsed())
    with pytest.raises(ValueError, match="kind of business"):
        service.plan_search(parsed(niche=None, niches=[], city="Austin"))
    with pytest.raises(ValueError, match="county code"):
        service.plan_search(parsed(counties=["1"]))
    with pytest.raises(ValueError, match="no reliable tag"):
        service.plan_search(parsed(niches=["restaurants", "lawyers"], city="Austin"), S)


def test_too_many_queries(monkeypatch):
    monkeypatch.setattr(service, "MAX_QUERIES", 3)
    with pytest.raises(ValueError, match="most is 3"):
        service.plan_search(parsed(counties=["06071"]))


def test_google_multi_loops_niches_and_areas(conn, monkeypatch):
    calls = []

    def fake_find(conn_, transport, *, niche, city, budget, bbox, run_id, log):
        calls.append((niche, city))
        return finder.FindResult(requests=1, seen=2, inserted=2)
    monkeypatch.setattr(service, "find", fake_find)
    gs = SimpleNamespace(api_key="k", daily_limit=32, monthly_limit=900)
    seen = []
    s = service.run_search(conn, gs, parsed(source="google", niches=["restaurants", "cafes"],
                                            counties=["55079", "55133"]),
                           places_transport=lambda b: {}, progress=seen.append)
    assert calls == [("restaurants", MKE.display), ("cafes", MKE.display),
                     ("restaurants", WAUK.display), ("cafes", WAUK.display)]
    assert s["queries"] == 4 and s["requests"] == 4 and seen[-1]["done"] == 4


def test_google_stops_when_budget_stops(conn, monkeypatch):
    calls = []

    def fake_find(conn_, transport, *, niche, city, budget, bbox, run_id, log):
        calls.append(niche)
        return finder.FindResult(requests=1, stopped_early="request cap reached")
    monkeypatch.setattr(service, "find", fake_find)
    gs = SimpleNamespace(api_key="k", daily_limit=32, monthly_limit=900)
    s = service.run_search(conn, gs, parsed(source="google", niches=["restaurants", "cafes"],
                                            counties=["55079", "55133"]),
                           places_transport=lambda b: {})
    assert len(calls) == 1 and "Stopped early" in s["note"]


# ---------------------------------------------------------------- server

@pytest.fixture
def app(tmp_path):
    settings = SimpleNamespace(api_key="", db_path=tmp_path / "leads.db",
                               daily_limit=32, monthly_limit=900)
    over = Fake(MIXED[:3])
    srv = web.make_server(settings, 0, transports={
        "osm": over, "osm_pause": 0, "sleep": lambda s: None,
        "places": lambda b: (_ for _ in ()).throw(AssertionError("no Places"))})
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                     daemon=True).start()
    srv.overpass = over
    yield srv
    srv.shutdown()
    srv.server_close()


def wait_run(srv, run_id):
    deadline = time.time() + 10
    while time.time() < deadline:
        _, run = jreq(srv, "GET", f"/api/runs/{run_id}")
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("search did not finish")


def test_api_plan(app):
    status, d = jreq(app, "POST", "/api/plan", {
        "niches": ["restaurants", "cafes", "bars"], "counties": ["55079", "55133"],
        "source": "osm"})
    assert status == 200
    assert d["queries"] == 2 and d["niches"] == ["restaurants", "cafes", "bars"]
    assert d["areas"] == [MKE.display, WAUK.display] and d["source"] == "osm"
    assert d["est_seconds_low"] < d["est_seconds_high"]
    assert app.overpass.queries == []                      # no network, no run
    assert jreq(app, "GET", "/api/runs")[1]["runs"] == []


def test_api_plan_errors(app):
    status, d = jreq(app, "POST", "/api/plan", {"niches": ["restaurants"]})
    assert status == 400 and "city" in d["error"]
    status, d = jreq(app, "POST", "/api/plan", {"niches": ["lawyers"], "city": "Austin, TX"})
    assert status == 400
    status, d = jreq(app, "POST", "/api/plan", {"niches": ["restaurants"], "counties": ["x"]})
    assert status == 400 and "county code" in d["error"]
    big = [c.fips for c in counties.all_counties()[:31]]
    status, d = jreq(app, "POST", "/api/plan", {"niches": ["restaurants"], "counties": big})
    assert status == 400 and "at most 30" in d["error"]
    status, d = jreq(app, "POST", "/api/plan", {"niches": [f"x{i}" for i in range(13)],
                                                "city": "Austin"})
    assert status == 400 and "at most 12" in d["error"]


def test_api_search_niches_counties_and_progress(app):
    status, d = jreq(app, "POST", "/api/search", {
        "niches": ["restaurants", "cafes"], "counties": ["55079", "55133"], "source": "osm"})
    assert status == 202, d
    assert d["query"]["niches"] == ["restaurants", "cafes"]
    assert d["query"]["counties"] == ["55079", "55133"]
    run = wait_run(app, d["run_id"])
    assert run["status"] == "done", run
    assert run["niche"] == "restaurants,cafes"
    assert run["city"] == "Milwaukee County, WI + 1 more"
    assert run["progress"]["done"] == 2 and run["progress"]["total"] == 2
    assert run["progress"]["current"] == WAUK.display
    s = run["summary"]
    assert s["niches"] == ["restaurants", "cafes"] and s["queries"] == 2
    assert s["counties"] == ["55079", "55133"] and s["failed_areas"] == []
    assert len(app.overpass.queries) == 2


def test_run_without_progress_is_null_for_unknown_run_progress(app):
    status, d = jreq(app, "POST", "/api/search", {"niches": ["restaurants"], "city": "Chicago, IL",
                                                  "source": "osm"})
    # Chicago is a preset, so no geocoding is needed
    assert status == 202
    run = wait_run(app, d["run_id"])
    assert run["status"] == "done" and run["progress"]["total"] == 1


def test_api_search_with_region(app):
    _, r = jreq(app, "POST", "/api/regions", {"name": "Metro", "counties": ["55079", "55133"]})
    rid = r["region"]["id"]
    status, d = jreq(app, "POST", "/api/search", {"niches": ["restaurants"], "region_id": rid,
                                                  "source": "osm"})
    assert status == 202 and d["query"]["region_name"] == "Metro"
    run = wait_run(app, d["run_id"])
    assert run["city"] == "Metro" and run["summary"]["region_name"] == "Metro"
    status, d = jreq(app, "POST", "/api/search", {"niches": ["restaurants"], "region_id": 999})
    assert status == 400 and "region" in d["error"]


def test_api_search_comma_niche_and_old_body(app):
    status, d = jreq(app, "POST", "/api/search", {"niche": "restaurants, cafes",
                                                  "city": "Chicago, IL", "source": "osm"})
    assert status == 202 and d["query"]["niches"] == ["restaurants", "cafes"]
    wait_run(app, d["run_id"])


def test_parse_returns_multi_fields(app):
    _, d = jreq(app, "POST", "/api/parse", {"q": "bars and cafes in Milwaukee County, WI"})
    assert d["niches"] == ["bars", "cafes"] and d["counties"] == ["55079"]
    assert d["city"] is None and d["region_id"] is None
    assert any(n["key"] == "bars" for n in d["known_niches"])


def test_cancel_during_county_search_stops_progress(app):
    started = threading.Event()

    def slow(q):
        started.set()
        time.sleep(0.3)
        return {"elements": []}
    app.app.transports["osm"] = slow
    _, d = jreq(app, "POST", "/api/search", {"niches": ["restaurants"],
                                             "counties": ["55079", "55133", "55131"],
                                             "source": "osm"})
    started.wait(5)
    assert jreq(app, "POST", f"/api/runs/{d['run_id']}/cancel", {})[1]["status"] == "cancelled"
    time.sleep(0.8)
    _, run = jreq(app, "GET", f"/api/runs/{d['run_id']}")
    assert run["status"] == "cancelled" and run["progress"]["done"] < 3
