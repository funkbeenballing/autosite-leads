import urllib.parse

import pytest

from autosite import db, geocode
from autosite.geocode import GeocodeError, resolve_area


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


AUSTIN = [{"boundingbox": ["30.0987", "30.5168", "-97.9384", "-97.5605"],
           "display_name": "Austin, Travis County, Texas, United States"}]


class FakeGeo:
    def __init__(self, data):
        self.data, self.urls = data, []

    def __call__(self, url):
        self.urls.append(url)
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


def no_overpass(q):
    raise AssertionError("overpass should not be called")


def test_preset_needs_no_network(conn):
    a = resolve_area(conn, "Milwaukee, WI", transport=FakeGeo(AssertionError()),
                     overpass=no_overpass)
    assert a.source == "preset" and a.display == "Milwaukee, WI"
    # No state: unique preset by city name.
    assert resolve_area(conn, "chicago", transport=FakeGeo([])).display == "Chicago, IL"


def test_nominatim_then_cache(conn):
    geo = FakeGeo(AUSTIN)
    a = resolve_area(conn, "austin texas", transport=geo, overpass=no_overpass)
    assert a.source == "nominatim" and a.display == "Austin, TX" and a.key == "austin, tx"
    assert a.bbox.south == pytest.approx(30.0987) and a.bbox.east == pytest.approx(-97.5605)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(geo.urls[0]).query)
    assert q["q"] == ["Austin, Texas"] and q["countrycodes"] == ["us"]
    assert q["format"] == ["jsonv2"] and q["featureType"] == ["city"]
    b = resolve_area(conn, "Austin, TX", transport=FakeGeo(AssertionError("no net")))
    assert b.source == "cache" and b.bbox == a.bbox and len(geo.urls) == 1


def test_state_filled_in_from_nominatim(conn):
    a = resolve_area(conn, "austin", transport=FakeGeo(AUSTIN), overpass=no_overpass)
    assert a.display == "Austin, TX"


def test_rejects_county_sized_box(conn):
    huge = [{"boundingbox": ["36.9", "42.5", "-91.5", "-87.0"], "display_name": "Illinois"}]
    with pytest.raises(GeocodeError, match="too big"):
        resolve_area(conn, "Springfield, IL", transport=FakeGeo(huge), overpass=no_overpass)
    assert conn.execute("SELECT COUNT(*) FROM geocache").fetchone()[0] == 0


def test_tiny_box_is_padded(conn):
    tiny = [{"boundingbox": ["43.0", "43.001", "-88.0", "-87.999"], "display_name": "X"}]
    a = resolve_area(conn, "Tinyville, WI", transport=FakeGeo(tiny))
    assert a.bbox.north - a.bbox.south >= geocode.MIN_SIDE_DEG - 1e-9


def test_overpass_fallback(conn):
    seen = []

    def overpass(q):
        seen.append(q)
        return {"elements": [
            {"type": "relation", "id": 1, "tags": {"admin_level": "6"},
             "bounds": {"minlat": 38.0, "minlon": -91.0, "maxlat": 39.0, "maxlon": -90.0}},
            {"type": "relation", "id": 2, "tags": {"admin_level": "8"},
             "bounds": {"minlat": 38.53, "minlon": -90.32, "maxlat": 38.77, "maxlon": -90.17}},
        ]}
    a = resolve_area(conn, "St. Louis, MO", transport=FakeGeo([]), overpass=overpass)
    assert a.source == "overpass" and a.display == "St. Louis, MO"
    assert a.bbox.south == 38.53
    assert '"ISO3166-2"="US-MO"' in seen[0] and '["name"="St. Louis"]' in seen[0]
    assert "out bb" in seen[0]


def test_network_failure_then_fallback_and_clear_error(conn):
    def overpass(q):
        return {"elements": []}
    with pytest.raises(GeocodeError, match="couldn't find the city"):
        resolve_area(conn, "Nowhereville", transport=FakeGeo(OSError("offline")),
                     overpass=overpass)


def test_overpass_query_escapes_quotes():
    q = geocode.overpass_query('Bad"Name', None)
    assert 'Bad\\"Name' in q and '"ISO3166-1"="US"' in q


def test_empty_city(conn):
    with pytest.raises(GeocodeError):
        resolve_area(conn, "  ", transport=FakeGeo([]))


def test_offline_error_says_so(conn):
    def down(q):
        raise OSError("no route")
    with pytest.raises(GeocodeError, match="Can't reach the map services"):
        resolve_area(conn, "Boise, ID", transport=FakeGeo(OSError("offline")), overpass=down)


def test_overpass_remark_error_is_a_failure(conn):
    bad = {"elements": [], "remark": "runtime error: Query timed out"}
    with pytest.raises(GeocodeError) as e:
        resolve_area(conn, "Boise, ID", transport=FakeGeo([]), overpass=lambda q: bad)
    assert "Overpass found no boundary" not in str(e.value)
    assert "Query timed out" in e.value.detail


def test_geocode_friendly_messages_and_detail(conn, monkeypatch):
    from autosite import osm

    def fail(exc):
        def send(q):
            raise exc
        return send
    with pytest.raises(GeocodeError) as e:
        resolve_area(conn, "Boise, ID", transport=FakeGeo(osm.OSMError(osm.MSG_BUSY, "x")),
                     overpass=fail(osm.OSMError(osm.MSG_BUSY, "HTTP 429")))
    assert "busy" in str(e.value) and "HTTP 429" in e.value.detail
    assert "Traceback" not in str(e.value) and "Errno" not in str(e.value)
