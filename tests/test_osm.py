from autosite import db, osm
from autosite.cli import main
from autosite.finder import find_osm
from autosite.places import BBox
from autosite.qualify import qualify_all

import pytest


def el(i, **tags):
    return {"type": "node", "id": i, "lat": 43.0, "lon": -87.9, "tags": tags}


ELEMENTS = [
    el(1, name="Bay View Auto Clinic", phone="+1 414-555-0101",
       **{"addr:housenumber": "100", "addr:street": "S Kinnickinnic Ave",
          "addr:city": "Milwaukee", "addr:state": "WI", "addr:postcode": "53207"}),
    el(2, name="Riverwest Garage", website="https://riverwestgarage.com"),
    el(3, name="Midas", phone="414-555-0103"),
    el(4, name="Tosa Tire & Brake", **{"contact:facebook": "x",
                                       "contact:website": "https://facebook.com/tosatire"}),
    el(5, name="Old Shop", **{"disused:shop": "car_repair"}),
    {"type": "way", "id": 6, "center": {"lat": 43.1, "lon": -87.95},
     "tags": {"name": "South Side Motors", "contact:phone": "(414) 555-0106; 414-555-9999"}},
    el(7, shop="car_repair"),  # no name: dropped
]


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


def fake(query):
    fake.last = query
    return {"elements": ELEMENTS}


def test_query_has_every_tag_and_bbox():
    q = osm.build_query(['["shop"="car_repair"]', '["craft"="car_repair"]'],
                        BBox(42.8, -88.1, 43.2, -87.8))
    assert q.count("nwr") == 2 and "(42.8,-88.1,43.2,-87.8)" in q
    assert q.startswith("[out:json]") and "out center tags" in q


def test_parse_element_fields():
    p = osm.parse_element(ELEMENTS[0], "Auto repair shop", "Milwaukee, WI")
    assert p["place_id"] == "osm:node/1"
    assert p["address"] == "100 S Kinnickinnic Ave, Milwaukee, WI 53207"
    assert "Bay+View+Auto+Clinic" in p["maps_url"]
    w = osm.parse_element(ELEMENTS[5], "Auto repair shop")
    assert w["phone"] == "(414) 555-0106" and w["place_id"] == "osm:way/6"
    assert osm.parse_element(ELEMENTS[6], "x") is None


def test_find_osm_saves_and_qualifies(conn):
    r = find_osm(conn, fake, niche="auto repair", city="Milwaukee, WI")
    assert r.inserted == 5 and r.skipped_closed == 1 and r.requests == 1
    assert '["shop"="car_repair"]' in fake.last
    counts = qualify_all(conn)
    assert counts == {"qualified": 3, "has_website": 1, "disqualified": 1}
    reason = conn.execute(
        "SELECT status_reason FROM leads WHERE name='Bay View Auto Clinic'").fetchone()[0]
    assert "unverified" in reason
    assert {r[0] for r in conn.execute("SELECT DISTINCT source FROM leads")} == {"osm"}


def test_google_listing_of_same_shop_fills_gaps(conn):
    find_osm(conn, fake, niche="auto repair", city="Milwaukee, WI")
    out = db.upsert_lead(conn, {"place_id": "g1", "name": "Bay View Auto Clinic",
                                "phone": "(414) 555-0101", "rating": 4.8,
                                "review_count": 120, "website": None})
    assert out == "duplicate"
    row = conn.execute("SELECT rating, review_count FROM leads WHERE place_id='osm:node/1'").fetchone()
    assert tuple(row) == (4.8, 120)


def test_niche_without_osm_tags_errors(conn):
    with pytest.raises(ValueError, match="google"):
        find_osm(conn, fake, niche="pressure washing", city="Milwaukee, WI")


def test_prune_leaves_osm_rows(conn):
    find_osm(conn, fake, niche="auto repair", city="Milwaukee, WI")
    conn.execute("UPDATE leads SET fetched_at='2000-01-01T00:00:00+00:00'")
    assert db.prune_places_content(conn, "2020-01-01T00:00:00+00:00") == 0


