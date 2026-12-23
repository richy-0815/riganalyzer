"""Nachtplatz-Vorschlaege (v0.21.0): Tagesgrenzen, Fahrzeug-Filter, OSM-Abfrage, Einbindung in den Planer."""
import json
import sqlite3

import pytest
import shapely
from shapely import wkb

import nights
import osmdb
import planner

VEH = {"height": 2.9, "width": 2.33, "length": 7.43, "weight": 3.5}


def straight(km_total, minutes, n=1001, lat0=48.0, lon0=8.0):
    """Gerade Strecke nach Norden, km_total lang, gleichmaessig schnell -> ein Leg."""
    deg = km_total / 111.0
    shape = [(lat0 + deg * i / (n - 1), lon0) for i in range(n)]
    return {"shape": shape, "km": km_total, "sec": minutes * 60}


def test_short_stage_needs_no_night():
    w, _ = nights.windows([straight(300, 200)], 300, 500)
    assert w == []


def test_one_night_at_time_limit():
    # 1000 km in 10 h, Limit 5 h / 600 km: Zeit greift zuerst -> Grenze bei 5 h = 500 km, Rest passt
    w, _ = nights.windows([straight(1000, 600)], 300, 600)
    assert len(w) == 1
    assert w[0]["at_min"] == pytest.approx(300, abs=2) and w[0]["at_km"] == pytest.approx(500, abs=2)


def test_km_limit_wins_on_fast_roads():
    # Autobahn: 1200 km in 10 h, Limit 6 h / 500 km -> km greift zuerst
    w, _ = nights.windows([straight(1200, 600)], 360, 500)
    assert w[0]["at_km"] == pytest.approx(500, abs=2)
    assert len(w) == 2   # 500 + 500 + 200


def test_split_modes_distribute_days():
    """Ticket #92 Etappen verteilen: 13 h Fahrt, Limit 5 h -> 3 Tage; am Limit 5/5/3, gleichmaessig ~4:20 je Tag,
    erster Tag laenger 5 h, danach je 4 h."""
    leg, lim = [straight(1000, 780)], (300, 1000)
    at = lambda split: [x["at_min"] for x in nights.windows(leg, *lim, split)[0]]   # noqa: E731
    assert at("limit") == [pytest.approx(300, abs=2), pytest.approx(600, abs=2)]
    assert at("even") == [pytest.approx(260, abs=2), pytest.approx(520, abs=2)]
    assert at("first_long") == [pytest.approx(300, abs=2), pytest.approx(540, abs=2)]
    assert at("quatsch") == at("limit")


def test_split_modes_keep_short_and_two_day_stages():
    assert nights.windows([straight(300, 200)], 300, 500, "even")[0] == []
    # 2 Tage: erster Tag laenger = am Limit schneiden; gleichmaessig = Haelfte
    leg = [straight(800, 480)]
    assert [x["at_min"] for x in nights.windows(leg, 300, 1000, "first_long")[0]] == [pytest.approx(300, abs=2)]
    assert [x["at_min"] for x in nights.windows(leg, 300, 1000, "even")[0]] == [pytest.approx(240, abs=2)]


def test_multi_leg_profile_is_continuous():
    a, b = straight(400, 240), straight(400, 240, lat0=48.0 + 400 / 111.0)
    lat, lon, km, mins = nights._profile([a, b])
    assert km[-1] == pytest.approx(800) and mins[-1] == pytest.approx(480)
    assert (abs(km[1:] - km[:-1]) < 5).all()   # kein Sprung am Leg-Grenzpunkt


class FakeDB:
    def __init__(self, els):
        self.els = els

    def covers(self, lat, lon):
        return True

    def camps_near(self, lat, lon, proj, radius):
        return self.els


def el(i, lat, tags, off=500):
    return ({"type": "node", "id": i, "lat": lat, "lon": 8.0, "tags": tags}, off)


