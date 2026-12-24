"""Rote Stelle umfahren (0.81.0): planner.detour plant den Abschnitt ohne die Stelle (Valhalla exclude_locations)
und baut den Umweg mit Zwischenpunkten nach, die ihn auch ohne Ausschluss halten.

Attrappe: Strecke = gerade Linie durch alle Punkte. Mit exclude_locations macht jedes Stueck, das an einer
gemiedenen Stelle vorbeifuehrt, einen Bogen (BOW Grad nach Norden) um sie herum."""
import math

import pytest

import planner
from test_planner_legs import Resp, _enc

S = {"lat": 48.0, "lon": 10.0, "name": "Start"}
Z = {"lat": 48.0, "lon": 11.0, "name": "Ziel"}
X = {"lat": 48.0, "lon": 10.5}            # rote Stelle mitten auf der Strecke


def _len(pts):
    return sum(planner._hav(a, b) for a, b in zip(pts, pts[1:]))


def _trip(pts, kmh=80):
    km = _len(pts)
    return {"legs": [{"summary": {"length": km, "time": km / kmh * 3600}, "shape": _enc(pts), "maneuvers": []}],
            "summary": {"length": km, "time": km / kmh * 3600}}


def _near(p, a, b, m=100):
    return planner._seg_dist_m(p, a, b) < m


def _min_dist_m(shape, p):
    return min(planner._seg_dist_m(p, a, b) for a, b in zip(shape, shape[1:]))


@pytest.fixture
def valhalla(monkeypatch):
    st = {"bow": 0.05, "calls": [], "fail_excl": False, "need_vias": 0}

    def post(url, json=None, timeout=None):
        st["calls"].append(json)
        locs = [(x["lat"], x["lon"]) for x in json["locations"]]
        excl = [(x["lat"], x["lon"]) for x in json.get("exclude_locations") or []]
        if excl and st["fail_excl"]:
            return Resp({"error": "no path"}, 400)
        vias = sum(1 for x in json["locations"] if x.get("type") == "through")
        pts = [locs[0]]
        for a, b in zip(locs, locs[1:]):
            for e in excl:
                if _near(e, a, b):
                    pts.append((e[0] + st["bow"], e[1]))
            if not excl and 0 < vias < st["need_vias"]:   # zu wenige Zwischenpunkte: die Bruecke lockt
                pts.append((X["lat"], X["lon"]))
            pts.append(b)
        return Resp({"trip": _trip(pts)})

    monkeypatch.setattr(planner.httpx, "post", post)
    return st


def test_detour_findet_umweg(valhalla):
    r = planner.detour([dict(S), dict(Z)], 1, dict(X), {"weight": 5.5, "trailer": True})
    assert r["ok"] is True
    assert r["section"] == [0, 1] and r["apply"]["section"] == [0, 1]
    new = [o for o in r["apply"]["order"] if "keep" not in o]
    assert len(new) >= 1 and all({"lat", "lon", "heading"} <= set(o) for o in new)
    assert r["dkm"] > 0 and r["dmin"] >= 0   # Minuten gerundet
    assert any(c.get("exclude_locations") == [{"lat": 48.0, "lon": 10.5}] for c in valhalla["calls"])
    assert len(r["coords"]) >= 2


def test_detour_kurzer_umweg_setzt_punkt(valhalla):
    valhalla["bow"] = 0.003                # ~330 m neben der Stelle – weniger als die 1 km der Varianten
    r = planner.detour([dict(S), dict(Z)], 1, dict(X))
    assert r["ok"] is True
    new = [o for o in r["apply"]["order"] if "keep" not in o]
    assert len(new) >= 1
    last = valhalla["calls"][-1]           # letzter Nachbau: ohne Ausschluss, mit den neuen Punkten
    assert not last.get("exclude_locations")
    line = [(x["lat"], x["lon"]) for x in last["locations"]]
    assert _min_dist_m(line, (X["lat"], X["lon"])) >= planner.DETOUR_TOUCH_M


def test_detour_stelle_am_ziel(valhalla):
    spot = {"lat": 48.0, "lon": 11.0 - 0.1 / 74.4}   # ~100 m vor dem Ziel
    r = planner.detour([dict(S), dict(Z)], 1, spot)
    assert r == {"ok": False, "reason": "Die Stelle liegt direkt am Start oder Ziel dieses Abschnitts."}
    assert not any(c.get("exclude_locations") for c in valhalla["calls"])


def test_detour_kein_umweg(valhalla):
    valhalla["fail_excl"] = True
    r = planner.detour([dict(S), dict(Z)], 1, dict(X))
    assert r == {"ok": False, "reason": "Kein Umweg gefunden."}


def test_detour_stelle_nicht_auf_strecke(valhalla):
    r = planner.detour([dict(S), dict(Z)], 1, {"lat": 48.2, "lon": 10.5})
    assert r == {"ok": False, "reason": "Die Stelle liegt nicht mehr auf der geplanten Strecke – erst neu planen."}


