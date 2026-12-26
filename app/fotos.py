"""Fotos aus Wikimedia Commons fuer die Detail-Karten (seit 0.54.0, Ticket #31).

OSM-Orte verweisen mit `wikimedia_commons=File:…` auf ein freies Foto. Der Browser laedt es nicht selbst bei Wikimedia
(Datenschutz, wie Luftbild und Mapillary seit 0.52.1): unser Server holt eine Vorschau (480 px breit) ueber
Special:FilePath, nimmt nur Bilder von Wikimedia-Hosts (upload/thumb) und merkt sich die letzten im RAM. Bremse je Login.
Seit 0.89.2 nur noch mit Urheber und Lizenz (credit()): fehlt eins davon, gibt es das Foto nicht.
"""
import html
import logging
import re
import threading
import time
from urllib.parse import quote, urlsplit

import httpx

log = logging.getLogger("fotos")

UA = "RigAnalyzer/1 (Detail-Karten; +https://riganalyzer.petrick.top)"
URL = "https://commons.wikimedia.org/wiki/Special:FilePath/{}?width=480"
HOSTS = ("upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org")
NAME = re.compile(r"^[^/\\#?<>\[\]|{}\x00-\x1f]{1,200}\.(?:jpe?g|png|webp|gif|tiff?)$", re.I)
KEEP = 120                 # Vorschauen im Speicher (je ~30-80 KB)
MAX_BYTES = 3 * 1024 * 1024
PER_MIN = 60               # je Login und Minute
_cache = {}
_credits = {}               # Dateiname -> Nennung oder None (keine brauchbare Angabe)
API = "https://commons.wikimedia.org/w/api.php"
_hits = {}
_lock = threading.Lock()


class TooMany(Exception):
    pass


def valid(name):
    return bool(NAME.match(name or "")) and ".." not in name


def _count(user):
    now = time.time()
    with _lock:
        lst = [t for t in _hits.get(user, []) if now - t < 60]
        if len(lst) >= PER_MIN:
            _hits[user] = lst
            raise TooMany()
        lst.append(now)
        _hits[user] = lst


def _klartext(v):
    """HTML der Commons-Angaben -> einzeiliger Text."""
    v = re.sub(r"<(style|script)\b.*?</\1>", " ", str(v or ""), flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", v)).split())[:200]


def _nennung(meta):
    """extmetadata -> {"author", "license", "license_url"} oder None, wenn die Pflichtangaben fehlen."""
    def feld(k):
        return _klartext((meta.get(k) or {}).get("value"))
    lic, url = feld("LicenseShortName"), feld("LicenseUrl")
    author = feld("Attribution") or feld("Artist")
    if url.startswith("//"):
        url = "https:" + url
    url = re.sub(r"^http://", "https://", url)
    if not url.startswith("https://"):
        url = ""
    frei = bool(re.match(r"(cc0|public domain|pd\b)", lic, re.I))
    if not lic or (not frei and not (author and url)):
        return None
    return {"author": author, "license": lic, "license_url": url}


def _hole_nennung(name):
    with _lock:
        if name in _credits:
            return _credits[name]
    try:
        with httpx.Client(timeout=15, headers={"User-Agent": UA}, follow_redirects=False) as c:
            r = c.get(API, params={"action": "query", "format": "json", "formatversion": "2", "redirects": "1", "titles": f"File:{name}",
                                   "prop": "imageinfo", "iiprop": "extmetadata",
                                   "iiextmetadatafilter": "Artist|Attribution|LicenseShortName|LicenseUrl"})
        r.raise_for_status()
        pages = r.json()["query"]["pages"]
        meta = (pages[0].get("imageinfo") or [{}])[0].get("extmetadata") or {}
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
        log.info("Commons-Angaben %s: %s", name, type(e).__name__)
        return None   # nicht merken – naechstes Mal nochmal fragen
    out = _nennung(meta)
    with _lock:
        _credits[name] = out
        while len(_credits) > 2000:
            _credits.pop(next(iter(_credits)))
    return out


def credit(name, user):
    """Urheber und Lizenz eines Commons-Fotos oder None (dann wird es nicht gezeigt)."""
    name = (name or "").strip().replace(" ", "_")
    if not valid(name):
        raise ValueError("Ungültiger Dateiname.")
    with _lock:
        if name in _credits:
            return _credits[name]
    _count(user or "-")
    return _hole_nennung(name)


def commons(name, user):
    """(Bytes, Content-Type) der Vorschau oder None. ValueError bei ungueltigem Dateinamen, TooMany bei zu vielen Abrufen."""
    name = (name or "").strip().replace(" ", "_")
    if not valid(name):
        raise ValueError("Ungültiger Dateiname.")
    with _lock:
        hit = _cache.get(name)
    if hit:
        return hit
    _count(user or "-")
    if not _hole_nennung(name):
        return None
    url = URL.format(quote(name))
    try:
        with httpx.Client(timeout=15, headers={"User-Agent": UA}, follow_redirects=False) as c:
            for _ in range(4):
                r = c.get(url)
                if r.is_redirect:
                    url = str(r.next_request.url) if r.next_request else ""
                    if urlsplit(url).hostname not in HOSTS:
                        return None
                    continue
                break
            else:
                return None
    except httpx.HTTPError as e:
        log.info("Commons %s: %s", name, type(e).__name__)
        return None
    ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
    if r.status_code != 200 or not ctype.startswith("image/") or ctype == "image/svg+xml" or len(r.content) > MAX_BYTES:
        return None
    out = (r.content, ctype)
    with _lock:
        _cache[name] = out
        while len(_cache) > KEEP:
            _cache.pop(next(iter(_cache)))
    return out
