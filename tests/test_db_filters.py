import pytest

from autosite import db


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


def add(conn, pid, name, **kw):
    lead = {"place_id": pid, "name": name, **kw}
    db.upsert_lead(conn, lead)
    status = kw.get("status")
    if status:
        conn.execute("UPDATE leads SET status=? WHERE place_id=?", (status, pid))
    conn.commit()


@pytest.fixture
def seeded(conn):
    run = db.create_run(conn, query="q", niche="restaurants", city="Chicago, IL", source="osm")
    add(conn, "osm:node/1", "Alpha Diner", phone="312-555-0001", city="Chicago, IL",
        niche="restaurants", source="osm", status="qualified", last_run_id=run)
    add(conn, "osm:node/2", "beta Cafe", city="Chicago, IL", niche="cafes", source="osm",
        website="https://beta.example", status="has_website", rating=4.5, last_run_id=run)
    add(conn, "g3", "Gamma Pipes", phone="(414) 555-0003", city="Milwaukee, WI",
        niche="plumbers", source="google", status="qualified", rating=3.9,
        website="https://facebook.com/gamma", address="1 Main St")
    add(conn, "g4", "Delta 100% Burgers_", city="Chicago, IL", niche="restaurants",
        status="disqualified", brand="McDonald's")
    return run


def names(rows):
    return [r["name"] for r in rows]


def test_no_filters_sorted_by_name(conn, seeded):
    rows, total = db.query_leads(conn, {})
    assert total == 4
    assert names(rows) == ["Alpha Diner", "beta Cafe", "Delta 100% Burgers_", "Gamma Pipes"]


def test_status_niche_city_source(conn, seeded):
    assert db.query_leads(conn, {"status": "qualified"})[1] == 2
    assert db.query_leads(conn, {"status": "qualified,has_website"})[1] == 3
    assert db.query_leads(conn, {"status": ["disqualified"]})[1] == 1
    assert db.query_leads(conn, {"niche": "Restaurants"})[1] == 2
    assert db.query_leads(conn, {"city": "chicago"})[1] == 3
    assert db.query_leads(conn, {"city": "Chicago, IL"})[1] == 3
    assert db.query_leads(conn, {"source": "osm"})[1] == 2


def test_website_and_phone(conn, seeded):
    # "none" = qualified (even with a social page) or no website at all,
    # chains excluded; "has" = a real website.
    assert set(names(db.query_leads(conn, {"website": "none"})[0])) == \
        {"Alpha Diner", "Gamma Pipes"}
    assert names(db.query_leads(conn, {"website": "has"})[0]) == ["beta Cafe"]
    assert db.query_leads(conn, {"website": "any"})[1] == 4
    assert db.query_leads(conn, {"has_phone": True})[1] == 2
    assert db.query_leads(conn, {"has_phone": "true"})[1] == 2
    assert db.query_leads(conn, {"has_phone": "0"})[1] == 2
    assert db.query_leads(conn, {"has_phone": ""})[1] == 4


def test_text_search_is_literal(conn, seeded):
    assert names(db.query_leads(conn, {"q": "gamma"})[0]) == ["Gamma Pipes"]
    assert names(db.query_leads(conn, {"q": "main st"})[0]) == ["Gamma Pipes"]
    assert names(db.query_leads(conn, {"q": "414-555"})[0]) == ["Gamma Pipes"]
    # LIKE wildcards are escaped, so % and _ only match themselves.
    assert names(db.query_leads(conn, {"q": "100%"})[0]) == ["Delta 100% Burgers_"]
    assert db.query_leads(conn, {"q": "%"})[1] == 1
    assert db.query_leads(conn, {"q": "'; DROP TABLE leads; --"})[1] == 0
    assert conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 4


def test_run_filter(conn, seeded):
    assert set(names(db.query_leads(conn, {"run_id": seeded})[0])) == {"Alpha Diner", "beta Cafe"}
    assert db.query_leads(conn, {"run_id": str(seeded)})[1] == 2
    assert db.query_leads(conn, {"run_id": "nope"})[1] == 0


def test_sort_whitelist_and_paging(conn, seeded):
    rows, _ = db.query_leads(conn, {}, sort="rating", direction="desc")
    assert names(rows)[:2] == ["beta Cafe", "Gamma Pipes"]  # empty ratings last
    rows, _ = db.query_leads(conn, {}, sort="rating", direction="asc")
    assert names(rows)[:2] == ["Gamma Pipes", "beta Cafe"]
    # Unknown sort names fall back to name instead of reaching SQL.
    rows, _ = db.query_leads(conn, {}, sort="name; DROP TABLE leads", direction="sideways")
    assert names(rows)[0] == "Alpha Diner"
    page, total = db.query_leads(conn, {}, limit=2, offset=2)
    assert total == 4 and names(page) == ["Delta 100% Burgers_", "Gamma Pipes"]
    assert len(db.all_matching_leads(conn, {})) == 4