def test_suggest_filters_vehicle_and_unsuitable_places():
    at = 48.0 + 500 / 111.0
    db = FakeDB([
        el(1, at, {"tourism": "caravan_site", "name": "Zu kurz", "maxlength": "6"}),
        el(2, at, {"tourism": "camp_site", "name": "Privat", "access": "private"}),
        el(3, at, {"tourism": "camp_site", "name": "Nur Zelte", "tents": "only"}),
        el(4, at, {"tourism": "caravan_site", "name": "Stellplatz Gut", "maxlength": "10", "maxweight": "7.5",
                   "sanitary_dump_station": "yes"}),
        el(5, at + 0.3, {"tourism": "camp_site", "name": "Camping Weiter"}, off=4000),
    ])
    items = nights.suggest([[straight(1000, 600)]], VEH, 300, 600, db)
    assert len(items) == 1
    names = [o["name"] for o in items[0]["options"]]
    assert names[0] == "Stellplatz Gut" and "Camping Weiter" in names
    assert not {"Zu kurz", "Privat", "Nur Zelte"} & set(names)
    assert items[0]["options"][0]["fits"] == "ok" and items[0]["options"][1]["fits"] == "unknown"


def test_suggest_without_db_reports_no_data():
    items = nights.suggest([[straight(1000, 600)]], VEH, 300, 600, None)
    assert items[0]["options"] == [] and items[0]["data"] is False


def _db(tmp_path, pois):
    path = str(tmp_path / "r.sqlite")
    con = sqlite3.connect(path)
    con.executescript("""
CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE coverage(region TEXT PRIMARY KEY, wkb BLOB);
CREATE TABLE poi(id INTEGER PRIMARY KEY, osm TEXT UNIQUE, lat REAL, lon REAL, tags TEXT);
CREATE VIRTUAL TABLE poi_ix USING rtree(id, minlon, maxlon, minlat, maxlat);
""")
    con.execute("INSERT INTO meta VALUES ('schema','4'), ('regions','[\"europe/test\"]')")
    con.execute("INSERT INTO coverage VALUES ('europe/test', ?)", (wkb.dumps(shapely.box(7, 47, 9, 54)),))
    for i, (osm, la, lo, tags) in enumerate(pois, 1):
        con.execute("INSERT INTO poi VALUES (?,?,?,?,?)", (i, osm, la, lo, json.dumps(tags)))
        con.execute("INSERT INTO poi_ix VALUES (?,?,?,?,?)", (i, lo, lo, la, la))
    con.commit()
    return osmdb.OsmDBSet([osmdb.OsmDB(path)])


def test_osmdb_camps_near(tmp_path):
    db = _db(tmp_path, [("n1", 50.0, 8.02, {"tourism": "caravan_site", "name": "Nah"}),
                        ("w2", 50.0, 8.2, {"tourism": "camp_site", "name": "Zu weit"}),
                        ("n3", 50.0, 8.01, {"amenity": "fuel", "name": "Tanke"})])
    lat = [49.9, 50.0, 50.1]
    lon = [8.0, 8.0, 8.0]
    found = db.camps_near(lat, lon, nights._Proj(50.0, 8.0), 5000)
    assert [e["tags"]["name"] for e, _ in found] == ["Nah"]
    assert found[0][1] == pytest.approx(1430, abs=30)


def test_plan_returns_night_hints(monkeypatch):
    shape = straight(1000, 600)["shape"]

    class R:
        status_code = 200
        headers = {"content-type": "application/json"}

        def json(self):
            from tests_helpers import enc
            return {"trip": {"legs": [{"summary": {"length": 1000.0, "time": 36000}, "shape": enc(shape)}],
                             "summary": {"length": 1000.0, "time": 36000}}}

    monkeypatch.setattr(planner.httpx, "post", lambda *a, **k: R())
    at = 48.0 + 500 / 111.0
    monkeypatch.setattr(osmdb, "get", lambda: FakeDB([el(1, at, {"tourism": "caravan_site", "name": "Aire"})]))
    pts = [{"lat": shape[0][0], "lon": 8.0}, {"lat": shape[-1][0], "lon": 8.0}]
    r = planner.plan(pts, "rig", "fast", VEH, nights={"hours": 5, "km": 600})
    h = r["night_hints"]
    assert h["hours"] == 5 and len(h["items"]) == 1 and h["items"][0]["options"][0]["name"] == "Aire"
    assert planner.plan(pts, "rig", "fast", VEH)["night_hints"] is None
    assert planner.plan(pts, "ride", "fast", None, nights={"hours": 5})["night_hints"] is None


