"""Oeffentliche Seiten des RigAnalyzers: Hauptseite, Themenseiten, robots.txt und Sitemap – ohne Anmeldung lesbar.

Texte: app/seiten/<slug>.md (Kopf + Markdown, gleiche Bereinigung wie die FAQ), die Hauptseite in seiten/start.html.
Bilder und Film: static-rig/web/. Kein JavaScript, nichts von fremden Adressen.
Angemeldet am Kern ueber hooks.py (rig_ext.py); Spec: docs/superpowers/specs/2026-12-25-hauptseite-design.md
"""
import functools
import hashlib
import os
from html import escape

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

import faq
import hooks
import web

HERE = os.path.dirname(os.path.abspath(__file__))
SEITEN = os.path.join(HERE, "seiten")
BILDER = os.path.join(HERE, "static-rig", "web")
BASE = os.environ.get("PUBLIC_RIG", "https://riganalyzer.petrick.top").rstrip("/")
NAME = "RigAnalyzer"
GOOGLE = "1WEpHZK8cRCL9isRMyJyJUlkWm2CydCKIZCXaoCFZCQ"   # Nachweis fuer die Google Search Console (oeffentlich, kein Geheimnis)
CSS = "/static-rig/hauptseite.css"
FONT = "/static/vendor/inter/inter-4.1-var-latin.woff2"
SLUGS = ("fahrzeug", "passt-es-durch", "tankplan", "maut-und-laenderregeln", "stellplaetze", "wetter", "steigungen",
         "umweltzonen", "rignavi")   # Reihenfolge in Menue und Sitemap
FELDER = ("titel", "kurz", "beschreibung", "frage", "antwort")
NO_CACHE = {"Cache-Control": "no-cache"}
LESEN = ["GET", "HEAD"]   # Suchmaschinen und Link-Pruefer fragen oft nur den Kopf ab

router = APIRouter(dependencies=[Depends(web.rig_host)])


# ---------------------------------------------------------------- Texte
@functools.lru_cache(maxsize=32)
def _load(slug, _mtime):
    with open(os.path.join(SEITEN, f"{slug}.md"), encoding="utf-8") as f:
        meta, body = faq.front_matter(f.read())
    missing = [k for k in FELDER if not (meta or {}).get(k)]
    if missing:
        raise ValueError(f"seiten/{slug}.md: im Kopf fehlt {', '.join(missing)}")
    html, _ = faq.render(body, slug, NAME)
    return {"slug": slug, "bild": "", "bild_alt": "", **meta, "html": html}


def pages():
    """Slug -> Themenseite, in der Reihenfolge von SLUGS."""
    return {s: _load(s, os.path.getmtime(os.path.join(SEITEN, f"{s}.md"))) for s in SLUGS}


def public_paths():
    """Alles, was dieses Modul ohne Anmeldung zeigt (Erweiterungspunkt app.public.rig)."""
    return _PATHS


LISTEN = ("/features", "/faq")   # Inhalt aus main.py, ohne Anmeldung im Rahmen dieser Seiten (wrap)
_PATHS = frozenset({CSS, FONT, "/robots.txt", "/sitemap.xml", *LISTEN, *(f"{p}.html" for p in LISTEN), *(f"/{s}" for s in SLUGS),
                    *(f"/static-rig/web/{f}" for f in os.listdir(BILDER))})