def test_cli_without_key_uses_osm(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOSITE_DB", str(tmp_path / "x.db"))
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "")
    monkeypatch.setattr(osm, "http_transport", lambda: fake)
    assert main(["find", "--niche", "auto repair", "--city", "Milwaukee, WI"]) == 0
    out = capsys.readouterr().out
    assert "OpenStreetMap" in out and "qualified" in out


def test_old_database_gets_source_column(tmp_path):
    path = tmp_path / "old.db"
    c = db.connect(path)
    c.executescript(db.SCHEMA.replace(
        "    source        TEXT NOT NULL DEFAULT 'google',  -- google | osm\n", ""))
    c.execute("INSERT INTO leads (place_id, name, created_at, updated_at) VALUES ('p','A','t','t')")
    c.commit()
    db.init_db(c)
    assert c.execute("SELECT source FROM leads").fetchone()[0] == "google"


# ---------------------------------------------------------------- transport failures

import http.client
import io
import json
import socket
import ssl
import types
import urllib.error


class _Resp:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        if isinstance(self.payload, BaseException):
            raise self.payload
        return (self.payload if isinstance(self.payload, bytes)
                else json.dumps(self.payload).encode())


@pytest.fixture(autouse=True)
def naps(monkeypatch):
    """Never really sleep; record the waits."""
    waits = []
    monkeypatch.setattr(osm, "time", types.SimpleNamespace(sleep=waits.append))
    return waits


def _patch_urlopen(monkeypatch, outcomes):
    """outcomes: one per mirror call; an exception is raised, anything else is returned."""
    seen = []

    def fake_urlopen(req, timeout=None, **kw):
        assert kw.get('context') is not None   # always via autosite.net
        seen.append((req.full_url, timeout))
        out = outcomes[min(len(seen), len(outcomes)) - 1]
        if isinstance(out, BaseException):
            raise out
        return _Resp(out)
    monkeypatch.setattr(osm.urllib.request, "urlopen", fake_urlopen)
    return seen


def test_query_timeout_and_client_timeout(monkeypatch):
    seen = _patch_urlopen(monkeypatch, [{"elements": []}])
    osm.http_transport()("q")
    assert seen[0][1] == 120
    assert "[timeout:180]" in osm.build_query(["[shop=x]"], BBox(1, 2, 3, 4))


def test_remark_error_on_200_tries_next_mirror(monkeypatch):
    bad = {"elements": [{"x": 1}], "remark": "runtime error: Query timed out in \"query\""}
    seen = _patch_urlopen(monkeypatch, [bad, {"elements": []}])
    assert osm.http_transport()("q") == {"elements": []}
    assert len(seen) == 2


def test_remark_error_everywhere_is_a_failure_with_detail(monkeypatch):
    bad = {"elements": [], "remark": "runtime error: Query timed out"}
    _patch_urlopen(monkeypatch, [bad])
    with pytest.raises(osm.OSMError) as e:
        osm.http_transport()("q")
    assert str(e.value) == osm.MSG_BUSY
    assert "Query timed out" in e.value.detail
    assert all(u in e.value.detail for u in osm.OVERPASS_URLS)  # every mirror's failure kept


def test_other_remark_error_says_incomplete(monkeypatch):
    _patch_urlopen(monkeypatch, [{"elements": [], "remark": "runtime error: something odd"}])
    with pytest.raises(osm.OSMError, match="incomplete"):
        osm.http_transport()("q")


def test_harmless_remark_is_fine(monkeypatch):
    _patch_urlopen(monkeypatch, [{"elements": [], "remark": "note: all good"}])
    assert osm.http_transport()("q")["elements"] == []


