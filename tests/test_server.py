"""End-to-end tests for the local web app server. No network: fake transports."""

import http.client
import io
import json
import threading
import time
import zipfile
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from autosite.web import server as web


def fake_osm_elements(n=12):
    els = []
    for i in range(n):
        tags = {"name": f"Test Diner {i:02d}", "amenity": "restaurant",
                "addr:housenumber": str(100 + i), "addr:street": "W Lake St",
                "addr:city": "Chicago", "addr:state": "IL"}
        if i % 3 != 2:
            tags["phone"] = f"+1 312 555 {1000 + i:04d}"
        if i % 4 == 0:
            tags["website"] = f"https://diner{i}.example.com"
        els.append({"type": "node", "id": 5000 + i, "lat": 41.88, "lon": -87.63, "tags": tags})
    els.append({"type": "node", "id": 9999, "lat": 41.9, "lon": -87.6,
                "tags": {"name": "McDonald's", "amenity": "fast_food", "brand": "McDonald's"}})
    return els


class FakeOverpass:
    def __init__(self, delay=0.0):
        self.calls = []
        self.delay = delay

    def __call__(self, query):
        self.calls.append(query)
        if self.delay:
            time.sleep(self.delay)
        if "boundary" in query:
            return {"elements": [{"type": "relation", "id": 1, "tags": {"admin_level": "8"},
                                  "bounds": {"minlat": 43.0, "minlon": -89.5,
                                             "maxlat": 43.2, "maxlon": -89.3}}]}
        return {"elements": fake_osm_elements()}


def no_geo(url):
    raise AssertionError("Chicago is a preset; the geocoder should not be called")


def no_places(body):
    raise AssertionError("Places must not be called in these tests")


@pytest.fixture
def app(tmp_path):
    settings = SimpleNamespace(api_key="", db_path=tmp_path / "leads.db",
                               daily_limit=32, monthly_limit=900)
    overpass = FakeOverpass()
    srv = web.make_server(settings, 0, transports={"osm": overpass, "geo": no_geo,
                                                   "places": no_places})
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    srv.overpass = overpass
    yield srv
    srv.shutdown()
    srv.server_close()


def request(srv, method, path, body=None, headers=None, raw=None):
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hdrs = {"Host": f"127.0.0.1:{port}"}
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    conn.request(method, path, body=data, headers=hdrs)
    resp = conn.getresponse()
    payload = resp.read()
    conn.close()
    return resp, payload


def jreq(srv, method, path, body=None, **kw):
    resp, payload = request(srv, method, path, body, **kw)
    return resp.status, json.loads(payload) if payload else None


def run_search(srv, body):
    status, data = jreq(srv, "POST", "/api/search", body)
    assert status == 202, data
    run_id = data["run_id"]
    deadline = time.time() + 10
    while time.time() < deadline:
        status, run = jreq(srv, "GET", f"/api/runs/{run_id}")
        assert status == 200
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("search did not finish")


# ---------------------------------------------------------------- basics

def test_health_and_index(app):
    assert jreq(app, "GET", "/api/health") == (200, {"ok": True, "app": "autosite"})
    resp, body = request(app, "GET", "/")
    assert resp.status == 200
    assert resp.getheader("Content-Type").startswith("text/html")
    assert b"AutoSite" in body and b"/static/app.js" in body
    assert "default-src 'self'" in resp.getheader("Content-Security-Policy")
    for name, ctype in (("app.js", "text/javascript"), ("app.css", "text/css"),
                        ("favicon.svg", "image/svg+xml")):
        resp, body = request(app, "GET", f"/static/{name}")
        assert resp.status == 200 and resp.getheader("Content-Type").startswith(ctype)
        assert body


def test_static_files_have_no_external_resources():
    for name in ("index.html", "app.js", "app.css"):
        text = (web.STATIC_DIR / name).read_text(encoding="utf-8")
        assert "cdn" not in text.lower()
        assert "fonts.googleapis" not in text
        assert "<script src=\"http" not in text