def test_detour_nachbau_beruehrt_stelle(valhalla, monkeypatch):
    # Umweg mit zwei Ausbuchtungen; mit nur einem Zwischenpunkt faehrt die Attrappe wieder ueber die Stelle
    valhalla["need_vias"] = 2
    real = planner._ask

    def ask(locs, costing, opts, excl, alternates=0, exclude_locations=None):
        if exclude_locations:
            pts = [(48.0, 10.0), (48.0, 10.2), (48.03, 10.25), (48.0, 10.3), (48.0, 10.45), (48.02, 10.5), (48.0, 10.55), (48.0, 11.0)]
            km = _len(pts)
            return [{"km": round(km, 1), "minutes": round(km / 80 * 60), "shape": pts, "refs": {}}]
        return real(locs, costing, opts, excl, alternates)
    monkeypatch.setattr(planner, "_ask", ask)
    r = planner.detour([dict(S), dict(Z)], 1, dict(X))
    assert r["ok"] is True
    assert len([o for o in r["apply"]["order"] if "keep" not in o]) == 2


def test_detour_nachbau_scheitert(valhalla):
    valhalla["need_vias"] = 99            # egal wie viele Punkte: immer ueber die Stelle
    r = planner.detour([dict(S), dict(Z)], 1, dict(X))
    assert r == {"ok": False, "reason": "Kein Umweg gefunden."}


def test_detour_mit_umweltzonen(valhalla, monkeypatch):
    poly = [[10.2, 47.9], [10.3, 47.9], [10.3, 47.95], [10.2, 47.9]]
    monkeypatch.setattr(planner, "_avoid", lambda zones, s, e: ([poly], None))
    r = planner.detour([dict(S), dict(Z)], 1, dict(X), avoid_zones=["de-x"])
    assert r["ok"] is True
    both = [c for c in valhalla["calls"] if c.get("exclude_locations")]
    assert both and all(c.get("exclude_polygons") == [poly] for c in both)


def test_detour_abschnitt_aus_leg(valhalla):
    M = {"lat": 48.0, "lon": 10.4, "name": "Nacht", "stop": True}
    r = planner.detour([dict(S), dict(M), dict(Z)], 2, dict(X))
    assert r["ok"] is True and r["section"] == [1, 2]
    assert r["apply"]["order"] and all("keep" not in o for o in r["apply"]["order"])


def test_detour_falsches_leg():
    with pytest.raises(planner.PlanError):
        planner.detour([dict(S), dict(Z)], 5, dict(X))


def test_seg_dist_m():
    a, b = (48.0, 10.0), (48.0, 10.01)
    assert planner._seg_dist_m((48.0, 10.005), a, b) < 1
    assert math.isclose(planner._seg_dist_m((48.001, 10.005), a, b), 111.2, rel_tol=0.01)
    assert math.isclose(planner._seg_dist_m((48.0, 10.02), a, b), planner._hav((48.0, 10.02), b) * 1000, rel_tol=0.01)


def _clients(monkeypatch):
    from fastapi.testclient import TestClient

    import main
    monkeypatch.setattr(main.auth, "basic_user", lambda hdr, app: "olaf")
    h = {"user-agent": "okhttp/5", "authorization": "Basic eDp5"}
    return (TestClient(main.app, base_url="https://rideanalyzer.petrick.top"),
            TestClient(main.app, base_url="https://riganalyzer.petrick.top"), h)


def test_api_detour_nur_rig(monkeypatch):
    got = {}

    def fake(points, leg_to, spot, vehicle=None, mode="fast", avoid_zones=None, avoid=None):
        got.update(points=points, leg_to=leg_to, spot=spot, vehicle=vehicle, mode=mode, avoid_zones=avoid_zones, avoid=avoid)
        return {"ok": False, "reason": "Kein Umweg gefunden."}
    monkeypatch.setattr(planner, "detour", fake)
    ride, rig, h = _clients(monkeypatch)
    body = {"points": [S, Z], "leg_to": 1, "spot": X, "vehicle": {"weight": 5.5}, "mode": "noway",
            "avoid_zones": ["de-x"], "avoid": {"toll": True}}
    assert ride.post("/api/plan/detour", json=body, headers=h).status_code == 404
    r = rig.post("/api/plan/detour", json=body, headers=h)
    assert r.status_code == 200 and r.json() == {"ok": False, "reason": "Kein Umweg gefunden."}
    assert got == {"points": [S, Z], "leg_to": 1, "spot": X, "vehicle": {"weight": 5.5}, "mode": "noway",
                   "avoid_zones": ["de-x"], "avoid": {"toll": True}}


def test_api_detour_planfehler_422(monkeypatch):
    def fake(*a, **k):
        raise planner.PlanError("Abschnitt nicht gefunden.")
    monkeypatch.setattr(planner, "detour", fake)
    _, rig, h = _clients(monkeypatch)
    r = rig.post("/api/plan/detour", json={"points": [S, Z], "leg_to": 9, "spot": X}, headers=h)
    assert r.status_code == 422 and r.json()["detail"] == "Abschnitt nicht gefunden."
