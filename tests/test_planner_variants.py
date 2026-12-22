"""Alternativrouten (0.41.0, Ticket #21; je Abschnitt seit 0.67.0, Ticket #85).

Die Attrappe rechnet ehrlich: Strecke = Linie durch alle Punkte, km = Länge, Zeit aus Tempo. Valhalla-Alternativen
führen über einen Punkt im Norden („A 2“), die kürzeste Strecke (use_distance) geradeaus."""
import pytest

import planner
from test_planner_legs import Resp, _enc

S = {"lat": 48.0, "lon": 10.0, "name": "Start"}
Z = {"lat": 48.0, "lon": 11.0, "name": "Ziel"}
NORD = (48.25, 10.5)
WEIT = (48.6, 10.5)


def _len(pts):
    return sum(planner._hav(a, b) for a, b in zip(pts, pts[1:]))


def _trip(pts, kmh, ref):
    km = _len(pts)
    return {"legs": [{"summary": {"length": km, "time": km / kmh * 3600}, "shape": _enc(pts),
                      "maneuvers": [{"street_names": [ref], "length": km}]}],
            "summary": {"length": km, "time": km / kmh * 3600}}


@pytest.fixture(autouse=True)
def flach(monkeypatch):
    """Hoehenmodell nicht laden (das holt sonst Kacheln aus dem Netz): alles flach."""
    import sprit
    monkeypatch.setattr(sprit, "ascents", lambda shapes, step_km=0.25: [0.0] * len(shapes))


@pytest.fixture
def valhalla(monkeypatch):
    calls = []

    def post(url, json=None, timeout=None):
        calls.append(json)
        opts = json["costing_options"][json["costing"]]
        noway = opts["use_highways"] == 0.0
        locs = [(x["lat"], x["lon"]) for x in json["locations"]]
        # Hauptroute (Autobahn A 24, schnell): zwischen zwei Punkten ein Bogen nach Sueden (10 % der Strecke); mit
        # Zwischenpunkten folgt sie ihnen wie echte Strassen. Ohne Autobahn oder kuerzeste (use_distance): geradeaus.
        if opts.get("use_distance"):
            pts, kmh, ref = locs, 80, "B 1"
        elif noway:   # Landstrassen: kleiner Bogen nach Norden
            pts = [locs[0]]
            for a, b in zip(locs, locs[1:]):
                d = ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
                pts += [((a[0] + b[0]) / 2 + 0.05 * d, (a[1] + b[1]) / 2), b]
            kmh, ref = 60, "B 1"
        else:
            # zwischen zwei Halten (break) ein Bogen nach Sueden, durch Zwischenpunkte (through) geradeaus – wie Strassen
            types = [x.get("type", "break") for x in json["locations"]]
            pts = [locs[0]]
            for (a, b), ta, tb in zip(zip(locs, locs[1:]), types, types[1:]):
                d = ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
                if ta == tb == "break":
                    pts.append(((a[0] + b[0]) / 2 - 0.1 * d, (a[1] + b[1]) / 2))
                pts.append(b)
            kmh, ref = 110, "A 2" if any(la > 48.1 for la, _ in locs) else "A 24"
        if json.get("exclude_polygons") and not noway and not opts.get("use_distance"):   # Hinweg meiden: weit nach Norden
            pts, kmh, ref = [locs[0], WEIT, locs[-1]], 120, "A 7"
        res = {"trip": _trip(pts, kmh, ref)}
        if json.get("alternates"):
            res["alternates"] = [{"trip": _trip([locs[0], NORD, locs[-1]], 130, "A 2")},
                                 {"trip": _trip(pts, kmh, ref)}]                      # zweite = Hauptroute -> weg
        return Resp(res)
    monkeypatch.setattr(planner.httpx, "post", post)
    return calls


def _check_tags(vs):
    fast = [v for v in vs if "Schnellste" in v["tags"]]
    short = [v for v in vs if "Kürzeste" in v["tags"]]
    assert fast and short
    assert all(v["minutes"] >= fast[0]["minutes"] for v in vs) and all(v["km"] >= short[0]["km"] for v in vs)


