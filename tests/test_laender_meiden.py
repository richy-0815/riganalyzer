"""Laender meiden (0.84.0, #95, nur Rig): avoid.countries -> kleine Sperrflaechen auf den Grenzuebergaengen."""
import json

import pytest

import grenzen
import planner
from test_planner_legs import Resp, _enc

EG = {"lat": 49.97, "lon": 8.66, "name": "Egelsbach"}
CO = {"lat": 45.81, "lon": 9.08, "name": "Como"}
BE = {"lat": 46.95, "lon": 7.44, "name": "Bern"}
CH = {"countries": ["CH"]}


@pytest.fixture
def valhalla(monkeypatch):
    """Ohne Sperrflaechen 600 km, mit 880 km; `sperre["zu"]` = mit Sperrflaechen keine Route."""
    calls, sperre = [], {"zu": False}

    def post(url, json=None, timeout=None):
        calls.append(json)
        ex = json.get("exclude_polygons")
        if ex and sperre["zu"]:
            return Resp({"error_code": 442, "error": "no path"}, 400)
        locs = json["locations"]
        summ = {"length": 880.0 if ex else 600.0, "time": 39000 if ex else 27000}
        return Resp({"trip": {"legs": [{"summary": summ, "shape": _enc([(p["lat"], p["lon"]) for p in locs])}], "summary": summ}})
    monkeypatch.setattr(planner.httpx, "post", post)
    return calls, sperre


def test_daten_decken_das_planungsgebiet_ab():
    import os
    import yaml
    with open(os.path.join(os.path.dirname(__file__), "..", "plan-regionen.yml"), encoding="utf-8") as f:
        want = {c.upper() for c in yaml.safe_load(f)["rideanalyzer_plan_countries"].split(",")}
    assert set(grenzen._data()) == want, "werkzeuge/grenzen-bauen.py neu laufen lassen"
    assert all(d["x"] and d["poly"] and d["name"] for d in grenzen._data().values())


def test_faehre_ins_land_gesperrt():
    # Puttgarden–Rødby hat auf See keinen Punkt nahe der Grenze und fehlte im ersten Bau: irgendwo auf der Linie liegt ein Kasten
    a, b = (54.504, 11.229), (54.654, 11.349)
    assert any(min(a[0], b[0]) < q[1] < max(a[0], b[0]) and min(a[1], b[1]) < q[0] < max(a[1], b[1]) for q in grenzen._data()["DK"]["x"])


def test_kaesten_passen_in_valhallas_grenze():
    ringe, left = grenzen.boxes(["DE"])
    assert not left and all(r[0] == r[-1] and len(r) == 5 for r in ringe)
    ringe, left = grenzen.boxes(list(grenzen._data()))   # alle auf einmal gehen nicht – gemeldet statt Fehler 167
    assert left and len(ringe) * 8 * grenzen.HALF * 111.2 <= grenzen.MAX_KM


def test_codes_bereinigt():
    assert grenzen.clean(["ch", "CH", "XX", 5, None]) == ["CH"] and grenzen.clean("CH") == []
    assert planner.avoid_flags({"countries": ["ch"]}) == {"toll": False, "ferry": False, "countries": ["CH"]}
    assert "countries" not in planner.avoid_flags({"countries": ["XX"]})


def test_punkt_im_land():
    assert grenzen.inside("CH", [(46.95, 7.44)]) and not grenzen.inside("CH", [(49.97, 8.66), (47.67, 9.17)])   # Konstanz ist DE


def test_land_meiden_mit_vergleich(valhalla):
    calls, _ = valhalla
    r = planner.plan([EG, CO], "rig", "fast", {}, avoid=CH, compare=True)
    assert len(calls[0]["exclude_polygons"]) > 500 and "exclude_polygons" not in calls[1]
    assert r["km"] == 880.0 and r["countries_avoided"] == ["CH"] and r["country_note"] is None
    assert r["country_base"] == {"km": 600.0, "minutes": 450}
    assert planner.plan([EG, CO], "rig", "fast", {}, avoid=CH)["country_base"] is None   # ohne compare keine zweite Planung


def test_ziel_im_land_bleibt_erlaubt(valhalla):
    calls, _ = valhalla
    for pts in ([EG, BE], [EG, BE, CO]):
        calls.clear()
        r = planner.plan(pts, "rig", "fast", {}, avoid=CH, compare=True)
        assert all("exclude_polygons" not in c for c in calls)
        assert r["country_note"] == "Schweiz nicht gemieden – dort liegt ein Punkt eurer Tour" and r["countries_avoided"] == []


def test_kein_weg_ohne_das_land(valhalla):
    calls, sperre = valhalla
    sperre["zu"] = True
    r = planner.plan([EG, CO], "rig", "fast", {}, avoid={"countries": ["CH", "AT"]}, compare=True)
    assert r["km"] == 600.0 and r["countries_avoided"] == [] and r["country_base"] is None
    assert r["country_note"] == "Ohne Schweiz und Österreich gibt es keinen Weg – geplant wie sonst"
    assert r["lez_note"] is None


def test_varianten_wie_die_ganze_tour(valhalla):
    calls, _ = valhalla
    planner.variants([EG, CO], {}, avoid=CH)
    assert calls and all(c.get("exclude_polygons") for c in calls)
    calls.clear()   # Bern liegt im zweiten Abschnitt – auch der erste darf dann durch die Schweiz
    planner.variants([EG, {**CO, "stop": True}, BE], {}, avoid=CH, section=0)
    assert calls and not any(c.get("exclude_polygons") for c in calls)


def test_ride_ignoriert_laender(valhalla):
    calls, _ = valhalla
    r = planner.plan([EG, CO], "ride", "fast", None, avoid=CH)
    assert "exclude_polygons" not in calls[0] and r["countries_avoided"] == []


def test_tour_und_teilen(data_dir):
    import shares
    import trips
    t = trips.save("olaf", {"name": "x", "vehicle": {}, "stops": [EG, CO], "avoid": CH})
    assert t["avoid"]["countries"] == ["CH"]
    p = shares._clean_plan({"v": 1, "pts": [], "countries": [{"cc": "CH", "name": "Schweiz", "x": 1}, {"cc": "<b>"}, "AT", {"cc": 4}]})
    assert p["countries"] == [{"cc": "CH", "name": "Schweiz"}]
    assert "countries" not in shares._clean_plan({"v": 1, "pts": [], "countries": "CH"}) and json.dumps(p)


def test_laenderliste_fuer_die_maske():
    """0.90.0: Auswahl vor dem Planen – jedes Land der Liste nimmt der Server auch an."""
    liste = grenzen.liste()
    assert {"cc": "CH", "name": "Schweiz"} in liste
    assert grenzen.clean([c["cc"] for c in liste]) == [c["cc"] for c in liste]
    n = [c["name"] for c in liste]
    assert n.index("Dänemark") < n.index("Deutschland") and n.index("Norwegen") < n.index("Österreich") < n.index("Schweden")
