"""Länder meiden (0.84.0, #95, nur Rig): Grenzuebergaenge eines Landes als kleine Sperrflaechen fuer Valhalla.

Die ganze Landesflaeche auszuschliessen geht nicht: Valhalla laedt dafuer jede Kante entlang der Grenze (ueber 1 GB je
Anfrage, der Dienst stuerzt ab). Ein ~40-m-Kasten auf jedem Uebergang wirkt genauso und rechnet so schnell wie ohne.
Daten: geo/grenzen.json, gebaut mit werkzeuge/grenzen-bauen.py aus OpenStreetMap."""
import functools
import json
import math
import os

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "geo", "grenzen.json")
HALF = 0.00018           # halbe Kastenhoehe in Grad (~20 m)
UMLAUT = str.maketrans("ÄÖÜäöü", "AOUaou")   # Sortierung wie im Woerterbuch
MAX_KM = 900             # Valhalla: Umfang aller Ausschlussflaechen hoechstens 1000 km (Rest fuer Umweltzonen)


@functools.lru_cache(maxsize=1)
def _data():
    with open(FILE, encoding="utf-8") as f:
        return json.load(f)["countries"]


@functools.lru_cache(maxsize=None)
def _area(cc):
    import shapely
    from shapely.geometry import MultiPolygon, Polygon
    g = shapely.make_valid(MultiPolygon([Polygon(r) for r in _data()[cc]["poly"]]))
    shapely.prepare(g)
    return g


def clean(value):
    """Laendercodes aus Anfrage/Tour: bekannte, gross, ohne Doppelte."""
    if not isinstance(value, list):
        return []
    return [c for c in dict.fromkeys(v.upper() for v in value if isinstance(v, str)) if c in _data()]


def name(cc):
    return _data()[cc]["name"]


def liste():
    """Alle Laender, die sich meiden lassen: [{cc, name}] nach Namen sortiert."""
    return sorted(({"cc": cc, "name": v["name"]} for cc, v in _data().items()), key=lambda c: c["name"].translate(UMLAUT))


def inside(cc, points):
    """Liegt einer der Punkte [(lat, lon)] im Land?"""
    import shapely
    return any(shapely.contains_xy(_area(cc), lon, lat) for lat, lon in points)


def split(ccs, points):
    """-> (wirklich zu meidende Laender, Laender mit einem Punkt der Tour darin)"""
    kept = [c for c in ccs if inside(c, points)]
    return [c for c in ccs if c not in kept], kept


def boxes(ccs):
    """Laender -> (Ringe [[lon, lat], …] fuer exclude_polygons, Laender, die nicht mehr in Valhallas Grenze passen)"""
    seen, out, left, km = set(), [], [], 0.0
    for cc in ccs:
        new = [p for p in map(tuple, _data()[cc]["x"]) if p not in seen]
        need = len(new) * 8 * HALF * 111.2
        if km + need > MAX_KM:
            left.append(cc)
            continue
        km += need
        seen.update(new)
        for lon, lat in new:
            w = HALF / math.cos(math.radians(lat))
            a, b, c, d = round(lon - w, 6), round(lat - HALF, 6), round(lon + w, 6), round(lat + HALF, 6)
            out.append([[a, b], [c, b], [c, d], [a, d], [a, b]])
    return out, left


def names(ccs):
    n = [name(c) for c in ccs]
    return " und ".join([", ".join(n[:-1]), n[-1]] if len(n) > 1 else n)