def test_derived_fields(conn, seeded):
    rows = {r["name"]: r for r in db.all_matching_leads(conn, {})}
    assert rows["Alpha Diner"]["osm_url"] == "https://www.openstreetmap.org/node/1"
    assert rows["Alpha Diner"]["unverified"] is True
    assert rows["Gamma Pipes"]["osm_url"] is None and rows["Gamma Pipes"]["unverified"] is False
    assert rows["Delta 100% Burgers_"]["brand"] == "McDonald's"


def test_facets(conn, seeded):
    f = db.facets(conn)
    assert f["statuses"] == {"qualified": 2, "disqualified": 1, "has_website": 1}
    assert f["cities"] == {"Chicago, IL": 3, "Milwaukee, WI": 1}
    assert f["niches"]["restaurants"] == 2
    assert f["sources"] == {"osm": 2, "google": 2}
    s = db.stats(conn)
    assert s["total"] == 4 and s["runs"] == 1


def test_update_lead(conn, seeded):
    lead_id = db.query_leads(conn, {"q": "Alpha"})[0][0]["id"]
    row = db.update_lead(conn, lead_id, status="contacted", notes="called Mon")
    assert row["status"] == "contacted" and row["notes"] == "called Mon"
    # Old-style notes= adds a note; empty text or a repeat never wipes history.
    assert db.update_lead(conn, lead_id, notes="")["notes"] == "called Mon"
    assert db.update_lead(conn, lead_id, notes="called Mon")["note_count"] == 1
    row = db.update_lead(conn, lead_id, notes="left voicemail")
    assert row["notes"] == "left voicemail" and row["note_count"] == 2
    assert db.update_lead(conn, 9999, notes="x") is None
    with pytest.raises(ValueError):
        db.update_lead(conn, lead_id, status="bogus")


def test_upsert_keeps_city_and_sets_run(conn):
    db.upsert_lead(conn, {"place_id": "p", "name": "A", "city": "Chicago, IL", "last_run_id": 1})
    db.upsert_lead(conn, {"place_id": "p", "name": "A", "city": "Evanston, IL", "last_run_id": 2,
                          "brand": "Subway"})
    row = conn.execute("SELECT city, last_run_id, brand FROM leads").fetchone()
    assert tuple(row) == ("Chicago, IL", 2, "Subway")
    db.upsert_lead(conn, {"place_id": "p", "name": "A"})  # no run: keeps the last one
    assert conn.execute("SELECT last_run_id FROM leads").fetchone()[0] == 2


def test_runs(conn):
    rid = db.create_run(conn, query="plumbers in austin", niche="plumbers", city="Austin, TX",
                        source="osm", website="none", require_phone=True)
    r = db.get_run(conn, rid)
    assert r["status"] == "running" and r["require_phone"] is True and r["started_at"]
    db.finish_run(conn, rid, found=10, new=7, qualified=5, summary={"found": 10})
    r = db.get_run(conn, rid)
    assert r["status"] == "done" and r["finished_at"] and r["summary"] == {"found": 10}
    assert r["new"] == 7
    db.finish_run(conn, db.create_run(conn, query="x"), status="error", message="boom")
    runs = db.list_runs(conn)
    assert [x["status"] for x in runs] == ["error", "done"]
    assert db.get_run(conn, 999) is None
    with pytest.raises(ValueError):
        db.create_run(conn, **{"query": "x", "id; DROP TABLE runs": 1})


def test_old_database_migrates(tmp_path):
    path = tmp_path / "old.db"
    c = db.connect(path)
    c.executescript("""
        CREATE TABLE leads (id INTEGER PRIMARY KEY AUTOINCREMENT, place_id TEXT UNIQUE,
            name TEXT NOT NULL, phone TEXT, address TEXT, category TEXT, rating REAL,
            review_count INTEGER, website TEXT, status TEXT NOT NULL DEFAULT 'new',
            status_reason TEXT, maps_url TEXT, niche TEXT, source_query TEXT,
            fetched_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO leads (place_id, name, created_at, updated_at) VALUES ('p','Old','t','t');
    """)
    c.commit()
    db.init_db(c)
    cols = {r["name"] for r in c.execute("PRAGMA table_info(leads)")}
    assert {"source", "city", "brand", "notes", "last_run_id"} <= cols
    rows, total = db.query_leads(c, {"website": "none"})
    assert total == 1 and rows[0]["source"] == "google" and rows[0]["city"] is None
    db.init_db(c)  # running again is harmless
    assert db.list_runs(c) == [] and db.facets(c)["cities"] == {}