def test_abschnitte_enden_an_nacht_und_aufenthalt():
    pts = [S, {"stop": False}, {"stop": True}, {"stay": 30}, {"stay": 0}, Z]
    assert planner.sections(pts) == [(0, 2), (2, 3), (3, 5)]
    assert planner.sections([S, Z]) == [(0, 1)]


def test_start_ziel_alternative_ueber_a2_kuerzeste_und_ohne_autobahn(valhalla):
    r = planner.variants([S, Z], {}, "fast")
    vs = {v["id"]: v for v in r["variants"]}
    assert r["section"] == 0 and len(r["sections"]) == 1
    assert list(vs)[0] == "aktuell" and vs["aktuell"]["apply"] is None
    alt = vs["alt1"]
    assert alt["label"] == "über A 2" and alt["apply"]["section"] == [0, 1]
    via = alt["apply"]["order"]
    assert len(via) == 1 and abs(via[0]["lat"] - NORD[0]) < 0.01 and 0 <= via[0]["heading"] < 360
    assert vs["kurz"]["km"] < vs["aktuell"]["km"] and "Kürzeste" in vs["kurz"]["tags"]
    assert 1 <= len(vs["kurz"]["apply"]["order"]) <= planner.VIA_MAX
    assert vs["noway"]["apply"] == {"section": [0, 1], "mode": "noway"}
    assert alt["km"] == pytest.approx(_len([(48.0, 10.0), NORD, (48.0, 11.0)]), abs=0.2)   # nachgebaut gemessen
    _check_tags(r["variants"])
    assert any(c.get("alternates") == 2 for c in valhalla)
    assert all(len(v["coords"]) >= 2 for v in r["variants"])


def test_mehrere_abschnitte_erst_ueberblick_dann_rueckweg(valhalla):
    mid = {"lat": 48.5, "lon": 10.5, "name": "Bremen, Weser", "stop": True}
    r = planner.variants([S, mid, Z], {}, "fast")
    assert r["section"] is None and [s["from"] + "→" + s["to"] for s in r["sections"]] == ["Start→Bremen", "Bremen→Ziel"]
    assert [v["id"] for v in r["variants"]] == ["aktuell", "noway"] and r["variants"][1]["apply"] == {"mode": "noway"}
    assert not any(c.get("alternates") for c in valhalla)   # Ueberblick: keine teuren Alternativen
    valhalla.clear()
    r = planner.variants([S, mid, Z], {}, "fast", section=1)
    alt = next(v for v in r["variants"] if v["id"] == "alt1")
    assert alt["apply"]["section"] == [1, 2]
    rueck = [c for c in valhalla if len(c["locations"]) == 2]
    hin = [c for c in valhalla if c["locations"][0]["lat"] == 48.0]   # einmal der Hinweg: „Anderer Rückweg“ braucht ihn
    assert all((c["locations"][0]["lat"], c["locations"][-1]["lat"]) == (48.5, 48.0) for c in rueck if c not in hin)
    assert len(hin) == 1 and not hin[0].get("alternates") and hin[0]["locations"][-1]["lat"] == 48.5
    _check_tags(r["variants"])


def test_durchfahrtspunkt_im_abschnitt_keine_alternativen(valhalla):
    durch = {"lat": 48.3, "lon": 10.5, "name": "Durch", "stop": False}
    r = planner.variants([S, durch, Z], {}, "fast")
    assert r["section"] == 0 and len(r["sections"]) == 1    # Durchfahrtspunkt teilt nicht
    assert not any(c.get("alternates") for c in valhalla)  # Valhalla kann das nur zwischen zwei Punkten
    assert [v["id"] for v in r["variants"]] == ["aktuell", "noway"]