def test_host_header_guard(app):
    resp, body = request(app, "GET", "/api/health", headers={"Host": "evil.example:80"})
    assert resp.status == 403
    port = app.server_address[1]
    resp, _ = request(app, "GET", "/api/health", headers={"Host": f"localhost:{port}"})
    assert resp.status == 200
    resp, _ = request(app, "GET", "/", headers={"Host": f"127.0.0.1:{port + 1}"})
    assert resp.status == 403


def test_foreign_origin_refused(app):
    status, data = jreq(app, "POST", "/api/parse", {"q": "x"},
                        headers={"Origin": "https://evil.example"})
    assert status == 403


def test_post_requires_json_content_type(app):
    resp, body = request(app, "POST", "/api/parse", raw=b"q=chicago",
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert resp.status == 415
    resp, body = request(app, "POST", "/api/search", raw=b'{"q":"x"}',
                         headers={"Content-Type": "text/plain"})
    assert resp.status == 415
    resp, body = request(app, "POST", "/api/parse", raw=b"{not json",
                         headers={"Content-Type": "application/json"})
    assert resp.status == 400


@pytest.mark.parametrize("path", [
    "/static/../server.py", "/static/..%2Fserver.py", "/static/%2e%2e/server.py",
    "/static/sub/app.js", "/static/.hidden", "/static/", "/../autosite/web/server.py",
    "/static/..\\server.py", "/etc/passwd",
])
def test_static_path_traversal(app, path):
    resp, body = request(app, "GET", path)
    assert resp.status == 404
    assert b"import" not in body


def test_unknown_routes(app):
    assert jreq(app, "GET", "/api/nope")[0] == 404
    assert jreq(app, "GET", "/api/runs/999")[0] == 404
    assert jreq(app, "GET", "/api/leads/999")[0] == 404
    assert jreq(app, "PATCH", "/api/leads/999", {"notes": "x"})[0] == 404
    assert jreq(app, "GET", "/api/parse")[0] == 405
    assert request(app, "GET", "/nothing-here")[0].status == 404


# ---------------------------------------------------------------- parse + search

def test_parse(app):
    status, data = jreq(app, "POST", "/api/parse", {"q": "Chicago restaurants without websites"})
    assert status == 200
    assert data["niche"] == "restaurants"
    assert data["city"].startswith("Chicago")
    assert data["website"] == "none"
    assert data["niches"] == ["restaurants"] and data["counties"] == []
    keys = {n["key"] for n in data["known_niches"]}      # the catalogue
    assert "restaurants" in keys and "plumbers" in keys
    assert all(n["label"] for n in data["known_niches"])


def test_search_validation(app):
    status, data = jreq(app, "POST", "/api/search", {"q": "restaurants"})
    assert status == 400 and "city" in data["error"].lower()
    status, data = jreq(app, "POST", "/api/search", {"niche": "restaurants", "city": "Chicago",
                                                    "website": "maybe"})
    assert status == 400


def test_search_end_to_end(app):
    run = run_search(app, {"q": "Chicago restaurants without websites"})
    assert run["status"] == "done", run
    assert run["city"] == "Chicago, IL"
    assert run["source"] == "osm"
    assert run["found"] >= 12
    assert any("OpenStreetMap" in line for line in run["log"])
    assert run["summary"]["qualified"] == run["qualified"] > 0

    # History lists it.
    status, data = jreq(app, "GET", "/api/runs")
    assert status == 200 and data["runs"][0]["id"] == run["id"]
    assert data["running"] is None

    # Leads from this run, no website.
    status, data = jreq(app, "GET", f"/api/leads?run_id={run['id']}&website=none&per_page=5")
    assert status == 200
    assert data["total"] == run["summary"]["matching"]
    assert len(data["rows"]) == 5 and data["page"] == 1 and data["per_page"] == 5
    assert all(not r["website"] for r in data["rows"])
    assert all(r["osm_url"].startswith("https://www.openstreetmap.org/") for r in data["rows"])

    # Paging, sorting and filters.
    status, p2 = jreq(app, "GET", f"/api/leads?run_id={run['id']}&website=none&per_page=5&page=2")
    assert {r["id"] for r in p2["rows"]}.isdisjoint({r["id"] for r in data["rows"]})
    status, desc = jreq(app, "GET", "/api/leads?sort=name&dir=desc&per_page=200")
    names = [r["name"] for r in desc["rows"]]
    assert names == sorted(names, key=str.lower, reverse=True)
    status, phone = jreq(app, "GET", "/api/leads?has_phone=1&per_page=200")
    assert phone["total"] > 0 and all(r["phone"] for r in phone["rows"])
    status, q = jreq(app, "GET", "/api/leads?q=Diner%2007")
    assert [r["name"] for r in q["rows"]] == ["Test Diner 07"]
    status, has = jreq(app, "GET", "/api/leads?website=has")
    assert has["total"] > 0 and all(r["website"] or r["status"] != "qualified" for r in has["rows"])
    status, st = jreq(app, "GET", "/api/leads?status=disqualified")
    assert any(r["name"] == "McDonald's" for r in st["rows"])
    # Bad paging values fall back instead of failing.
    assert jreq(app, "GET", "/api/leads?page=abc&per_page=-4")[0] == 200

    status, facets = jreq(app, "GET", "/api/facets")
    assert facets["cities"].get("Chicago, IL", 0) >= 12
    assert "qualified" in facets["statuses"]

    status, stats = jreq(app, "GET", "/api/stats")
    assert stats["total"] >= 12 and stats["google_key"] is False
    assert any(n["key"] == "restaurants" for n in stats["niches"])


def test_search_with_explicit_fields(app):
    run = run_search(app, {"q": "", "niche": "Restaurant", "city": "chicago, il",
                           "website": "any", "require_phone": True, "source": "osm"})
    assert run["status"] == "done"
    assert run["niche"] == "restaurants"
    assert run["website"] == "any" and run["require_phone"] is True


def test_search_error_is_reported(app):
    # A network failure: plain message, no raw OS text, and retrying is offered.
    def boom(query):
        raise OSError("[Errno 11001] getaddrinfo failed")
    app.app.transports["osm"] = boom
    run = run_search(app, {"q": "Chicago restaurants"})
    assert run["status"] == "error"
    assert "Errno" not in run["message"] and "urlopen" not in run["message"]
    assert "internet" in run["message"]
    assert all("Errno" not in line for line in run["log"])
    assert run["summary"] == {"retryable": True}
    # And the lock was released: another search can start.
    app.app.transports["osm"] = app.overpass
    assert run_search(app, {"q": "Chicago restaurants"})["status"] == "done"


def test_search_error_log_includes_technical_details(app):
    from autosite import osm

    def boom(query):
        raise osm.OSMError(osm.MSG_CERT, "https://x: URLError: CERTIFICATE_VERIFY_FAILED")
    app.app.transports["osm"] = boom
    run = run_search(app, {"q": "Chicago restaurants"})
    assert run["status"] == "error" and run["message"] == osm.MSG_CERT
    assert any(l.startswith("Details: ") and "CERTIFICATE_VERIFY_FAILED" in l for l in run["log"])
    assert "CERTIFICATE_VERIFY_FAILED" not in run["message"]
    app.app.transports["osm"] = app.overpass


def test_friendly_error_messages():
    from autosite import geocode, osm
    f = web._friendly_error
    assert f(osm.OSMError("Overpass is busy. Wait a minute.")) == "Overpass is busy. Wait a minute."
    assert f(geocode.GeocodeError("Couldn't find Zzz.")) == "Couldn't find Zzz."
    assert f(ValueError("Tell me a city.")) == "Tell me a city."
    for exc in (OSError("<urlopen error [Errno 11001] getaddrinfo failed>"),
                RuntimeError("<urlopen error timed out>"), KeyError("x")):
        msg = f(exc)
        assert "Errno" not in msg and "urlopen" not in msg and "<" not in msg
    assert "too long" in f(TimeoutError("timed out"))
    assert web._retryable(OSError()) is True
    assert web._retryable(ValueError("x")) is False
    assert web._retryable(geocode.GeocodeError("x")) is False


def test_search_refused_for_unknown_business_type(app):
    status, data = jreq(app, "POST", "/api/search", {"q": "dog walkers in Boston"})
    assert status == 400
    assert "dog walkers" in data["error"]
    assert data["reason"] == "unknown_niche" and len(data["suggestions"]) == 3
    assert all({"key", "label"} <= set(s) for s in data["suggestions"])
    assert jreq(app, "GET", "/api/runs")[1]["runs"] == []     # nothing recorded
    assert app.overpass.calls == []


def test_facets_follow_the_other_filters(app):
    run_search(app, {"q": "Chicago restaurants without websites"})
    _, everything = jreq(app, "GET", "/api/facets")
    _, with_site = jreq(app, "GET", "/api/facets?website=has")
    assert sum(with_site["statuses"].values()) < sum(everything["statuses"].values())
    assert set(with_site["statuses"]) == {"has_website"}
    _, none = jreq(app, "GET", "/api/facets?q=zzzz-no-such-lead")
    assert sum(none["statuses"].values()) == 0


def test_search_refused_for_google_without_key(app):
    status, data = jreq(app, "POST", "/api/search", {"q": "Chicago restaurants using google"})
    assert status == 400 and "API key" in data["error"]
    assert jreq(app, "GET", "/api/runs")[1]["runs"] == []


def test_parse_suggests_closest_types(app):
    status, data = jreq(app, "POST", "/api/parse", {"q": "dog walkers in Boston"})
    assert status == 200 and len(data["suggestions"]) == 3 and data["google_key"] is False
    status, data = jreq(app, "POST", "/api/parse", {"q": "plumbers in Boston"})
    assert data["suggestions"] == []


def test_suggest_niches_prefers_close_names():
    keys = [s["key"] for s in web.suggest_niches("restaraunts")]
    assert keys[0] == "restaurants" and len(keys) == 3
    assert len(web.suggest_niches("zzzzqqq")) == 3
    assert len(web.suggest_niches(None)) == 3


def test_cancel_frees_the_lock_and_discards_the_late_result(app):
    app.overpass.delay = 0.6
    status, first = jreq(app, "POST", "/api/search", {"q": "Chicago restaurants"})
    rid = first["run_id"]
    status, data = jreq(app, "POST", f"/api/runs/{rid}/cancel", {})
    assert status == 200 and data["status"] == "cancelled"
    assert jreq(app, "GET", f"/api/runs/{rid}")[1]["status"] == "cancelled"
    # The lock is free at once: a new search starts without a 409.
    app.overpass.delay = 0
    second = run_search(app, {"q": "Chicago restaurants"})
    assert second["status"] == "done" and second["id"] != rid
    time.sleep(0.9)      # the first thread finishes late and must change nothing
    assert jreq(app, "GET", f"/api/runs/{rid}")[1]["status"] == "cancelled"
    assert jreq(app, "GET", f"/api/runs/{second['id']}")[1]["status"] == "done"
    # Cancelling a finished or unknown run is harmless / a 404.
    assert jreq(app, "POST", f"/api/runs/{second['id']}/cancel", {})[1]["status"] == "done"
    assert jreq(app, "POST", "/api/runs/9999/cancel", {})[0] == 404
    assert jreq(app, "GET", f"/api/runs/{rid}/cancel")[0] == 405


def test_one_search_at_a_time(app):
    app.overpass.delay = 0.6
    status, first = jreq(app, "POST", "/api/search", {"q": "Chicago restaurants"})
    assert status == 202
    status, second = jreq(app, "POST", "/api/search", {"q": "Chicago bakeries"})
    assert status == 409 and second["run_id"] == first["run_id"]
    deadline = time.time() + 10
    while jreq(app, "GET", f"/api/runs/{first['run_id']}")[1]["status"] == "running":
        assert time.time() < deadline
        time.sleep(0.05)


def test_stale_running_runs_are_closed_on_start(tmp_path):
    from autosite import db
    settings = SimpleNamespace(api_key="", db_path=tmp_path / "l.db", daily_limit=1,
                               monthly_limit=1)
    conn = db.connect(settings.db_path)
    db.init_db(conn)
    rid = db.create_run(conn, query="x", niche="restaurants", city="Chicago")
    conn.close()
    srv = web.make_server(settings, 0)
    srv.server_close()
    conn = db.connect(settings.db_path)
    assert db.get_run(conn, rid)["status"] == "error"
    conn.close()


# ---------------------------------------------------------------- edit + export

def test_patch_lead(app):
    run_search(app, {"q": "Chicago restaurants"})
    _, data = jreq(app, "GET", "/api/leads?status=qualified&per_page=1")
    lead = data["rows"][0]
    status, out = jreq(app, "PATCH", f"/api/leads/{lead['id']}",
                       {"status": "contacted", "notes": "Called, <b>call back</b> Tuesday"})
    assert status == 200
    assert out["lead"]["status"] == "contacted"
    assert out["lead"]["notes"] == "Called, <b>call back</b> Tuesday"
    status, again = jreq(app, "GET", f"/api/leads/{lead['id']}")
    assert again["status"] == "contacted"

    assert jreq(app, "PATCH", f"/api/leads/{lead['id']}", {"status": "hacked"})[0] == 400
    assert jreq(app, "PATCH", f"/api/leads/{lead['id']}", {"notes": 5})[0] == 400
    assert jreq(app, "PATCH", f"/api/leads/{lead['id']}", {})[0] == 400
    resp, _ = request(app, "PATCH", f"/api/leads/{lead['id']}", raw=b'{"notes":"x"}',
                      headers={"Content-Type": "text/plain"})
    assert resp.status == 415


def test_export_csv(app):
    run = run_search(app, {"q": "Chicago restaurants without websites"})
    _, data = jreq(app, "GET", f"/api/leads?run_id={run['id']}&website=none&per_page=500")
    resp, body = request(app, "GET", f"/api/export.csv?run_id={run['id']}&website=none")
    assert resp.status == 200
    assert resp.getheader("Content-Type").startswith("text/csv")
    disp = resp.getheader("Content-Disposition")
    assert disp.startswith("attachment;") and "leads-chicago-restaurants-" in disp
    assert disp.endswith('.csv"')
    assert body.startswith(b"\xef\xbb\xbf")
    lines = body.decode("utf-8-sig").strip().splitlines()
    assert len(lines) == data["total"] + 1
    text = body.decode("utf-8-sig")
    assert all(r["name"] in text for r in data["rows"])


def test_export_xlsx(app):
    run = run_search(app, {"q": "Chicago restaurants"})
    _, data = jreq(app, "GET", "/api/leads?city=Chicago&per_page=500")
    resp, body = request(app, "GET", "/api/export.xlsx?city=Chicago")
    assert resp.status == 200
    assert "spreadsheetml" in resp.getheader("Content-Type")
    assert 'filename="leads-chicago-' in resp.getheader("Content-Disposition")
    zf = zipfile.ZipFile(io.BytesIO(body))
    assert "[Content_Types].xml" in zf.namelist()
    sheets = [n for n in zf.namelist() if n.startswith("xl/worksheets/") and n.endswith(".xml")]
    assert sheets
    root = ET.fromstring(zf.read(sheets[0]))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rows = root.findall(".//m:sheetData/m:row", ns)
    assert len(rows) == data["total"] + 1
    text = zf.read(sheets[0]).decode("utf-8")
    assert "Test Diner 01" in text
    assert run["status"] == "done"


def test_export_empty_set(app):
    resp, body = request(app, "GET", "/api/export.csv?city=Nowhere")
    assert resp.status == 200
    assert len(body.decode("utf-8-sig").strip().splitlines()) == 1   # header only
    resp, body = request(app, "GET", "/api/export.xlsx?city=Nowhere")
    assert resp.status == 200 and zipfile.is_zipfile(io.BytesIO(body))


# ---------------------------------------------------------------- lifecycle

def _plain_server(tmp_path, name="q.db", **kw):
    settings = SimpleNamespace(api_key="", db_path=tmp_path / name, daily_limit=1,
                               monthly_limit=1)
    srv = web.make_server(settings, 0, **kw)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    return srv, t


def test_ping_and_quit(tmp_path):
    srv, t = _plain_server(tmp_path, quit_grace=0.1)
    status, data = jreq(srv, "POST", "/api/ping", {})
    assert status == 200 and data["exit_on_close"] is False
    assert jreq(srv, "POST", "/api/quit", {})[0] == 200
    t.join(5)
    assert not t.is_alive()
    srv.server_close()


def test_quit_is_cancelled_by_a_later_ping(tmp_path):
    srv, t = _plain_server(tmp_path, quit_grace=0.4)
    assert jreq(srv, "POST", "/api/quit", {})[0] == 200
    time.sleep(0.1)
    assert jreq(srv, "POST", "/api/ping", {})[0] == 200      # another window is alive
    time.sleep(0.7)
    assert t.is_alive()
    assert jreq(srv, "POST", "/api/quit", {})[0] == 200      # nobody pings now
    t.join(5)
    assert not t.is_alive()
    srv.server_close()


def test_quit_accepts_a_beacon_shaped_request(tmp_path):
    srv, t = _plain_server(tmp_path, quit_grace=0.05)
    port = srv.server_address[1]
    resp, _ = request(srv, "POST", "/api/quit", raw=b"{}", headers={
        "Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"})
    assert resp.status == 200
    t.join(5)
    assert not t.is_alive()
    srv.server_close()


def test_quit_waits_for_a_running_search(app):
    app.app.quit_grace = 0.1
    app.overpass.delay = 0.5
    jreq(app, "POST", "/api/search", {"q": "Chicago restaurants"})
    jreq(app, "POST", "/api/quit", {})
    time.sleep(0.3)
    assert jreq(app, "GET", "/api/health")[0] == 200      # still serving


def test_idle_exit(tmp_path):
    settings = SimpleNamespace(api_key="", db_path=tmp_path / "i.db", daily_limit=1,
                               monthly_limit=1)
    srv = web.make_server(settings, 0, idle_timeout=0.2)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    srv.start_idle_watch(poll=0.05)
    t.join(5)
    assert not t.is_alive()
    srv.server_close()


def test_idle_watch_treats_a_clock_jump_as_activity(tmp_path, monkeypatch):
    srv, t = _plain_server(tmp_path, "j.db", idle_timeout=0.3)
    monkeypatch.setattr(web, "CLOCK_JUMP", 0.0)
    real_sleep = time.sleep
    state = {"jumped": False}

    def sleepy(n):                      # a long gap between ticks, once
        if not state["jumped"] and n == 0.05:
            state["jumped"] = True
            real_sleep(0.5)
        else:
            real_sleep(n)
    monkeypatch.setattr(web.time, "sleep", sleepy)
    srv.app.last_seen = time.monotonic() - 100      # looks long idle
    srv.start_idle_watch(poll=0.05)
    real_sleep(0.35)
    assert t.is_alive()     # the gap reset the idle clock instead of exiting
    t.join(5)               # then it really goes idle
    assert not t.is_alive()
    srv.server_close()


def test_idle_timeout_is_fifteen_minutes():
    assert web.IDLE_TIMEOUT == 15 * 60


def test_serve_calls_on_ready(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "QUIT_GRACE", 0.05)
    settings = SimpleNamespace(api_key="", db_path=tmp_path / "s.db", daily_limit=1,
                               monthly_limit=1)
    seen = []

    def ready(url):
        seen.append(url)
        port = int(url.rsplit(":", 1)[1].strip("/"))
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("POST", "/api/quit", body=b"{}",
                  headers={"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"})
        c.getresponse().read()

    th = threading.Thread(target=web.serve, args=(settings, 0),
                          kwargs={"on_ready": ready, "open_window": False}, daemon=True)
    th.start()
    th.join(10)
    assert not th.is_alive()
    assert seen and seen[0].startswith("http://127.0.0.1:")


def test_binds_loopback_only(app):
    assert app.server_address[0] == "127.0.0.1"


# ---------------------------------------------------------------- favorites and notes

def first_lead(app):
    run_search(app, {"q": "Chicago restaurants"})
    return jreq(app, "GET", "/api/leads?per_page=1")[1]["rows"][0]


def test_favorite_endpoint_filter_and_stats(app):
    lead = first_lead(app)
    url = f"/api/leads/{lead['id']}/favorite"
    assert lead["favorite"] is False and lead["note_count"] == 0
    status, out = jreq(app, "PUT", url, {"favorite": True})
    assert status == 200 and out["lead"]["favorite"] is True
    _, data = jreq(app, "GET", "/api/leads?favorite=true")
    assert [r["id"] for r in data["rows"]] == [lead["id"]]
    assert jreq(app, "GET", "/api/stats")[1]["favorites"] == 1
    assert jreq(app, "GET", "/api/leads?favorite=true&sort=favorited_at&dir=desc")[0] == 200
    assert jreq(app, "GET", "/api/leads?sort=last_note")[0] == 200
    assert jreq(app, "PUT", url, {"favorite": False})[1]["lead"]["favorite"] is False
    assert jreq(app, "GET", "/api/leads?favorite=true")[1]["total"] == 0
    assert jreq(app, "GET", "/api/stats")[1]["favorites"] == 0

    for bad in ({"favorite": "yes"}, {"favorite": 1}, {}, {"favorite": None}):
        assert jreq(app, "PUT", url, bad)[0] == 400
    assert jreq(app, "PUT", "/api/leads/99999/favorite", {"favorite": True})[0] == 404
    assert jreq(app, "POST", url, {"favorite": True})[0] == 405
    resp, _ = request(app, "PUT", url, raw=b'{"favorite":true}',
                      headers={"Content-Type": "text/plain"})
    assert resp.status == 415


def test_notes_endpoints(app):
    lead = first_lead(app)
    base = f"/api/leads/{lead['id']}/notes"
    assert jreq(app, "GET", base) == (200, {"notes": []})
    html = "Called <b>Bob</b> & \"co\" <script>alert(1)</script>\nline two"
    status, out = jreq(app, "POST", base, {"body": html})
    assert status == 201
    note = out["note"]
    assert note["body"] == html                       # stored and returned as typed
    assert out["lead"]["note_count"] == 1 and out["lead"]["notes"] == html
    assert jreq(app, "GET", base)[1]["notes"][0]["body"] == html
    assert jreq(app, "GET", f"/api/leads/{lead['id']}")[1]["note_count"] == 1

    status, out = jreq(app, "PATCH", f"/api/notes/{note['id']}", {"body": "edited"})
    assert status == 200 and out["note"]["body"] == "edited" and out["lead"]["notes"] == "edited"

    status, out = jreq(app, "DELETE", f"/api/notes/{note['id']}")
    assert status == 200 and out["note"]["deleted_at"] and out["lead"]["note_count"] == 0
    assert jreq(app, "GET", base)[1]["notes"] == []
    assert jreq(app, "PATCH", f"/api/notes/{note['id']}", {"body": "zombie"})[0] == 404
    status, out = jreq(app, "POST", f"/api/notes/{note['id']}/restore", {})
    assert status == 200 and out["note"]["deleted_at"] is None and out["lead"]["note_count"] == 1
    assert jreq(app, "GET", base)[1]["notes"][0]["body"] == "edited"


def test_notes_errors(app):
    lead = first_lead(app)
    base = f"/api/leads/{lead['id']}/notes"
    for bad in ({}, {"body": ""}, {"body": "   "}, {"body": 5}, {"body": None},
                {"body": "x" * 20001}):
        assert jreq(app, "POST", base, bad)[0] == 400
    note = jreq(app, "POST", base, {"body": "ok"})[1]["note"]
    assert jreq(app, "PATCH", f"/api/notes/{note['id']}", {"body": " "})[0] == 400
    assert jreq(app, "PATCH", f"/api/notes/{note['id']}", {})[0] == 400
    assert jreq(app, "GET", "/api/leads/99999/notes")[0] == 404
    assert jreq(app, "POST", "/api/leads/99999/notes", {"body": "x"})[0] == 404
    assert jreq(app, "PATCH", "/api/notes/99999", {"body": "x"})[0] == 404
    assert jreq(app, "DELETE", "/api/notes/99999")[0] == 404
    assert jreq(app, "POST", "/api/notes/99999/restore", {})[0] == 404
    assert jreq(app, "GET", f"/api/notes/{note['id']}")[0] == 405
    assert jreq(app, "DELETE", base)[0] == 405
    assert jreq(app, "GET", f"/api/notes/{note['id']}/restore")[0] == 405
    resp, _ = request(app, "POST", base, raw=b'{"body":"x"}',
                      headers={"Content-Type": "text/plain"})
    assert resp.status == 415
    resp, _ = request(app, "POST", base, {"body": "x"}, headers={"Host": "evil.example"})
    assert resp.status == 403
    resp, _ = request(app, "DELETE", f"/api/notes/{note['id']}",
                      headers={"Origin": "http://evil.example"})
    assert resp.status == 403
    assert jreq(app, "GET", base)[1]["notes"][0]["body"] == "ok"      # nothing changed


def test_patch_lead_notes_adds_a_note_and_keeps_history(app):
    lead = first_lead(app)
    base = f"/api/leads/{lead['id']}"
    jreq(app, "POST", base + "/notes", {"body": "first"})
    jreq(app, "PATCH", base, {"notes": "second"})
    assert [n["body"] for n in jreq(app, "GET", base + "/notes")[1]["notes"]] == ["second", "first"]


# ---------------------------------------------------------------- pipeline board

def test_pipeline_lane_query(app):
    """The Pipeline page asks for one lane at a time: one status, starred, newest first."""
    lead = first_lead(app)
    jreq(app, "PUT", f"/api/leads/{lead['id']}/favorite", {"favorite": True})
    for status in ("qualified", "site_built", "contacted", "won", "lost", "opted_out"):
        assert jreq(app, "PATCH", f"/api/leads/{lead['id']}", {"status": status})[0] == 200
        q = f"status={status}&favorite=1&per_page=100&sort=updated_at&dir=desc"
        code, data = jreq(app, "GET", f"/api/leads?{q}")
        assert code == 200 and [r["id"] for r in data["rows"]] == [lead["id"]]
        assert data["total"] == 1 and data["rows"][0]["status"] == status
        other = "won" if status != "won" else "lost"
        assert jreq(app, "GET", f"/api/leads?status={other}&favorite=1")[1]["total"] == 0


def test_ui_has_pipeline_and_new_shortcuts():
    html = (web.STATIC_DIR / "index.html").read_text(encoding="utf-8")
    js = (web.STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert 'href="#/pipeline"' in html and 'id="page-pipeline"' in html
    assert 'id="home-strip"' in html
    for fn in ("async function loadPipeline", "function renderPipeline",
               "async function openLead(ref, opts", "function homeFavRow"):
        assert fn in js