# ---------------------------------------------------------------- favorites and notes

def lead_id(conn, name):
    return conn.execute("SELECT id FROM leads WHERE name = ?", (name,)).fetchone()["id"]


def test_set_favorite_filter_stats_and_sort(conn, seeded):
    a, b = lead_id(conn, "Alpha Diner"), lead_id(conn, "beta Cafe")
    assert db.get_lead(conn, a)["favorite"] is False
    on = db.set_favorite(conn, a, True)
    assert on["favorite"] is True and on["favorited_at"]
    db.set_favorite(conn, b, True)
    assert db.set_favorite(conn, 9999, True) is None
    assert names(db.query_leads(conn, {"favorite": "true"})[0]) == ["Alpha Diner", "beta Cafe"]
    assert db.query_leads(conn, {"favorite": "false"})[1] == 2
    assert db.query_leads(conn, {"favorite": ""})[1] == 4
    assert db.stats(conn)["favorites"] == 2
    conn.execute("UPDATE leads SET favorited_at = '2020-01-01' WHERE id = ?", (a,))
    rows, _ = db.query_leads(conn, {"favorite": True}, sort="favorited_at", direction="desc")
    assert names(rows) == ["beta Cafe", "Alpha Diner"]
    off = db.set_favorite(conn, a, False)
    assert off["favorite"] is False and off["favorited_at"] is None
    assert db.stats(conn)["favorites"] == 1


def test_opted_out_favorites_not_counted(conn, seeded):
    a = lead_id(conn, "Alpha Diner")
    db.set_favorite(conn, a, True)
    db.update_lead(conn, a, status="opted_out")
    assert db.stats(conn)["favorites"] == 0
    assert db.query_leads(conn, {"favorite": True})[1] == 0


def test_notes_crud_and_cache(conn, seeded):
    a = lead_id(conn, "Alpha Diner")
    assert db.add_note(conn, 9999, "x") is None
    for bad in ("", "   \n", None):
        with pytest.raises(ValueError):
            db.add_note(conn, a, bad)
    with pytest.raises(ValueError):
        db.add_note(conn, a, "x" * (db.MAX_NOTE_CHARS + 1))
    big = db.add_note(conn, a, "x" * db.MAX_NOTE_CHARS)
    conn.execute("UPDATE lead_notes SET created_at = '2019-01-01T00:00:00+00:00' WHERE id = ?",
                 (big["id"],))
    n1 = db.add_note(conn, a, "  first <b>call</b>  ")
    assert n1["body"] == "first <b>call</b>"
    conn.execute("UPDATE lead_notes SET created_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
                 (n1["id"],))
    n2 = db.add_note(conn, a, "second")
    assert [n["body"] for n in db.list_notes(conn, a)][:2] == ["second", "first <b>call</b>"]
    lead = db.get_lead(conn, a)
    assert lead["notes"] == "second" and lead["note_count"] == 3
    assert lead["last_note_at"] == n2["created_at"]

    edited = db.update_note(conn, n2["id"], "second, edited")
    assert edited["body"] == "second, edited"
    assert db.get_lead(conn, a)["notes"] == "second, edited"
    with pytest.raises(ValueError):
        db.update_note(conn, n2["id"], " ")
    assert db.update_note(conn, 9999, "x") is None

    gone = db.delete_note(conn, n2["id"])
    assert gone["deleted_at"]
    assert n2["id"] not in [n["id"] for n in db.list_notes(conn, a)]
    assert db.update_note(conn, n2["id"], "zombie") is None
    assert db.get_lead(conn, a)["notes"] != "second, edited"
    assert db.delete_note(conn, n2["id"])["deleted_at"] == gone["deleted_at"]  # idempotent
    back = db.restore_note(conn, n2["id"])
    assert back["deleted_at"] is None and back["body"] == "second, edited"
    assert db.get_lead(conn, a)["notes"] == "second, edited"
    assert db.delete_note(conn, 9999) is None and db.restore_note(conn, 9999) is None

    for n in db.list_notes(conn, a):
        db.delete_note(conn, n["id"])
    lead = db.get_lead(conn, a)
    assert not lead["notes"] and lead["note_count"] == 0 and lead["last_note_at"] is None