def test_nachbau_behaelt_durchfahrtspunkte_in_fahrreihenfolge(valhalla):
    """Variante mit vorhandenem Durchfahrtspunkt: neue Punkte werden davor/dahinter einsortiert, der alte bleibt."""
    sub = [S, {"lat": 48.0, "lon": 10.8, "name": "Durch"}, Z]
    cand = {"km": 0, "minutes": 0, "refs": {}, "shape": [(48.0, 10.0), (48.2, 10.4), (48.0, 10.8), (48.0, 11.0)]}
    cand["km"] = round(_len(cand["shape"]), 1)
    costing, opts = planner._rig_costing({}, False)
    order, km, minutes, shape = planner._rebuild(cand, sub, costing, opts, [])
    assert order[-1] == {"keep": 1} and "lat" in order[0] and abs(order[0]["lat"] - 48.2) < 0.01
    assert km == pytest.approx(cand["km"], abs=0.5)


def test_variante_die_sich_nicht_nachbauen_laesst_faellt_weg(valhalla, monkeypatch):
    monkeypatch.setattr(planner, "_rebuild", lambda *a: None)
    r = planner.variants([S, Z], {}, "fast")
    assert [v["id"] for v in r["variants"]] == ["aktuell", "noway"]


def test_unsinniger_abschnitt_gibt_ueberblick(valhalla):
    mid = {"lat": 48.5, "lon": 10.5, "stop": True}
    for bad in (7, -1, "1", True):
        assert planner.variants([S, mid, Z], {}, "fast", section=bad)["section"] is None


def test_alles_ohne_autobahn_bietet_mit_autobahn(valhalla):
    v = planner.variants([S, {**Z, "mode": "noway"}], {}, "noway")["variants"]
    assert v[-1]["id"] == "fast" and v[-1]["label"] == "Mit Autobahn" and v[-1]["apply"]["mode"] == "fast"


def test_api_nur_rig_und_abschnitt(monkeypatch, valhalla):
    from fastapi.testclient import TestClient
    import main
    monkeypatch.setattr(main.auth, "basic_user", lambda hdr, app: "olaf")
    h = {"user-agent": "okhttp/5", "authorization": "Basic eDp5"}
    ride = TestClient(main.app, base_url="https://rideanalyzer.petrick.top")
    assert ride.post("/api/plan/variants", json={"points": [S, Z]}, headers=h).status_code == 404
    rig = TestClient(main.app, base_url="https://riganalyzer.petrick.top")
    mid = {"lat": 48.5, "lon": 10.5, "stop": True}
    r = rig.post("/api/plan/variants", json={"points": [S, mid, Z], "vehicle": {}, "section": 1}, headers=h)
    assert r.status_code == 200 and r.json()["section"] == 1 and r.json()["variants"][0]["id"] == "aktuell"


def test_gleiche_namen_werden_nummeriert(valhalla, monkeypatch):
    monkeypatch.setattr(planner, "_label", lambda c, base: "über A 2")
    r = planner.variants([S, Z], {}, "fast")
    labels = [v["label"] for v in r["variants"] if v["id"] not in ("aktuell", "noway")]
    assert labels == ["über A 2", "über A 2 (2)"]


def test_kuerzeste_gleich_ohne_autobahn_wird_nicht_nachgebaut(valhalla, monkeypatch):
    gebaut = []
    orig = planner._rebuild
    monkeypatch.setattr(planner, "_rebuild", lambda c, *a: gebaut.append(c["km"]) or orig(c, *a))
    r = planner.variants([S, Z], {}, "fast")
    ohne = next(v for v in r["variants"] if v["id"] == "noway")
    assert all(abs(km - ohne["km"]) > 0.5 for km in gebaut)


