"""Luftbild-Kacheln fuer die Planer-Karte ueber den eigenen Server (seit 0.52.1).

Nur offene amtliche Orthofotos (seit 0.89.2). Esri World Imagery ist raus: die Bedingungen erlauben weder das
Weiterreichen noch das systematische Auswerten der Kacheln. Ohne amtliche Quelle (z. B. Deutschland) gibt es kein Luftbild.
Der Browser fragt erst quelle() – und laedt dann nur von dieser einen Quelle, damit die Nennung immer stimmt.
Nur gueltige Kacheln (z 0..19, x/y im Raster), feste Quellen, kleiner Speicher im RAM, Bremse je Login.
"""
import io
import logging
import math
import threading
import time

import httpx

log = logging.getLogger("luftbild")

# Nationale Orthofotos: offen, ohne Konto, 10–30 cm. Auch die Laengen-Messung (Rig) nutzt diese Liste.
SOURCES = [
    {"id": "ign", "name": "IGN BD ORTHO (Licence Ouverte 2.0)", "box": (41.3, 51.2, -5.3, 9.7), "z": 19,
     "url": "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=ORTHOIMAGERY.ORTHOPHOTOS"
            "&STYLE=normal&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&FORMAT=image/jpeg"},
    {"id": "pnoa", "name": "PNOA © IGN España (CC BY 4.0)", "box": (35.9, 43.9, -9.5, 4.4), "z": 20,
     "url": "https://www.ign.es/wmts/pnoa-ma?request=GetTile&service=WMTS&version=1.0.0&layer=OI.OrthoimageCoverage"
            "&style=default&tilematrixset=GoogleMapsCompatible&tilematrix={z}&tilerow={y}&tilecol={x}&format=image/jpeg"},
    {"id": "pdok", "name": "Luchtfoto PDOK / Beeldmateriaal.nl (CC BY 4.0)", "box": (50.7, 53.6, 3.3, 7.3), "z": 20,
     "url": "https://service.pdok.nl/hwh/luchtfotorgb/wmts/v1_0/Actueel_orthoHR/EPSG:3857/{z}/{x}/{y}.jpeg"},
    {"id": "swisstopo", "name": "SWISSIMAGE © swisstopo", "box": (45.8, 47.9, 5.9, 10.5), "z": 20,
     "url": "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg"},
    {"id": "basemap", "name": "basemap.at Orthofoto (CC BY 4.0)", "box": (46.3, 49.1, 9.5, 17.2), "z": 19,
     "url": "https://mapsneu.wien.gv.at/basemap/bmaporthofoto30cm/normal/google3857/{z}/{y}/{x}.jpeg"},
]
_BY_ID = {s["id"]: s for s in SOURCES}
UA = {"User-Agent": "RigAnalyzer/1 (Planer-Karte; +https://riganalyzer.petrick.top)"}
MAX_Z = 19
PROBE_Z = 16
KEEP = 400            # Kacheln im Speicher (je ~20-60 KB)
PER_MIN = 240         # je Login und Minute – die Mini-Karte braucht beim Zoomen ein paar Dutzend
_tiles = {}
_hits = {}
_lock = threading.Lock()


class TooMany(Exception):
    pass


def _check(src, z, x, y):
    if src not in _BY_ID or not (0 <= z <= MAX_Z and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise ValueError("Keine gültige Kachel.")


def _count(user):
    now = time.time()
    with _lock:
        lst = [t for t in _hits.get(user, []) if now - t < 60]
        if len(lst) >= PER_MIN:
            _hits[user] = lst
            raise TooMany()
        lst.append(now)
        _hits[user] = lst


def tile(src, z, x, y, user):
    """(Bytes, Content-Type) oder None, wenn die Quelle nichts Brauchbares liefert. ValueError bei ungueltiger Kachel."""
    _check(src, z, x, y)
    key = (src, z, x, y)
    with _lock:
        hit = _tiles.get(key)
    if hit:
        return hit
    _count(user or "-")
    try:
        r = httpx.get(_BY_ID[src]["url"].format(z=z, x=x, y=y), headers=UA, timeout=10, follow_redirects=False)
        r.raise_for_status()
    except httpx.HTTPError as e:
        log.info("Luftbild %s %s/%s/%s: %s", src, z, x, y, type(e).__name__)
        return None
    ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype not in ("image/jpeg", "image/png"):
        return None
    out = (r.content, ctype)
    with _lock:
        _tiles[key] = out
        while len(_tiles) > KEEP:
            _tiles.pop(next(iter(_tiles)))
    return out


def _leer(raw):
    """Einfarbige Kachel: ausserhalb der Abdeckung liefern manche Dienste Weiss oder Grau statt 404."""
    from PIL import Image
    try:
        with Image.open(io.BytesIO(raw)) as im:
            lo, hi = im.convert("L").getextrema()
    except OSError:
        return True
    return hi - lo < 12


def quelle(lat, lon, user):
    """Erste amtliche Quelle, die an dieser Stelle ein echtes Bild hat -> {"id", "name"}, sonst None."""
    if not (-85 <= lat <= 85 and -180 <= lon < 180):
        raise ValueError("Ungültige Lage.")
    n = 2 ** PROBE_Z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    for s in SOURCES:
        b = s["box"]
        if b[0] <= lat <= b[1] and b[2] <= lon <= b[3]:
            hit = tile(s["id"], PROBE_Z, x, y, user)
            if hit and not _leer(hit[0]):
                return {"id": s["id"], "name": s["name"]}
    return None
