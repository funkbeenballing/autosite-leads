"""Saved regions: db functions and the /api/regions endpoints."""

import pytest

from autosite import db
from test_server import app, jreq  # noqa: F401  (fixture reuse)

MKE = ["55079", "55133", "55089", "55131"]


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


def test_create_and_list(conn):
    r = db.create_region(conn, "  Milwaukee   metro ", MKE + ["55079"])
    assert r["name"] == "Milwaukee metro" and r["counties"] == MKE   # deduped, order kept
    assert db.get_region(conn, r["id"])["counties"] == MKE
    assert [x["name"] for x in db.list_regions(conn)] == ["Milwaukee metro"]


def test_validation(conn):
    with pytest.raises(ValueError, match="name"):
        db.create_region(conn, "", MKE)
    with pytest.raises(ValueError, match="name"):
        db.create_region(conn, "x" * 61, MKE)
    with pytest.raises(ValueError, match="at least one county"):
        db.create_region(conn, "Empty", [])
    with pytest.raises(ValueError, match="county code"):
        db.create_region(conn, "Bad", ["nope"])
    many = [c.fips for c in __import__("autosite.counties", fromlist=["x"]).all_counties()[:31]]
    with pytest.raises(ValueError, match="at most 30"):
        db.create_region(conn, "Big", many)


def test_duplicate_name_is_case_insensitive(conn):
    db.create_region(conn, "North", ["55079"])
    with pytest.raises(db.DuplicateRegion, match="already have a region called"):
        db.create_region(conn, "NORTH", ["55133"])


def test_update_and_delete(conn):
    a = db.create_region(conn, "A", ["55079"])
    db.create_region(conn, "B", ["55133"])
    u = db.update_region(conn, a["id"], counties=MKE)
    assert u["counties"] == MKE and u["name"] == "A"
    assert db.update_region(conn, a["id"], name="A2")["name"] == "A2"
    with pytest.raises(db.DuplicateRegion):
        db.update_region(conn, a["id"], name="b")
    assert db.update_region(conn, 999, name="Z") is None
    assert db.delete_region(conn, a["id"]) is True
    assert db.delete_region(conn, a["id"]) is False


def test_existing_database_gets_the_table(tmp_path):
    path = tmp_path / "old.db"
    c = db.connect(path)
    db.init_db(c)
    c.execute("DROP TABLE regions")          # a database from before regions existed
    c.commit()
    c.close()
    c = db.connect(path)
    db.init_db(c)
    assert db.list_regions(c) == []
    db.create_region(c, "Ok", ["55079"])


# ---------------------------------------------------------------- API

def test_api_crud(app):  # noqa: F811
    status, data = jreq(app, "GET", "/api/regions")
    assert (status, data) == (200, {"regions": []})
    status, data = jreq(app, "POST", "/api/regions", {"name": "Milwaukee metro", "counties": MKE})
    assert status == 201
    r = data["region"]
    assert r["name"] == "Milwaukee metro" and r["created_at"] and r["updated_at"]
    assert r["counties"][0] == {"fips": "55079", "name": "Milwaukee",
                                "display": "Milwaukee County, WI", "state": "WI"}
    rid = r["id"]
    status, data = jreq(app, "GET", "/api/regions")
    assert [x["id"] for x in data["regions"]] == [rid]
    status, data = jreq(app, "PUT", f"/api/regions/{rid}", {"counties": ["55079"]})
    assert status == 200 and len(data["region"]["counties"]) == 1
    status, data = jreq(app, "PUT", f"/api/regions/{rid}", {"name": "Renamed"})
    assert data["region"]["name"] == "Renamed" and len(data["region"]["counties"]) == 1
    assert jreq(app, "DELETE", f"/api/regions/{rid}") == (200, {"ok": True})
    assert jreq(app, "DELETE", f"/api/regions/{rid}")[0] == 404
    assert jreq(app, "PUT", f"/api/regions/{rid}", {"name": "x"})[0] == 404


def test_api_errors(app):  # noqa: F811
    assert jreq(app, "POST", "/api/regions", {"name": "", "counties": MKE})[0] == 400
    assert jreq(app, "POST", "/api/regions", {"name": "A", "counties": []})[0] == 400
    assert jreq(app, "POST", "/api/regions", {"name": "A", "counties": ["bad"]})[0] == 400
    jreq(app, "POST", "/api/regions", {"name": "A", "counties": MKE})
    status, data = jreq(app, "POST", "/api/regions", {"name": "a", "counties": MKE})
    assert status == 409 and "already have a region" in data["error"]
    status, _ = jreq(app, "PUT", "/api/regions/1", {})
    assert status == 400