def test_jede_variante_hat_sprit_und_schilder_bleiben_ehrlich(valhalla):
    womo = {"height": 2.87, "width": 2.33, "weight": 3.5, "vmax": 110, "cons": 11.5, "price": 2.0}
    r = planner.variants([S, Z], womo, "fast")
    for v in r["variants"]:
        assert v["liters"] > 0 and v["eur"] == round(v["liters"] * 2.0) and v["up_m"] == 0
    spar = [v for v in r["variants"] if "Spritsparend" in v["tags"]]
    for s in spar:   # deutlich weniger als jede andere
        assert all(s["liters"] <= v["liters"] * 0.94 for v in r["variants"] if v is not s)
    assert sum("Ausgewogen" in v["tags"] for v in r["variants"]) >= 1


def test_anderer_rueckweg_auf_rundreise(valhalla):
    """Hin S -> Mitte, zurueck Mitte -> S: die Planung faehrt denselben Weg zurueck, die Alternative ueber Norden nicht."""
    mid = {"lat": 48.0, "lon": 11.0, "name": "Mitte", "stop": True}
    r = planner.variants([S, mid, {**S, "name": "Heim"}], {}, "fast", section=1)
    vs = {v["id"]: v for v in r["variants"]}
    assert vs["aktuell"]["overlap"] > 0.8
    assert vs["alt1"]["overlap"] < 0.5
    # das Schild nur einmal: fuer die schnellste, die den Hinweg weitgehend meidet (seit 0.69.0)
    tagged = [v for v in vs.values() if "Anderer Rückweg" in v["tags"]]
    low = [v for v in vs.values() if v["overlap"] < planner.OVERLAP_MIN]
    assert len(tagged) == 1 and tagged[0] in low and all(tagged[0]["minutes"] <= v["minutes"] for v in low)


def test_rueckweg_meidet_den_hinweg(valhalla):
    """Lüneburg-Fall (0.69.0): Valhallas Alternativen bleiben am Hinweg – gezielt um den gefahrenen Hinweg herum fragen.
    Die Huelle laesst Start und Ziel frei."""
    from shapely.geometry import Point, Polygon
    mid = {"lat": 48.0, "lon": 11.0, "name": "Mitte", "stop": True}
    r = planner.variants([S, mid, {**S, "name": "Heim"}], {}, "fast", section=1)
    vs = {v["id"]: v for v in r["variants"]}
    weg = vs["weg1"]
    assert weg["label"] == "über A 7" and weg["overlap"] < planner.OVERLAP_MIN
    assert weg["apply"]["section"] == [1, 2] and weg["apply"]["order"]
    hulls = [c["exclude_polygons"][-1] for c in valhalla if c.get("exclude_polygons")]
    assert len(hulls) == len(planner.AWAY_WIDTHS)
    for h in hulls:
        poly = Polygon(h)
        assert not poly.contains(Point(10.0, 48.0)) and not poly.contains(Point(11.0, 48.0))
        assert poly.contains(Point(10.5, 48.0 - 0.1 * 1.0 * 0.5))   # Mitte des Hinwegs (Bogen nach Sueden)
    assert "weg2" not in vs   # beide Breiten finden dieselbe Strecke -> nur einmal


def test_erster_abschnitt_ist_kein_rueckweg(valhalla):
    """Bis 0.68.1 zaehlte auch der Teil danach: dann hiess schon der Hinweg „Anderer Rückweg“."""
    mid = {"lat": 48.0, "lon": 11.0, "name": "Mitte", "stop": True}
    r = planner.variants([S, mid, {**S, "name": "Heim"}], {}, "fast", section=0)
    assert all("Anderer Rückweg" not in v["tags"] and "overlap" not in v for v in r["variants"])
    assert not any(c.get("exclude_polygons") for c in valhalla)
    assert not any(c["locations"][0]["lat"] == 48.0 and c["locations"][0]["lon"] == 11.0 for c in valhalla)


def test_kurzes_gemeinsames_stueck_wird_nicht_gemieden():
    hin = [(48.0, 10.0), (48.0, 10.05)]
    assert planner._corridor([(48.0, 10.0), (48.0, 11.0)], hin, 0.05) is None
    assert planner._corridor([(48.0, 10.0), (48.0, 11.0)], [], 0.05) is None