# ---------------------------------------------------------------- Geruest
@functools.lru_cache(maxsize=1)
def _token():
    with open(os.path.join(HERE, "static-rig", "hauptseite.css"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:10]


_LOGO = ('<svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7" fill="#17624f"/>'
         '<rect x="5" y="11" width="13" height="10" rx="2" fill="#fff"/><path d="M18 14h4l3 3v4h-7z" fill="#fff"/>'
         '<g fill="#17624f" stroke="#fff" stroke-width="1.4"><circle cx="9" cy="22.5" r="2.2"/><circle cx="21" cy="22.5" r="2.2"/></g></svg>')
_HEADER = f'''<header class="kopf"><div class="top w"><a class="logo" href="/">{_LOGO}{NAME}</a>
<nav aria-label="Hauptmenü"><a class="n" href="/touren">Touren</a><a class="n" href="/features">Funktionen</a><a class="n" href="/faq">Häufige Fragen</a>
<a href="/login">Anmelden</a><a class="btn s" href="/registrieren">Registrieren</a></nav></div></header>'''


def shell(request: Request, *, title, description, path, body, cls=""):
    """Ganzes HTML-Dokument mit Kopf und Fuss. body ist fertiges HTML aus diesem Modul bzw. aus seiten/."""
    e = escape
    st = request.app.state
    url = BASE + path
    return f'''<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<link rel="canonical" href="{e(url)}">{f"""
<meta name="google-site-verification" content="{GOOGLE}">""" if path == "/" else ""}
<meta property="og:type" content="website">
<meta property="og:site_name" content="{NAME}">
<meta property="og:locale" content="de_DE">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:url" content="{e(url)}">
<meta property="og:image" content="{e(BASE)}/static-rig/web/vorschau.jpg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/static-rig/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{CSS}?v={_token()}">
</head>
<body class="{e(cls)}">
<a class="skip" href="#inhalt">Zum Inhalt</a>
{_HEADER}
<main id="inhalt">
{body}
</main>
<footer class="foot"><div class="w"><p><a href="/touren">Touren</a> <a href="/features">Funktionen</a> <a href="/faq">Häufige Fragen</a>
<a href="/info.html">Über das Projekt</a> <a href="/impressum">Impressum</a> <a href="/datenschutz">Datenschutz</a>
<a href="https://github.com/richy-0815/riganalyzer" rel="noopener">Quellcode (AGPL)</a></p>
<p>{NAME} v{e(st.version)} · Stand {e(st.stamp)} · Kartendaten ©
<a href="https://www.openstreetmap.org/copyright" rel="noopener">OpenStreetMap-Mitwirkende</a> (ODbL)</p></div></footer>
</body>
</html>'''


def _themenseite(request, p):
    e = escape
    bild = (f'<img class="shot" src="/static-rig/web/{e(p["bild"])}" alt="{e(p["bild_alt"])}">' if p["bild"] else "")
    mehr = "".join(f'<li><a href="/{q["slug"]}">{e(q["kurz"])}</a></li>' for q in pages().values() if q["slug"] != p["slug"])
    return shell(request, title=p["titel"], description=p["beschreibung"], path=f'/{p["slug"]}', body=f'''<div class="w">
<nav class="crumb" aria-label="Pfad"><a href="/">Startseite</a> / {e(p["kurz"])}</nav>
<div class="t-grid"><article><h1>{e(p["frage"])}</h1><p class="lead">{e(p["antwort"])}</p>{bild}
{p["html"]}</article>
<aside><div class="box"><h2>Eure Tour prüfen</h2><p>Fahrzeug eintragen, Route planen oder hochladen.</p>
<a class="btn inv" href="/registrieren">Kostenlos registrieren</a><p class="hint">Jeder Zugang wird von Hand freigeschaltet.</p></div>
<nav class="mehr" aria-labelledby="mehr"><h2 id="mehr">Weitere Themen</h2><ul>{mehr}</ul></nav></aside></div></div>''')


def _route(slug):
    @router.api_route(f"/{slug}", methods=LESEN, name=f"seite-{slug}")
    def page(request: Request):
        return HTMLResponse(_themenseite(request, pages()[slug]), headers=NO_CACHE)


for _s in SLUGS:
    _route(_s)


# ---------------------------------------------------------------- Hauptseite und Listen (aufgerufen aus main.py)
@functools.lru_cache(maxsize=1)
def _start():
    with open(os.path.join(SEITEN, "start.html"), encoding="utf-8") as f, open(os.path.join(SEITEN, "tor.svg"), encoding="utf-8") as g:
        return f.read().replace("{{tor}}", g.read())


def landing(request: Request):
    """Hauptseite fuer Besucher ohne Anmeldung (Erweiterungspunkt app.landing.rig)."""
    return shell(request, title="RigAnalyzer – Wohnmobil-Route prüfen, bevor es eng wird", path="/", body=_start(), cls="start",
                 description="Passt euer Womo oder Gespann überall durch? RigAnalyzer prüft eure Tour vor der Fahrt: Durchfahrtshöhen, "
                             "Steigungen, Tankplan, Maut und Stellplätze.")


def wrap(request: Request, title, description, path, intro, body):
    """Funktionen, FAQ, Projekt, Impressum, Datenschutz im oeffentlichen Rahmen (app.public_page.rig); intro/body: fertiges HTML."""
    return shell(request, title=f"{title} – {NAME}", description=description, path=path,
                 body=f'<div class="w liste"><h1>{escape(title)}</h1>'
                      f'{f"""<p class="lead">{intro}</p>""" if intro else ""}{body}</div>')


# ---------------------------------------------------------------- Suchmaschinen
@router.api_route("/robots.txt", methods=LESEN)
def robots():
    return Response(f"User-agent: *\nDisallow: /api/\n\nSitemap: {BASE}/sitemap.xml\n", media_type="text/plain")


@router.api_route("/sitemap.xml", methods=LESEN)
def sitemap():
    urls = [(p, None) for p in ("/", *(f"/{s}" for s in SLUGS), *LISTEN, "/info.html")]
    urls += [u for fn in hooks.all_("app.sitemap.rig") for u in fn()]   # weitere Module: (Pfad, Stand oder None)
    rows = "".join(f"<url><loc>{escape(BASE + p)}</loc>{f'<lastmod>{d}</lastmod>' if d else ''}</url>\n" for p, d in urls)
    return Response(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{rows}</urlset>\n',
                    media_type="application/xml")
