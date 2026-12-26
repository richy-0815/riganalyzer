"""Oeffentliche Seiten des RigAnalyzers (hauptseite.py): Hauptseite, Themenseiten, robots/Sitemap.
Spec: docs/superpowers/specs/2026-12-25-hauptseite-design.md"""
import json
import os
import re
from pathlib import Path

import pytest

import auth
import hauptseite
import main
import touren

RIDE, RIG = "https://rideanalyzer.petrick.top", "https://riganalyzer.petrick.top"


@pytest.fixture
def client(data_dir):
    from fastapi.testclient import TestClient
    return lambda host: TestClient(main.app, base_url=host)


@pytest.fixture
def login_client(data_dir, monkeypatch, client):
    (data_dir / "users.json").write_text(json.dumps({"users": {"mia": {"hash": auth.hash_pw("geheim12345"), "apps": ["ride", "rig"]}}}))
    monkeypatch.setattr(auth, "USERS_FILE", str(data_dir / "users.json"))
    monkeypatch.setattr(auth, "KEY_FILE", str(data_dir / "session.key"))
    auth._users["mtime"] = None
    auth._fails.clear()

    def make(host):
        c = client(host)
        r = c.post("/login", data={"user": "mia", "password": "geheim12345"}, follow_redirects=False,
                   headers={"origin": host, "user-agent": "Mozilla/5.0"})
        assert r.status_code == 303
        return c
    return make


# ---- Geruest
def test_themenseite_oeffentlich_nur_rig(client):
    r = client(RIG).get("/passt-es-durch", follow_redirects=False)
    assert r.status_code == 200
    assert "<h1>Passt euer Wohnmobil überall durch?</h1>" in r.text
    assert 'href="/registrieren"' in r.text and 'href="/login"' in r.text
    assert '<link rel="canonical" href="https://riganalyzer.petrick.top/passt-es-durch">' in r.text
    assert "<script" not in r.text and "RideAnalyzer" not in r.text
    assert client(RIDE).get("/passt-es-durch", follow_redirects=False).status_code == 303   # wie jede unbekannte Seite


def test_css_ohne_anmeldung(client):
    assert client(RIG).get("/static-rig/hauptseite.css", follow_redirects=False).status_code == 200


@pytest.mark.parametrize("path", ["/konto", "/tech", "/releases", "/app", "/static-rig/rig.js"])
def test_rest_bleibt_geschuetzt(client, path):
    assert client(RIG).get(path, follow_redirects=False).status_code == 303


def test_api_bleibt_geschuetzt(client):
    assert client(RIG).get("/api/info").status_code == 401


# ---- Themenseiten
def test_alle_themenseiten(client):
    c, seen = client(RIG), set()
    assert tuple(hauptseite.pages()) == hauptseite.SLUGS and len(hauptseite.SLUGS) == 9
    for slug, p in hauptseite.pages().items():
        r = c.get(f"/{slug}", follow_redirects=False)
        assert r.status_code == 200 and r.text.count("<h1") == 1, slug
        assert "Was ihr wissen solltet" in r.text, slug          # Grenzen stehen immer da
        assert 20 <= len(p["titel"]) <= 65 and 70 <= len(p["beschreibung"]) <= 160, slug
        seen |= {p["titel"], p["beschreibung"]}
    assert len(seen) == 18                                       # alles eindeutig


def test_bilder(client):
    for slug, p in hauptseite.pages().items():
        if p["bild"]:
            assert p["bild_alt"], slug
            assert client(RIG).get(f"/static-rig/web/{p['bild']}", follow_redirects=False).status_code == 200, slug


def test_film_teilabruf_ohne_gzip(client):
    """Safari spielt Videos nur mit funktionierenden Teilabrufen ab."""
    r = client(RIG).get("/static-rig/web/film.mp4", headers={"range": "bytes=0-1", "accept-encoding": "identity;q=1, *;q=0"})
    assert r.status_code == 206 and len(r.content) == 2 and "content-encoding" not in r.headers


def test_texte_ohne_infrastruktur():
    for slug, p in hauptseite.pages().items():
        text = json.dumps(p, ensure_ascii=False)
        assert not re.search(r"\b(traefik|docker|localhost)\b|\.(top|local|lan)\b|\d+\.\d+\.\d+\.\d+", text, re.I), slug
        assert "RideAnalyzer" not in text and "Prototyp" not in text, slug


# ---- Hauptseite unter /
@pytest.mark.parametrize("url", ["/", "/?fbclid=abc", "/?utm_source=forum"])
def test_startseite_fuer_besucher(client, url):
    r = client(RIG).get(url, follow_redirects=False)
    assert r.status_code == 200 and "Zwei Zentimeter zu hoch." in r.text
    assert "no-cache" in r.headers["cache-control"]
    assert {"cookie", "authorization"} <= {x.strip().lower() for x in r.headers["vary"].split(",")}
    for slug in hauptseite.SLUGS:
        assert f'href="/{slug}"' in r.text, slug
    assert "<script" not in r.text and "RideAnalyzer" not in r.text and "{{" not in r.text