def test_suggest_per_stage_limits():
    # zwei gleich lange Etappen; Etappe 1 mit eigenem Limit 2 h, Etappe 2 aus -> nur Etappe 1 bekommt Naechte
    st = [[straight(600, 360)], [straight(600, 360, lat0=50.0)]]
    out = nights.suggest(st, VEH, None, None, None, limits=[(120, 200), None])
    assert {it["stage"] for it in out} == {1}
    assert out[0]["at_min"] == pytest.approx(120, abs=3)


def _plan_two_stages(monkeypatch):
    """Zwei Etappen je 600 km / 6 h (Nacht-Punkt in der Mitte)."""
    shape = straight(600, 360)["shape"]

    class R:
        status_code = 200
        headers = {"content-type": "application/json"}

        def json(self):
            from tests_helpers import enc
            leg = {"summary": {"length": 600.0, "time": 21600}, "shape": enc(shape)}
            return {"trip": {"legs": [leg, leg], "summary": {"length": 1200.0, "time": 43200}}}

    monkeypatch.setattr(planner.httpx, "post", lambda *a, **k: R())
    monkeypatch.setattr(osmdb, "get", lambda: None)
    return [{"lat": 48.0, "lon": 8.0}, {"lat": 49.0, "lon": 8.0, "stop": True}, {"lat": 50.0, "lon": 8.0}]


def test_plan_night_limit_per_stage(monkeypatch):
    pts = _plan_two_stages(monkeypatch)
    # global 4 h, Etappe 1 eigene 2 h -> Etappe 1: Naechte nach ~2 h, Etappe 2: nach ~4 h
    h = planner.plan(pts, "rig", "fast", VEH, nights={"hours": 4, "km": 400, "per_stage": [2, None]})["night_hints"]
    first = [it for it in h["items"] if it["stage"] == 1]
    second = [it for it in h["items"] if it["stage"] == 2]
    assert first[0]["at_min"] == pytest.approx(120, abs=3) and len(first) == 2
    assert second[0]["at_min"] == pytest.approx(240, abs=3) and len(second) == 1
    assert h["stages"] == [{"hours": 2, "km": 200, "own": True}, {"hours": 4, "km": 400, "own": False}]


def test_plan_night_limit_per_stage_off_and_fallback(monkeypatch):
    pts = _plan_two_stages(monkeypatch)
    # Etappe 1 „aus“ (0), Etappe 2 Standard -> nur Etappe 2
    h = planner.plan(pts, "rig", "fast", VEH, nights={"hours": 4, "km": 400, "per_stage": [0]})["night_hints"]
    assert {it["stage"] for it in h["items"]} == {2}
    assert h["stages"][0] == {"hours": None, "km": None, "own": True}
    # global aus, nur Etappe 2 eigene 3 h -> trotzdem Vorschlaege, nur dort
    h = planner.plan(pts, "rig", "fast", VEH, nights={"per_stage": [None, 3]})["night_hints"]
    assert {it["stage"] for it in h["items"]} == {2} and h["hours"] is None
    # Unsinn wird ignoriert (Standard), Untergrenze 2 h
    h = planner.plan(pts, "rig", "fast", VEH, nights={"hours": 4, "km": 400, "per_stage": ["x", 1]})["night_hints"]
    assert h["stages"] == [{"hours": 4, "km": 400, "own": False}, {"hours": 2, "km": 200, "own": True}]
    # global aus und keine eigene Einstellung -> keine Vorschlaege
    assert planner.plan(pts, "rig", "fast", VEH, nights={"per_stage": [None, None]})["night_hints"] is None


