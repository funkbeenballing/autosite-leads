"""County boundaries: decoding, names, containment, tiling. Offline."""

import pytest

from autosite import counties


def test_decode_milwaukee_bbox():
    m = counties.get("55079")
    assert m.name == "Milwaukee" and m.state == "WI"
    assert m.display == "Milwaukee County, WI"
    assert -88.10 < m.bbox.west < -88.0 and -87.85 < m.bbox.east < -87.80
    assert 42.80 < m.bbox.south < 42.90 and 43.15 < m.bbox.north < 43.25
    assert counties.get("99999") is None


def test_all_counties_and_states():
    assert len(counties.all_counties()) > 3000
    st = {s["abbr"]: s for s in counties.states()}
    assert st["WI"]["name"] == "Wisconsin" and st["WI"]["fips"] == "55"
    assert counties.states() == sorted(counties.states(), key=lambda s: s["name"])
    assert counties.STATE_FIPS["55"] == "WI" and len(counties.STATE_FIPS) >= 52


def test_contains_point_in_polygon():
    m = counties.get("55079")
    assert counties.contains(m, 43.04, -87.91)            # downtown Milwaukee
    assert not counties.contains(m, 43.07, -89.40)        # Madison
    assert not counties.contains(m, 43.04, -87.50)        # out in Lake Michigan, past the tolerance


def test_contains_tolerance():
    m = counties.get("55079")
    x, y = m.polygons[0][0][0]                            # a point on the boundary
    assert counties.contains(m, y, x, tol_deg=0.01)
    assert counties.contains(m, y + 0.004, x + 0.004, tol_deg=0.01)   # just off an edge
    assert not counties.contains(m, 43.0, m.bbox.east + 0.5)


def test_contains_respects_holes():
    outer = [(0, 0), (10, 0), (10, 10), (0, 10)]
    hole = [(4, 4), (6, 4), (6, 6), (4, 6)]
    from autosite.places import BBox
    c = counties.County(fips="00000", name="X", state="WI", display="X County, WI",
                        bbox=BBox(0, 0, 10, 10), polygons=[[outer, hole]])
    assert counties.contains(c, 2, 2, tol_deg=0)
    assert not counties.contains(c, 5, 5, tol_deg=0)      # inside the hole
    assert counties.contains(c, 5, 5, tol_deg=1.5)        # but near its edge


def test_display_rules():
    assert counties.get("22071").display == "Orleans Parish, LA"
    assert counties.get("11001").display == "District of Columbia"
    assert counties.get("51510").display == "Alexandria city, VA"
    assert counties.get("24510").display == "Baltimore city, MD"
    assert counties.get("29510").display == "St. Louis city, MO"
    ak = counties.get("02275")
    assert ak.display == "Wrangell, AK"
    assert counties.get("17031").display == "Cook County, IL"
    assert counties.get("51059").display == "Fairfax County, VA"      # not an independent city


def test_find_by_name():
    assert counties.find("Milwaukee County, WI").fips == "55079"
    assert counties.find("milwaukee county wisconsin").fips == "55079"
    assert counties.find("Orleans Parish, LA").fips == "22071"
    assert counties.find("Richmond city, VA").fips == "51760"
    assert counties.find("Richmond County, VA").fips == "51159"
    assert counties.find("Waukesha").fips == "55133"          # unique without a state
    assert counties.find("Washington") is None                # ambiguous: many states
    assert counties.find("Washington County, WI").fips == "55131"
    assert counties.find("Nowhere County, WI") is None
    assert counties.find("") is None


def test_tiles_small_and_large():
    m = counties.get("55079")
    assert counties.tiles(m) == [m.bbox]
    big = counties.get("06071")                               # San Bernardino
    tiles = counties.tiles(big)
    assert len(tiles) > 1
    for t in tiles:
        assert t.north - t.south <= 0.75 + 1e-9 and t.east - t.west <= 0.75 + 1e-9
    # every tile overlaps the county's bounding box
    b = big.bbox
    assert all(t.south < b.north and t.north > b.south and t.west < b.east and t.east > b.west
               for t in tiles)


def test_alaska_antimeridian():
    ale = counties.get("02016")                               # Aleutians West
    assert ale.bbox.west < -180                               # normalised past the dateline
    assert counties.contains(ale, 51.9, 176.5) in (True, False)   # lon > 0 is shifted, no crash
    for t in counties.tiles(ale):
        assert -180 <= t.west < t.east <= 180                 # valid for Overpass


def test_normalize_fips():
    assert counties.normalize_fips(["55079", "55133", "55079"]) == ["55079", "55133"]
    with pytest.raises(ValueError, match="county code"):
        counties.normalize_fips(["55079", "12"])
    with pytest.raises(ValueError, match="at most 2"):
        counties.normalize_fips(["55079", "55133", "55131"], maximum=2)
