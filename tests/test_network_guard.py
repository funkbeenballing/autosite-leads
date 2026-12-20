import socket
import urllib.request

import pytest

from conftest import NetworkBlocked
from autosite import db, osm
from autosite.finder import find_osm
from autosite.places import BBox


def test_real_network_is_blocked():
    with pytest.raises(NetworkBlocked):
        urllib.request.urlopen("https://overpass-api.de/api/interpreter")
    with pytest.raises(NetworkBlocked):
        urllib.request.build_opener().open("https://nominatim.openstreetmap.org/")
    with pytest.raises(NetworkBlocked):
        socket.getaddrinfo("example.com", 443)
    with pytest.raises(NetworkBlocked):
        osm.http_transport()("[out:json];")   # the real transport cannot sneak out


def test_loopback_is_allowed():
    socket.getaddrinfo("127.0.0.1", 80)
    socket.getaddrinfo("localhost", 80)


def test_osm_city_is_the_businesss_town_and_area_the_search_label():
    conn = db.connect(":memory:")
    db.init_db(conn)
    data = {"elements": [
        {"type": "node", "id": 1, "tags": {"name": "Oak Park Pizza", "amenity": "restaurant",
                                            "addr:city": "Oak Park"}},
        {"type": "node", "id": 2, "tags": {"name": "No Town Diner", "amenity": "restaurant"}},
    ]}
    find_osm(conn, lambda q: data, niche="restaurants", city="Chicago, IL",
             bbox=BBox(41.6, -87.9, 42.0, -87.5))
    rows = {r["name"]: (r["city"], r["area"]) for r in conn.execute("SELECT * FROM leads")}
    assert rows == {"Oak Park Pizza": ("Oak Park", "Chicago, IL"),
                    "No Town Diner": ("Chicago, IL", "Chicago, IL")}
    assert db.query_leads(conn, {"city": "Chicago"})[1] == 2     # matches the area
    assert db.query_leads(conn, {"city": "Oak Park"})[1] == 1    # or the town