def test_query_leads_note_summary_sort_and_search(conn, seeded):
    a, b = lead_id(conn, "Alpha Diner"), lead_id(conn, "beta Cafe")
    old = db.add_note(conn, a, "ask for Marge")
    db.add_note(conn, a, "newest thing")
    db.add_note(conn, b, "other")
    conn.execute("UPDATE lead_notes SET created_at = '2020-01-01T00:00:00+00:00' WHERE id = ?",
                 (old["id"],))
    conn.execute("UPDATE lead_notes SET created_at = '2021-01-01T00:00:00+00:00' WHERE body = 'other'")
    rows = {r["name"]: r for r in db.query_leads(conn, {})[0]}
    assert rows["Alpha Diner"]["note_count"] == 2 and rows["Gamma Pipes"]["note_count"] == 0
    assert rows["Gamma Pipes"]["last_note_at"] is None
    got, _ = db.query_leads(conn, {}, sort="last_note", direction="desc")
    assert names(got)[:2] == ["Alpha Diner", "beta Cafe"]       # no-note leads last
    got, _ = db.query_leads(conn, {}, sort="last_note", direction="asc")
    assert names(got)[2:] == ["Gamma Pipes", "Delta 100% Burgers_"] or \
        set(names(got)[2:]) == {"Gamma Pipes", "Delta 100% Burgers_"}
    # search reaches older notes too, not only the newest one
    assert names(db.query_leads(conn, {"q": "Marge"})[0]) == ["Alpha Diner"]
    db.delete_note(conn, old["id"])
    assert db.query_leads(conn, {"q": "Marge"})[1] == 0


def test_all_matching_leads_carries_dated_log(conn, seeded):
    a = lead_id(conn, "Alpha Diner")
    n1, n2 = db.add_note(conn, a, "one"), db.add_note(conn, a, "two")
    conn.execute("UPDATE lead_notes SET created_at = '2020-05-06T10:00:00+00:00' WHERE id = ?",
                 (n1["id"],))
    conn.execute("UPDATE lead_notes SET created_at = '2021-07-08T10:00:00+00:00' WHERE id = ?",
                 (n2["id"],))
    row = [r for r in db.all_matching_leads(conn, {}) if r["id"] == a][0]
    assert row["notes_log"] == "2020-05-06 one\n2021-07-08 two"


def test_refresh_keeps_star_and_notes(conn):
    db.upsert_lead(conn, {"place_id": "p1", "name": "A", "phone": "312-555-0100"})
    lid = lead_id(conn, "A")
    db.set_favorite(conn, lid, True)
    db.add_note(conn, lid, "keep me")
    before = db.get_lead(conn, lid)
    assert db.upsert_lead(conn, {"place_id": "p1", "name": "A2", "phone": "312-555-0100"}) == "updated"
    assert db.upsert_lead(conn, {"place_id": "other", "name": "A3",
                                 "phone": "312-555-0100"}) == "duplicate"
    after = db.get_lead(conn, lid)
    assert after["favorite"] is True and after["favorited_at"] == before["favorited_at"]
    assert after["notes"] == "keep me" and after["note_count"] == 1


OLD_SCHEMA = """
    CREATE TABLE leads (id INTEGER PRIMARY KEY AUTOINCREMENT, place_id TEXT UNIQUE,
        name TEXT NOT NULL, phone TEXT, address TEXT, category TEXT, rating REAL,
        review_count INTEGER, website TEXT, status TEXT NOT NULL DEFAULT 'new',
        status_reason TEXT, maps_url TEXT, niche TEXT, source_query TEXT, notes TEXT,
        fetched_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    INSERT INTO leads (place_id, name, notes, created_at, updated_at)
        VALUES ('p1','HasNote','called Mon','t','2024-03-04T05:06:07+00:00');
    INSERT INTO leads (place_id, name, notes, created_at, updated_at)
        VALUES ('p2','Blank','   ','t','t');
    INSERT INTO leads (place_id, name, created_at, updated_at) VALUES ('p3','NoNote','t','t');
"""


def test_old_notes_text_migrates_once(tmp_path):
    c = db.connect(tmp_path / "old.db")
    c.executescript(OLD_SCHEMA)
    c.commit()
    db.init_db(c)
    db.init_db(c)  # idempotent: no duplicate notes
    pid = lambda n: c.execute("SELECT id FROM leads WHERE name=?", (n,)).fetchone()["id"]
    notes = db.list_notes(c, pid("HasNote"))
    assert len(notes) == 1 and notes[0]["body"] == "called Mon"
    assert notes[0]["created_at"] == "2024-03-04T05:06:07+00:00"
    assert db.list_notes(c, pid("Blank")) == [] and db.list_notes(c, pid("NoNote")) == []
    cols = {r["name"] for r in c.execute("PRAGMA table_info(leads)")}
    assert {"favorite", "favorited_at"} <= cols
    assert db.get_lead(c, pid("HasNote"))["favorite"] is False
    # a migrated note the user then deletes does not come back on the next start
    db.delete_note(c, notes[0]["id"])
    db.init_db(c)
    assert db.list_notes(c, pid("HasNote")) == []
    assert c.execute("SELECT COUNT(*) FROM lead_notes").fetchone()[0] == 1