def test_ohne_hoehendaten_keine_schaetzung_aber_varianten(valhalla, monkeypatch):
    import sprit

    def kaputt(shapes, step_km=0.25):
        raise OSError("keine Kachel")
    monkeypatch.setattr(sprit, "ascents", kaputt)
    r = planner.variants([S, Z], {}, "fast")
    assert len(r["variants"]) >= 2 and all(v["liters"] is None for v in r["variants"])
    assert not any(t in v["tags"] for v in r["variants"] for t in ("Spritsparend", "Ausgewogen"))


def test_ueberblick_ohne_suche_keine_leeren_schilder(valhalla):
    """Nur Planung gegen „Ohne Autobahn“: „Kürzeste“ und „Ausgewogen“ sagten dort nichts (Meldung 22.12.2026)."""
    mid = {"lat": 48.5, "lon": 10.5, "name": "Mitte", "stop": True}
    r = planner.variants([S, mid, Z], {}, "fast")
    assert r["more"] is False
    assert not any(t in v["tags"] for v in r["variants"] for t in ("Kürzeste", "Ausgewogen"))


def test_mehr_strecken_fuer_die_ganze_reise(valhalla):
    """„Mehr Strecken suchen“ (0.69.0): je Abschnitt rechnen, daraus ganze Reisen – Teile von hinten nach vorn."""
    mid = {"lat": 48.0, "lon": 11.0, "name": "Mitte", "stop": True}
    r = planner.variants([S, mid, {**S, "name": "Heim"}], {}, "fast", more=True)
    assert r["more"] is True and r["section"] is None
    vs = {v["id"]: v for v in r["variants"]}
    assert list(vs)[:2] == ["aktuell", "noway"]
    kurz = vs["ganz-kurz"]
    assert kurz["label"] == "Kürzeste Strecke" and "Kürzeste" in kurz["tags"] and kurz["km"] < vs["aktuell"]["km"]
    assert [p["section"] for p in kurz["apply"]["parts"]] == [[1, 2], [0, 1]]   # von hinten nach vorn
    assert kurz["changes"] == ["Start → Mitte", "Mitte → Heim"]
    rueck = vs["ganz-rueck"]
    assert [p["section"] for p in rueck["apply"]["parts"]] == [[1, 2]] and rueck["changes"] == ["Mitte → Heim"]
    keys = [tuple(map(str, v["apply"]["parts"])) for v in r["variants"] if v["id"].startswith("ganz-")]
    assert len(keys) == len(set(keys))   # gleiche Zusammenstellung nur einmal
    assert all(len(v["coords"]) >= 2 for v in r["variants"])


def test_mehr_strecken_nur_bis_zur_grenze(valhalla, monkeypatch):
    monkeypatch.setattr(planner, "MORE_MAX_SECTIONS", 1)
    mid = {"lat": 48.5, "lon": 10.5, "name": "Mitte", "stop": True}
    with pytest.raises(planner.PlanError, match="Abschnitt"):
        planner.variants([S, mid, Z], {}, "fast", more=True)


def test_api_reicht_mehr_durch(monkeypatch, valhalla):
    from fastapi.testclient import TestClient
    import main
    monkeypatch.setattr(main.auth, "basic_user", lambda hdr, app: "olaf")
    h = {"user-agent": "okhttp/5", "authorization": "Basic eDp5"}
    rig = TestClient(main.app, base_url="https://riganalyzer.petrick.top")
    rund = [S, {"lat": 48.0, "lon": 11.0, "name": "Mitte", "stop": True}, {**S, "name": "Heim"}]
    r = rig.post("/api/plan/variants", json={"points": rund, "vehicle": {}, "more": True}, headers=h)
    assert r.status_code == 200 and r.json()["more"] is True
    assert any(v["id"].startswith("ganz-") for v in r.json()["variants"])
    r = rig.post("/api/plan/variants", json={"points": rund, "vehicle": {}, "more": "ja"}, headers=h)
    assert r.json()["more"] is False   # nur echtes true
