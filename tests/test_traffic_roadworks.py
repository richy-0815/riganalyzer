"""Baustellen der Autobahn-API (#59): Breite, Fahrstreifen, Tempo, Zeitraum und Abgleich mit der Route – ohne Netz."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import traffic

# wie in der API (gekuerzt): A3 Passau -> Linz, Bruecke, 2 Streifen auf 6 m
LONG = {
    "title": "A3 | Rottal-Ost - Neuhaus am Inn", "subtitle": " Passau -> Linz", "future": False, "display_type": "ROADWORKS",
    "impact": {"symbols": ["SEPARATE", "ARROW_UP", "ARROW_UP"]},
    "description": ["Zeitraum dieser Bauphase:", "Beginn: 12.10.26 um 00:00 Uhr", "Ende: 19.12.26 um 00:00 Uhr",
                    "(Ende der Gesamtmaßnahme: 01.08.27)", "", "Länge: 2.61 km | Maximale Durchfahrtsbreite: 6 m", "", "A3 Brückenneubau"],
    "geometry": {"type": "LineString", "coordinates": [[13.40, 48.50], [13.42, 48.49], [13.44, 48.48]]},
    "coordinate": {"lat": "48.50", "long": "13.40"},
}
SHORT = {
    "title": "A3 | Hammerbach - Rottal-Ost", "subtitle": " Nürnberg -> Linz", "future": True, "display_type": "SHORT_TERM_ROADWORKS",
    "impact": {"symbols": ["SEPARATE", "ARROW_UP", "CLOSED"]},
    "description": ["Die Baustelle ist zu folgenden Zeiträumen gültig:", "25.11.26 von 07:30 bis 17:00 Uhr", "",
                    "Länge: 2.66 km | Max. 80 km/h | Maximale Durchfahrtsbreite: 3.75 m", "", "Grünpflege"],
    "geometry": {"type": "LineString", "coordinates": [[13.0, 48.6], [13.1, 48.6]]},
    "coordinate": {"lat": "48.6", "long": "13.0"},
}


def test_parse_long_roadwork():
    r = traffic._parse_roadwork(LONG)
    assert r["kind"] == "baustelle" and r["width"] == 6.0 and r["lanes"] == 2 and r["speed"] is None
    assert r["split"] is False
    assert r["from"] == "2026-10-12" and r["to"] == "2027-08-01"   # Ende der Gesamtmassnahme zaehlt mit
    assert r["future"] is False and r["short"] is False and r["length"] == "2.61 km"
    assert r["dir"] == "Passau -> Linz" and r["pts"][0] == (48.50, 13.40)


def test_parse_short_term_with_speed_and_one_lane():
    r = traffic._parse_roadwork(SHORT)
    assert r["width"] == 3.75 and r["lanes"] == 1 and r["speed"] == 80
    assert r["from"] == r["to"] == "2026-11-25" and r["future"] is True and r["short"] is True


def test_parse_ueberleitung_4_plus_0():
    # echtes Muster A7: zwei eigene Streifen auf der Gegenfahrbahn, zwei auf der eigenen (dazwischen gesperrt)
    sy = ["ARROW_DOWN", "ARROW_DOWN", "SEPARATE", "ARROW_UP", "ARROW_UP", "SEPARATE", "CLOSED", "CLOSED", "ARROW_UP", "BORDER_RIGHT", "ARROW_UP"]
    r = traffic._parse_roadwork({**LONG, "impact": {"symbols": sy}})
    assert r["lanes"] == 4 and r["split"] is True
    # Gegenfahrbahn nur im Querschnitt gezeigt, eigene Streifen zusammen: nicht geteilt
    r2 = traffic._parse_roadwork({**LONG, "impact": {"symbols": ["ARROW_DOWN", "ARROW_DOWN", "SEPARATE", "ARROW_UP", "ARROW_UP"]}})
    assert r2["split"] is False


def test_parse_without_width_or_position():
    assert traffic._parse_roadwork({**LONG, "description": ["Länge: 1 km"]}) is None
    assert traffic._parse_roadwork({**LONG, "geometry": {}, "coordinate": None}) is None
    assert traffic._parse_roadwork({**LONG, "description": ["Maximale Durchfahrtsbreite: 3,25 m"]})["width"] == 3.25


def test_dates_helper():
    assert traffic._dates(["kein Datum"]) == (None, None)
    assert traffic._dates(["31.02.26 kaputt", "01.03.2027"]) == ("2027-03-01", "2027-03-01")


def test_on_route_bringt_baustellen_in_eigenem_feld(monkeypatch):
    rw = traffic._parse_roadwork(LONG)
    monkeypatch.setattr(traffic, "items", lambda: ([{"kind": "stau", "title": "Stau", "dir": "", "delay": 5, "text": [],
                                                     "blocked": False, "pts": [(48.5, 13.4), (48.49, 13.42)]}], 1000.0))
    monkeypatch.setattr(traffic, "roadworks", lambda: ([rw], 2000.0))
    # Route in Fahrtrichtung der Baustelle (West -> Ost)
    route = [[48.505, 13.38], [48.50, 13.40], [48.49, 13.42], [48.48, 13.44], [48.47, 13.46]]
    res = traffic.on_route(route)
    assert [i["kind"] for i in res["items"]] == ["stau"]   # alte Liste unveraendert, ohne Baustellen
    assert len(res["roadworks"]) == 1 and res["roadworks_stand"] == 2000
    o = res["roadworks"][0]
    assert o["width"] == 6.0 and o["lanes"] == 2 and o["from"] == "2026-10-12" and 1.0 < o["km"] < 2.5
    # Gegenrichtung: keine Baustelle (die liegt auf der anderen Fahrbahn)
    assert traffic.on_route(route[::-1])["roadworks"] == []


def test_on_route_leer():
    assert traffic.on_route([[48.0, 11.0]]) == {"items": [], "stand": None, "roadworks": [], "roadworks_stand": None}