def test_plan_night_limit_2_to_12_hours(monkeypatch):
    """Ticket #92: Tageslimit frei von 2 bis 12 h (Auswahl im Planer), Server begrenzt auf diesen Bereich."""
    pts = _plan_two_stages(monkeypatch)
    for want in (3, 9, 12):
        h = planner.plan(pts, "rig", "fast", VEH, nights={"hours": want, "km": want * 100, "per_stage": [None, want]})["night_hints"]
        assert h["hours"] == want and h["km"] == want * 100
        assert h["stages"][1] == {"hours": want, "km": want * 100, "own": True}
    h = planner.plan(pts, "rig", "fast", VEH, nights={"hours": 20, "km": 2000, "per_stage": [15, 1]})["night_hints"]
    assert h["hours"] == 12 and h["km"] == 1200
    assert h["stages"] == [{"hours": 12, "km": 1200, "own": True}, {"hours": 2, "km": 200, "own": True}]


def test_plan_night_split_mode(monkeypatch):
    pts = _plan_two_stages(monkeypatch)   # je Etappe 6 h
    h = planner.plan(pts, "rig", "fast", VEH, nights={"hours": 4, "km": 400, "split": "even"})["night_hints"]
    assert h["split"] == "even"
    assert [it["at_min"] for it in h["items"] if it["stage"] == 1] == [pytest.approx(180, abs=3)]
    h = planner.plan(pts, "rig", "fast", VEH, nights={"hours": 4, "km": 400, "split": "x"})["night_hints"]
    assert h["split"] == "limit" and [it["at_min"] for it in h["items"] if it["stage"] == 1] == [pytest.approx(240, abs=3)]


def test_shares_keep_night_hours():
    import shares
    out = shares._clean_plan({"pts": [{"lat": 48, "lon": 11, "night_hours": 2}, {"lat": 48.1, "lon": 11.1, "night_hours": 0},
                                      {"lat": 48.2, "lon": 11.2, "night_hours": "x"}, {"lat": 48.3, "lon": 11.3, "night_hours": 99}]})
    assert [p.get("night_hours") for p in out["pts"]] == [2, 0, None, None]


def test_shares_keep_split_mode():
    import shares
    assert shares._clean_plan({"pts": [], "split": "even"})["split"] == "even"
    assert "split" not in shares._clean_plan({"pts": [], "split": "<b>x</b>"})


def test_suggest_drops_places_you_cannot_leave():
    """Ticket #47: reach(origin, places) -> [bool|None]; False faellt weg (gezaehlt in dropped), None (unbekannt) bleibt."""
    at = 48.0 + 500 / 111.0
    db = FakeDB([el(1, at, {"tourism": "caravan_site", "name": "Falle"}), el(2, at + 0.01, {"tourism": "caravan_site", "name": "Gut"}),
                 el(3, at - 0.01, {"tourism": "caravan_site", "name": "Unbekannt"})])
    seen = []

    def reach(origin, places):
        seen.append(len(places))
        return [None if abs(la - (at - 0.01)) < 1e-6 else abs(la - at) > 1e-6 for la, _ in places]
    out = nights.suggest([[straight(1000, 600)]], VEH, 300, 600, db, reach=reach)
    names = [o["name"] for o in out[0]["options"]]
    assert "Falle" not in names and set(names) == {"Gut", "Unbekannt"} and out[0]["dropped"] == 1
    assert seen == [3]


def test_suggest_reach_failure_keeps_places():
    at = 48.0 + 500 / 111.0
    db = FakeDB([el(1, at, {"tourism": "caravan_site", "name": "Aire"})])

    def reach(origin, places):
        raise RuntimeError("Valhalla weg")
    out = nights.suggest([[straight(1000, 600)]], VEH, 300, 600, db, reach=reach)
    assert [o["name"] for o in out[0]["options"]] == ["Aire"] and out[0].get("dropped", 0) == 0