@pytest.mark.parametrize("url,nxt", [("/?tour=7", "/login?next=/%3Ftour%3D7"), ("/?demo=verdon", "/login?next=/%3Fdemo%3Dverdon"),
                                     ("/?katalog=schwarzwald", "/login?next=/%3Fkatalog%3Dschwarzwald")])
def test_app_links_gehen_zur_anmeldung(client, url, nxt):
    r = client(RIG).get(url, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == nxt


def test_angemeldet_kommt_die_app(login_client):
    r = login_client(RIG).get("/")
    assert "Zwei Zentimeter" not in r.text and "rig.js" in r.text
    assert "cookie" in r.headers["vary"].lower() and "accept-encoding" in r.headers["vary"].lower()


def test_ride_unveraendert(client):
    r = client(RIDE).get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_ohne_erweiterung_wie_bisher(client, monkeypatch):
    monkeypatch.setattr(main, "_landing", lambda request: None)
    assert client(RIG).get("/", follow_redirects=False).headers["location"] == "/login"


def test_groesse(client):
    c = client(RIG)
    page = c.get("/").text
    assets = set(re.findall(r'(?:src|poster)="(/static-rig/[^"?]+)', page)) - {"/static-rig/web/film.mp4"}
    assets |= {hauptseite.CSS, hauptseite.FONT}
    assert len(page.encode()) + sum(len(c.get(a).content) for a in assets) < 700_000
    assert 'preload="none"' in page


# ---- Funktionen und Haeufige Fragen
@pytest.mark.parametrize("path,canon", [("/features", "/features"), ("/features.html", "/features"), ("/faq", "/faq"), ("/faq.html", "/faq")])
def test_oeffentliche_listen(client, path, canon):
    r = client(RIG).get(path, follow_redirects=False)
    assert r.status_code == 200 and f'href="https://riganalyzer.petrick.top{canon}">' in r.text
    assert 'href="/logout"' not in r.text and "usermenu.js" not in r.text and "zurück zur Analyse" not in r.text
    assert client(RIDE).get(path, follow_redirects=False).status_code == 303


def test_funktionen_ohne_admin(client, login_client):
    assert "Admins verwalten die Zugänge" not in client(RIG).get("/features").text
    page = login_client(RIG).get("/features").text
    assert "Admins verwalten die Zugänge" in page and "usermenu.js" in page


def test_keine_toten_links(client):
    c = client(RIG)
    for page in ["/", "/features", "/faq", *(f"/{s}" for s in hauptseite.SLUGS)]:
        for href in set(re.findall(r'href="(/[^"#?]*)', c.get(page).text)):
            code = c.get(href, follow_redirects=False).status_code
            assert code == 200 or (page == "/faq" and code == 303), f"{page} -> {href}: {code}"


# ---- Google und Vorschau
def test_robots_und_sitemap(client):
    c = client(RIG)
    r = c.get("/robots.txt")
    assert r.headers["content-type"].startswith("text/plain")
    assert r.text == "User-agent: *\nDisallow: /api/\n\nSitemap: https://riganalyzer.petrick.top/sitemap.xml\n"
    x = c.get("/sitemap.xml")
    assert x.headers["content-type"].startswith("application/xml")
    locs = [u.removeprefix(hauptseite.BASE) for u in re.findall(r"<loc>([^<]+)</loc>", x.text)]
    assert locs == ["/", *(f"/{s}" for s in hauptseite.SLUGS), "/features", "/faq", "/info.html", "/touren", *(f"/touren/{t['slug']}" for t in touren.alle())]
    for u in locs:
        p = c.get(u, follow_redirects=False)
        assert p.status_code == 200 and "x-robots-tag" not in p.headers, u
        assert p.text.count('rel="canonical"') == 1 and p.text.count('name="description"') == 1, u
        assert c.head(u, follow_redirects=False).status_code == 200, u
    assert client(RIDE).get("/robots.txt", follow_redirects=False).status_code == 303


@pytest.mark.parametrize("path", ["/login", "/registrieren", "/passwort-vergessen"])
def test_noindex(client, path):
    assert client(RIG).get(path).headers["x-robots-tag"] == "noindex"
    assert "x-robots-tag" not in client(RIDE).get(path).headers


def test_qa_nie_im_index(client, monkeypatch):
    monkeypatch.setattr(main, "STAGE", "qa")
    assert client(RIG).get("/").headers["x-robots-tag"] == "noindex"


def test_vorschaubild(client):
    assert '<meta property="og:image" content="https://riganalyzer.petrick.top/static-rig/web/vorschau.jpg">' in client(RIG).get("/").text
    from PIL import Image
    with Image.open(os.path.join(hauptseite.BILDER, "vorschau.jpg")) as im:
        assert im.size == (1200, 630)


# ---------------------------------------------------------------- Befunde der Schlussprüfung
def _seite(slug):
    return (Path(hauptseite.__file__).parent / "seiten" / slug).read_text(encoding="utf-8")


def test_planungsgebiet_steht_vor_der_registrierung():
    """Wer Bretagne oder Kroatien plant, soll das vor der Registrierung erfahren, nicht danach."""
    for slug in ("start.html", "passt-es-durch.md"):
        text = _seite(slug)
        assert "Norditalien" in text and "Korridor" in text and "ganz Europa" in text, slug


def test_wetterseite_nennt_die_echten_boeen_schwellen():
    import weather
    assert weather.gust_level(60, False) is None and weather.gust_level(60, True) == "tight" and weather.gust_level(70, False)
    line = next(ln for ln in _seite("wetter.md").splitlines() if ln.startswith("- **Seitenwind"))
    assert "Mit Anhänger ab 50 km/h" in line and "ohne Anhänger ab 70 km/h" in line


def test_mehrere_erweiterungen_duerfen_oeffentliche_adressen_melden(client, monkeypatch):
    """Zwei Anmeldungen an app.public.rig (z. B. Hauptseite und Tourenkatalog) legen die App nicht lahm."""
    import hooks
    hooks.load()
    monkeypatch.setitem(hooks._hooks, "app.public.rig", [hauptseite.public_paths, lambda: {"/probe-oeffentlich"}])
    c = client(RIG)
    assert c.get("/login").status_code == 200
    assert c.get("/wetter").status_code == 200
    assert c.get("/probe-oeffentlich", follow_redirects=False).status_code == 404   # nicht zur Anmeldung umgeleitet


# ---------------------------------------------------------------- Einheitlicher Rahmen, Hell/Dunkel nach Gerät
@pytest.mark.parametrize("path,h1", [("/info.html", "Über das Projekt"), ("/impressum", "Impressum"), ("/datenschutz", "Datenschutz")])
def test_textseiten_im_oeffentlichen_rahmen(client, login_client, path, h1):
    """Ohne Anmeldung wie die Häufigen Fragen (hell/dunkel nach Gerät); Ride und Angemeldete behalten die Kartenseite."""
    t = client(RIG).get(path).text
    assert 'class="kopf"' in t and t.count("<h1") == 1 and f"<h1>{h1}</h1>" in t
    assert "data-theme" not in t and "<script" not in t and "lg-foot" not in t
    assert f'<link rel="canonical" href="{RIG}{path}">' in t
    assert f"<h2>{h1}</h2>" not in t   # Titel nicht doppelt
    for old in (client(RIDE), login_client(RIG)):
        s = old.get(path).text
        assert "lg-card" in s and 'class="kopf"' not in s


def test_formularseiten_folgen_dem_geraet_nur_rig(client):
    for path in ("/login", "/registrieren", "/passwort-vergessen"):
        assert "data-theme-auto" in client(RIG).get(path).text, path
        assert "data-theme-auto" not in client(RIDE).get(path).text, path


def test_google_nachweis_nur_auf_der_hauptseite(client):
    """Search Console (0.88.1) liest den Nachweis ohne Anmeldung auf „/“; verschwindet er, verliert richy den Zugriff."""
    tag = f'<meta name="google-site-verification" content="{hauptseite.GOOGLE}">'
    assert re.fullmatch(r"[\w-]{43}", hauptseite.GOOGLE)
    head = client(RIG).get("/").text.split("</head>")[0]
    assert head.count(tag) == 1
    assert "google-site-verification" not in client(RIG).get("/faq").text
    assert "google-site-verification" not in client(RIDE).get("/login").text


def _form(svg):
    """Nur die Zeichnung, ohne das umschliessende <svg …>."""
    return re.search(r"<svg[^>]*>(.*)</svg>", svg, re.S).group(1).strip()


def test_ein_symbol_ueberall_mit_anhaenger(client):
    app = Path(main.HERE)
    icon = (app / "static-rig" / "icon.svg").read_text(encoding="utf-8")
    assert icon.count("<circle") == 3                       # zwei Raeder Wohnmobil, eines Anhaenger
    index = (app / "static-rig" / "index.html").read_text(encoding="utf-8")
    assert _form(icon) in index
    c = client(RIG)
    for url in ("/", "/tankplan", "/login", "/faq"):
        assert _form(icon) in c.get(url).text, url


@pytest.mark.parametrize("path,typ,kopf", [("/favicon.ico", "image/x-icon", b"\0\0\1\0"), ("/apple-touch-icon.png", "image/png", b"\x89PNG")])
def test_favicon_je_app(client, path, typ, kopf):
    antworten = [client(host).get(path, follow_redirects=False) for host in (RIG, RIDE)]
    for r in antworten:
        assert r.status_code == 200 and r.headers["content-type"] == typ and r.content.startswith(kopf)
    assert antworten[0].content != antworten[1].content
    assert client(RIG).head(path, follow_redirects=False).status_code == 200
