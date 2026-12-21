"""Pass-Wintersperren (seit 0.58.0, #53): Tabelle, Erkennung auf der Route, OSM-Zeitsperren."""
import json
import os
import re
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import passsperren
import rig

APP = os.path.join(os.path.dirname(__file__), "..", "app")
MMDD = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


def _rules():
    with open(os.path.join(APP, "passsperren.json"), encoding="utf-8") as f:
        return json.load(f)


def test_schema():
    r = _rules()
    assert r["version"] == 1 and r["stand"] and 0 < r["rand_tage"] <= 45
    ids = [p["id"] for p in r["paesse"]]
    assert len(ids) == len(set(ids))
    for p in r["paesse"]:
        assert p["cc"] in ("FR", "CH", "AT", "IT"), p["id"]
        assert p["cc"] in r["status"] or p.get("status"), p["id"]
        lat, lon = p["pt"]
        assert 43 < lat < 48 and 5 < lon < 15, p["id"]
        assert 1400 < p["ele"] < 2900, p["id"]
        a, b = p["offen"]
        assert MMDD.match(a) and MMDD.match(b) and a < b, p["id"]
        assert "osm" in p or p.get("r", 0) >= 600, p["id"]   # gerundete Punkte brauchen mehr Spielraum
    for url in [*r["status"].values(), *(p["status"] for p in r["paesse"] if p.get("status"))]:
        assert url.startswith("https://"), url
    assert {"bonette", "cayolle", "allos", "stelvio", "grossglockner", "gotthard"} <= set(ids)


def _line(lat0, lon0, lat1, lon1, n=600):
    """Gerade Route mit n Punkten, S in m (echter Abstand, grob)."""
    plat, plon = np.linspace(lat0, lat1, n), np.linspace(lon0, lon1, n)
    dy = (lat1 - lat0) * 111320.0
    dx = (lon1 - lon0) * 111320.0 * np.cos(np.radians(lat0))
    return plat, plon, np.linspace(0, float(np.hypot(dx, dy)), n)


def _bonette_line():
    # Nord-Sued ueber den Col de la Bonette (44.32665, 6.80745)
    return _line(44.345, 6.80745, 44.305, 6.80745)


def test_detect_over_pass():
    plat, plon, S = _bonette_line()
    hits = passsperren.detect(plat, plon, S, lambda i: 2700.0, lambda i: {"highway": "secondary"})
    assert [h["id"] for h in hits] == ["bonette"]
    h = hits[0]
    assert h["open"] == ["05-20", "10-31"] and h["ele"] == 2715 and h["cc"] == "FR"
    assert h["status"].startswith("https://") and h["margin"] == 21
    assert 1.5 < h["km"] < 2.5 and abs(h["lat"] - 44.32665) < 0.001


def test_detect_tunnel_below_is_ignored():
    # gleiche Linie, aber 600 m tiefer (Tunnel/Tal) -> kein Treffer
    plat, plon, S = _bonette_line()
    assert passsperren.detect(plat, plon, S, lambda i: 2100.0, lambda i: {"highway": "primary"}) == []


def test_detect_without_elevation_skips_tunnel():
    plat, plon, S = _bonette_line()
    assert passsperren.detect(plat, plon, S, lambda i: None, lambda i: {"tunnel": "yes"}) == []
    assert [h["id"] for h in passsperren.detect(plat, plon, S, lambda i: None, lambda i: None)] == ["bonette"]


def test_detect_far_away():
    plat, plon, S = _line(48.0, 11.0, 48.1, 11.1)   # Muenchen
    assert passsperren.detect(plat, plon, S, lambda i: 500.0, lambda i: None) == []


def test_detect_twice_hin_und_zurueck():
    # 5 km hin ueber den Pass, 5 km weiter, wieder zurueck: zwei Ueberfahrten (Abstand > 5 km Route)
    a = np.linspace(44.37, 44.28, 1200)
    plat = np.concatenate([a, a[::-1]])
    plon = np.full(len(plat), 6.80745)
    S = np.arange(len(plat)) * 8.3
    hits = passsperren.detect(plat, plon, S, lambda i: 2700.0, lambda i: None)
    assert [h["id"] for h in hits] == ["bonette", "bonette"]
    assert hits[1]["km"] - hits[0]["km"] > 5


def test_seasonal_ranges():
    f = passsperren.seasonal_ranges
    assert f("no @ (Nov 1-May 31)") == [("11-01", "05-31")]
    assert f("no @ (Nov-Apr)") == [("11-01", "04-30")]
    assert f("no @ (Nov 15-Jun 15); destination @ (Jul-Aug)") == [("11-15", "06-15")]
    assert f("private @ (Dec 1-Mar 31, Apr 1-Apr 15)") == [("12-01", "03-31"), ("04-01", "04-15")]
    assert f("no @ (snow)") == [] and f("no @ (Mo-Fr 07:00-19:00)") == []
    assert f("yes @ (Jun-Sep)") == [] and f("") == [] and f(None) == []


def test_way_items_meldet_zeitsperre():
    its = rig.way_items({"highway": "secondary", "motor_vehicle:conditional": "no @ (Nov 1-May 31)"})
    assert ("seasonal", "11-01..05-31", "motor_vehicle:conditional=no @ (Nov 1-May 31)", "Zeitweise gesperrt (laut Karte)") in its
    assert not [i for i in rig.way_items({"highway": "secondary"}) if i[0] == "seasonal"]