def test_planner_reach_matrix_then_route_confirms(monkeypatch):
    """Matrix sortiert vor, eine echte Route bestaetigt: nur wer auch per Route nicht hin ODER zurueck kommt, faellt weg."""
    calls = []

    class R:
        def __init__(self, code, data):
            self.status_code, self._d = code, data

        def json(self):
            return self._d

    def post(url, json=None, timeout=None):
        calls.append(url.rsplit("/", 1)[-1])
        if url.endswith("sources_to_targets"):
            # Platz 1: Matrix sagt nein, Route sagt ja (Matrix zu streng); Platz 2: rein ja, raus nein
            row = lambda a, b, c: [{"distance": a}, {"distance": b}, {"distance": c}]   # noqa: E731
            return R(200, {"sources_to_targets": [row(0, None, 5), row(None, 0, 1), row(None, 1, 0)]})
        locs = json["locations"]
        leaving_2 = abs(locs[0]["lat"] - 2.0) < 1e-9
        return R(400, {"error_code": 442}) if leaving_2 else R(200, {"trip": {}})
    monkeypatch.setattr(planner.httpx, "post", post)
    fn = planner._reach(VEH)
    assert fn((0.0, 0.0), [(1.0, 1.0), (2.0, 2.0)]) == [True, False]
    assert calls[0] == "sources_to_targets" and calls.count("route") >= 2


def test_merge_same_joins_area_and_node_with_same_name():
    # #103: „Camping Moser“ als Knoten und als Flaeche, 60 m auseinander -> ein Platz, die Flaeche gewinnt, Tags vereint
    at = 48.0 + 500 / 111.0
    area = {"type": "way", "id": 7, "center": {"lat": at + 0.0005, "lon": 8.0},
            "tags": {"tourism": "camp_site", "name": "Camping Moser", "maxlength": "12"}}
    found = [el(6, at, {"tourism": "camp_site", "name": "camping  moser", "power_supply": "yes"}, off=100), (area, 160)]
    out = nights.merge_same(found)
    assert len(out) == 1
    e, dist = out[0]
    assert e["type"] == "way" and dist == 100
    assert e["tags"]["name"] == "Camping Moser" and e["tags"]["power_supply"] == "yes" and e["tags"]["maxlength"] == "12"


def test_merge_same_keeps_different_or_distant_places():
    at = 48.0 + 500 / 111.0
    found = [el(1, at, {"tourism": "camp_site", "name": "Camping Moser"}),
             el(2, at + 0.0004, {"tourism": "camp_site", "name": "Camping Seeblick"}),   # anderer Name, 45 m
             el(3, at + 0.01, {"tourism": "camp_site", "name": "Camping Moser"}),        # gleicher Name, 1,1 km
             el(4, at, {"tourism": "caravan_site"}), el(5, at, {"tourism": "caravan_site"})]   # ohne Namen
    assert [e["id"] for e, _ in nights.merge_same(found)] == [1, 2, 3, 4, 5]


def test_suggest_shows_double_mapped_place_once():
    at = 48.0 + 500 / 111.0
    db = FakeDB([el(1, at, {"tourism": "camp_site", "name": "Camping Moser"}),
                 ({"type": "way", "id": 2, "center": {"lat": at + 0.0003, "lon": 8.0},
                   "tags": {"tourism": "camp_site", "name": "Camping Moser"}}, 520),
                 el(3, at + 0.002, {"tourism": "camp_site", "name": "Camping Seeblick"})])
    items = nights.suggest([[straight(1000, 600)]], VEH, 300, 600, db)
    names = [o["name"] for o in items[0]["options"]]
    assert sorted(names) == ["Camping Moser", "Camping Seeblick"]
    assert next(o for o in items[0]["options"] if o["name"] == "Camping Moser")["osm"] == "way/2"