@pytest.mark.parametrize("exc,message", [
    (urllib.error.URLError(socket.gaierror(-2, "Name or service not known")), osm.MSG_UNREACHABLE),
    (ConnectionRefusedError("refused"), osm.MSG_UNREACHABLE),
    (urllib.error.URLError(ConnectionRefusedError("refused")), osm.MSG_UNREACHABLE),
    (urllib.error.HTTPError("u", 429, "Too Many", {}, io.BytesIO()), osm.MSG_BUSY),
    (urllib.error.HTTPError("u", 504, "Gateway", {}, io.BytesIO()), osm.MSG_BUSY),
    (TimeoutError("timed out"), osm.MSG_SLOW),
    (urllib.error.URLError(socket.timeout("timed out")), osm.MSG_SLOW),
    (http.client.IncompleteRead(b"abc"), osm.MSG_OTHER),
    (OSError("connection reset"), osm.MSG_UNREACHABLE),
    (ValueError("bad json"), osm.MSG_OTHER),
])
def test_friendly_errors(monkeypatch, exc, message):
    _patch_urlopen(monkeypatch, [exc])
    with pytest.raises(osm.OSMError) as e:
        osm.http_transport()("q")
    assert str(e.value) == message
    assert e.value.detail  # technical detail kept


def test_bad_json_and_non_object_fail(monkeypatch):
    _patch_urlopen(monkeypatch, [b"<html>busy</html>"])
    with pytest.raises(osm.OSMError):
        osm.http_transport()("q")
    _patch_urlopen(monkeypatch, [[1, 2]])
    with pytest.raises(osm.OSMError):
        osm.http_transport()("q")


def test_first_mirror_down_second_ok(monkeypatch):
    _patch_urlopen(monkeypatch, [OSError("down"), {"elements": [1]}])
    assert osm.http_transport()("q") == {"elements": [1]}


CERT = ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired")


@pytest.mark.parametrize("exc", [
    urllib.error.URLError(CERT),
    urllib.error.URLError(ssl.SSLError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] self-signed")),
    CERT,
])
def test_cert_errors_are_their_own_kind(monkeypatch, exc):
    assert osm.classify_failure(exc)[0] == "cert"
    _patch_urlopen(monkeypatch, [exc])
    with pytest.raises(osm.OSMError) as e:
        osm.http_transport()("q")
    assert str(e.value) == osm.MSG_CERT
    assert "pip install --upgrade certifi" in osm.MSG_CERT
    assert "CERTIFICATE_VERIFY_FAILED" in e.value.detail
    assert all(u in e.value.detail for u in osm.OVERPASS_URLS)


def test_cert_beats_other_failures():
    assert osm.friendly_message(["busy", "cert", "broken"]) == osm.MSG_CERT


def test_error_page_with_200_is_broken(monkeypatch):
    page = b"runtime error: open64: 2 No such file or directory /opt/osm/db//osm3s_osm_base"
    _patch_urlopen(monkeypatch, [page])
    with pytest.raises(osm.OSMError) as e:
        osm.http_transport()("q")
    assert str(e.value) == osm.MSG_BROKEN
    assert "open64" in e.value.detail
    assert osm.classify_failure(json.JSONDecodeError("x", "y", 0))[0] == "broken"


def test_busy_main_server_is_retried_once_after_a_wait(monkeypatch, naps):
    busy = urllib.error.HTTPError("u", 429, "Too Many", {}, io.BytesIO())
    seen = _patch_urlopen(monkeypatch, [busy, {"elements": [1]}])
    assert osm.http_transport()("q") == {"elements": [1]}
    assert naps == [osm.BUSY_RETRY_WAIT]
    assert [u for u, _ in seen] == [osm.OVERPASS_URLS[0]] * 2


def test_busy_twice_moves_on_to_the_backup(monkeypatch, naps):
    busy = urllib.error.HTTPError("u", 504, "Gateway", {}, io.BytesIO())
    seen = _patch_urlopen(monkeypatch, [busy, busy, {"elements": []}])
    assert osm.http_transport()("q") == {"elements": []}
    assert [u for u, _ in seen] == [osm.OVERPASS_URLS[0]] * 2 + [osm.OVERPASS_URLS[1]]
    assert len(naps) == 1      # one retry only, none for the backup


def test_mirror_list():
    assert osm.OVERPASS_URLS[0] == "https://overpass-api.de/api/interpreter"
    assert not any("kumi" in u for u in osm.OVERPASS_URLS)
