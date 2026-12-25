"""Seiten des Tourenkatalogs (nur RigAnalyzer, Ticket #97): /touren (Karte, Filter, Karten) und /touren/<slug>.

Beide gehen ohne Anmeldung und duerfen in Suchmaschinen (eigener Titel, Beschreibung, Sitemap ueber hauptseite.py). Alles Lesbare
steht im HTML; Karte, Filter und Budget macht touren.js mit denselben Rechnern wie die App (toll.js, budget.js)."""

import json
from html import escape as e

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

import hooks
import sondermaut
import touren
import web

router = APIRouter(dependencies=[Depends(web.rig_host)])

SCRIPTS = ("vendor/leaflet/leaflet.js", "static-rig/toll.js", "static-rig/budget.js", "static-rig/touren.js")
STYLES = ("vendor/leaflet/leaflet.css", "static-rig/touren.css")
PUBLIC = frozenset({"/touren", "/static-rig/toll.js", "/static-rig/budget.js", "/static-rig/touren.js", "/static-rig/touren.css"})
PREFIXES = ("/touren/", "/static/vendor/leaflet/")
LESEN = ["GET", "HEAD"]   # Suchmaschinen und Link-Pruefer fragen oft nur den Kopf ab
MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
LIST_POINTS = 120   # Punkte je Tour auf der Uebersichtskarte


def _de(n):
    return f"{n:,}".replace(",", ".")


def _tag(iso):
    return ".".join(reversed(iso.split("-")))


def _dauer(h):
    m = round(h * 60)
    return f"{m // 60}:{m % 60:02d} h"


def saison(t):
    return f"{MONATE[t['saison'][0] - 1]} bis {MONATE[t['saison'][1] - 1]}"


def _json(data):
    """JSON fuer <script type="application/json">: < maskieren, damit kein </script> die Seite aufbricht."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _daten(t, k, punkte):
    """Was touren.js je Tour braucht: Linie, Filterwerte und die Eingaben fuer Maut und Budget."""
    d = {"slug": t["slug"], "titel": t["titel"], "region": t["region"], "arten": t["arten"], "saison": t["saison"]}
    if k:
        linie = k["linie"]
        step = max(1, len(linie) // punkte)
        d.update(tage=k["tage"], km=k["km"], gespann=k["gespann"]["urteil"], etappen=k["etappen"], laender=k["laender"],
                 special=k["special"], linie=[*linie[::step], linie[-1]])
    else:
        d["linie"] = [[p["lat"], p["lon"]] for p in t["punkte"]]
    return d


def _sonder():
    """Nur die Sondermaut-Objekte, die im Katalog vorkommen – nicht die ganze Tabelle auf jeder Seite."""
    ids = {s["id"] for t in touren.alle() for s in (touren.kennzahlen(t) or {}).get("special", [])}
    return {"objekte": [o for o in sondermaut.rules()["objekte"] if o["id"] in ids]}


def _gespann(k):
    u = k["gespann"]["urteil"]
    return f'<span class="tk-gs {u}">{e(touren.URTEIL[u])}</span>'


def _stand(ks):
    """Aeltester Stand aller gezeigten Kennzahlen – nichts juenger aussehen lassen, als es ist."""
    ks = [k["stand"] for k in ks if k]
    return _tag(min(ks)) if ks else None


def _seite(request, badge, intro, body, title, desc, pfad):
    base = hooks.one("core.public_url")(True)
    head = (f'<meta name="description" content="{e(desc)}">\n<link rel="canonical" href="{e(base + pfad)}">\n'
            f'<meta property="og:title" content="{e(title)}">\n<meta property="og:description" content="{e(desc)}">\n'
            f'<meta property="og:type" content="website">\n<meta property="og:url" content="{e(base + pfad)}">\n')
    page = hooks.one("core.page")(True, badge, intro, body, SCRIPTS, STYLES, title=title, head=head, user=bool(request.state.user))
    return HTMLResponse(page, headers={"Cache-Control": "no-cache"})


def _auswahl(name, label, werte):
    opts = "".join(f'<option value="{e(str(v))}">{e(t)}</option>' for v, t in werte)
    return f'<label>{e(label)}<select name="{name}"><option value="">alle</option>{opts}</select></label>'


def _karte(t, k):
    fakten = [e(t["region"])]
    if k:
        fakten += [f"{k['tage']} Tage", f"{_de(k['km'])} km", f"höchster Punkt {_de(k['hoechster'])} m" if k["hoechster"] else ""]
    chips = "".join(f'<span class="tk-art">{e(touren.ARTEN[a])}</span>' for a in t["arten"])
    return (f'<article class="card tk" data-slug="{t["slug"]}"><h2><a href="/touren/{t["slug"]}">{e(t["titel"])}</a></h2>'
            f'<p class="tk-f">{" · ".join(f for f in fakten if f)}<span class="tk-b"></span></p><p>{e(t["kurz"])}</p>'
            f'<p class="tk-c">{_gespann(k) if k else ""}{chips}</p></article>')


@router.api_route("/touren", methods=LESEN)
def katalog(request: Request):
    alle = [(t, touren.kennzahlen(t)) for t in touren.alle()]
    stand = _stand([k for _, k in alle])
    n = len(alle)
    regionen = sorted({t["region"] for t, _ in alle})
    intro = (f"{n} fertige Wohnmobil-Touren als Vorlage. Sucht euch eine aus und rechnet sie mit eurem eigenen Fahrzeug und ab "
             "eurem Ort neu – mit Höhen, Gewichten, Steigungen, Maut und Stellplätzen.")
    form = ('<form class="card tk-filter" id="tk-filter" aria-label="Touren filtern" hidden>'
            + _auswahl("region", "Land", [(r, r) for r in regionen])
            + _auswahl("art", "Landschaft", touren.ARTEN.items())
            + _auswahl("tage", "Dauer", [(5, "bis 5 Tage"), (7, "bis 7 Tage"), (9, "bis 9 Tage")])
            + _auswahl("km", "Strecke", [(300, "bis 300 km"), (500, "bis 500 km"), (800, "bis 800 km")])
            + _auswahl("budget", "Budget", [(300, "bis ca. 300 €"), (400, "bis ca. 400 €"), (500, "bis ca. 500 €")])
            + _auswahl("monat", "Reisemonat", [(i, m) for i, m in enumerate(MONATE, 1)])
            + '<label class="tk-chk"><input type="checkbox" name="gespann" value="1"> gut für Gespanne</label>'
            + '<p class="hint"><output id="tk-n"></output> <button type="button" class="linkbtn" id="tk-reset" hidden>Filter löschen</button></p></form>')
    body = (f'{form}<div id="tk-map" class="tk-map" role="region" aria-label="Karte der Touren"></div>'
            f'<div class="tk-list" id="tk-list">{"".join(_karte(t, k) for t, k in alle)}</div>'
            '<p class="hint" id="tk-none" hidden>Keine Tour passt zu diesen Filtern.</p>'
            f'<p class="hint">Gerechnet mit einem Wohnmobil von 7,43 m Länge, 2,87 m Höhe und 3,5 t{f", Stand {stand}" if stand else ""}. '
            'Das Budget ist eine Schätzung für Diesel, Maut und Übernachtungen ab dem Startpunkt der Tour, ohne Anfahrt, '
            'Verpflegung, Fähren und Panoramastraßen mit eigener Maut.</p>'
            f'<script type="application/json" id="tk-data">{_json({"touren": [_daten(t, k, LIST_POINTS) for t, k in alle], "sonder": _sonder()})}</script>')
    return _seite(request, "Touren", intro, body, "Wohnmobil-Touren in Europa: fertige Routen mit Karte und Budget | RigAnalyzer",
                  f"{n} fertige Wohnmobil-Touren vom Gardasee bis zu den Lofoten: Karte, Etappen, Steigungen, Budget und ob sie für Gespanne taugen.",
                  "/touren")


def _fakten(t, k):
    w = [("Dauer", f"{k['tage']} Tage, {k['naechte']} Nächte"), ("Strecke", f"{_de(k['km'])} km in {len(k['etappen'])} Etappen"),
         ("Reine Fahrzeit", f"ca. {_dauer(k['h'])}"), ("Beste Zeit", saison(t)),
         ("Höchster Punkt", f"{_de(k['hoechster'])} m" if k["hoechster"] is not None else ""),
         ("Bergauf insgesamt", f"{_de(round(k['hm'], -2))} m"),
         ("Lange Steigungen", f"bis ca. {k['steigung']} %" if k["steigung"] else "keine über 7 % auf mehr als 1 km"),
         ("Kehren", str(k["kehren"]) if k["kehren"] else "keine"), ("Fähre", "ja, in der Strecke enthalten" if k["faehre"] else ""),
         ("Länder", ", ".join(c["name"] for c in k["laender"]))]
    return "".join(f"<div><dt>{e(a)}</dt><dd>{e(b)}</dd></div>" for a, b in w if b)


def _mmtt(x):
    return ".".join(reversed(x.split("-"))) + "."


def _hinweise(k):
    out = [f"Laut Karte liegt eine Stelle auf der Strecke, die für dieses Fahrzeug nicht geht: {s}." for s in k["sperren"]]
    out += [f"{p['name']} ({_de(p['ele'])} m) ist üblicherweise nur vom {_mmtt(p['offen'][0])} bis {_mmtt(p['offen'][1])} offen."
            for p in k["paesse"] if p.get("offen")]
    return "".join(f'<p class="tk-warn">{e(x)}</p>' for x in out)


@router.api_route("/touren/{slug}", methods=LESEN)
def seite(slug: str, request: Request):
    t = touren.tour(slug)
    if not t:
        raise HTTPException(404, "Diese Tour gibt es nicht.")
    k = touren.kennzahlen(t)
    knopf = (f'<div class="card tk-go"><a class="tk-btn" href="/?katalog={t["slug"]}">Mit meinem Fahrzeug prüfen</a>'
             f'<form action="/" method="get"><input type="hidden" name="katalog" value="{t["slug"]}">'
             '<label for="tk-ab">Oder gleich mit Anfahrt:</label><input id="tk-ab" name="ab" type="search" required minlength="2" maxlength="120" '
             'placeholder="Euer Ort, z. B. Gießen" autocomplete="off"><button type="submit" class="ghost">Ab meinem Ort</button></form>'
             + ("" if request.state.user else '<p class="hint">Dafür braucht ihr ein Konto. Es ist kostenlos und wird von Hand freigeschaltet.</p>') + "</div>")
    teile = [f'<h2 class="tk-h">{e(t["titel"])}</h2><p class="tk-kurz">{e(t["kurz"])}</p>',
             '<div id="tk-map" class="tk-map" role="region" aria-label="Karte der Tour"></div>', knopf,
             f'<section class="card">{"".join(f"<p>{e(p)}</p>" for p in t["text"])}</section>']
    if k:
        g = k["gespann"]
        gruende = (": " + ", ".join(g["gruende"])) if g["gruende"] else ""
        teile.append(f'<section class="card"><h3>Auf einen Blick</h3><dl class="tk-dl">{_fakten(t, k)}</dl>{_hinweise(k)}'
                     f'<p>{_gespann(k)} <span class="hint">Eingeschätzt für 12 m Länge und 2,5 m Breite{e(gruende)}.</span></p></section>')
        rows = "".join(f"<tr><td>{i}</td><td>{e(x['von'])} → {e(x['nach'])}</td><td>{_de(x['km'])} km</td><td>{_dauer(x['h'])}</td>"
                       f"<td>{x['naechte'] or '–'}</td></tr>" for i, x in enumerate(k["etappen"], 1))
        teile.append('<section class="card"><h3>Etappen</h3><div class="tw"><table class="tk-t"><thead><tr><th>Nr.</th><th>Strecke</th><th>Länge</th>'
                     f'<th>Fahrzeit</th><th>Nächte</th></tr></thead><tbody>{rows}</tbody></table></div></section>'
                     '<section class="card" id="tk-budget" hidden><h3>Budget</h3><div></div></section>')
        teile.append(f'<p class="hint">Gerechnet mit einem Wohnmobil von 7,43 m Länge, 2,87 m Höhe und 3,5 t, Stand {_tag(k["stand"])}. '
                     'Mit eurem Fahrzeug kann die Strecke anders verlaufen. Alle Angaben ohne Gewähr, Schilder vor Ort gehen vor.</p>')
    else:
        teile.append('<p class="hint">Die Kennzahlen dieser Tour werden in der nächsten Nacht gerechnet.</p>')
    orte = [{"name": p["name"], "lat": p["lat"], "lon": p["lon"], "n": p.get("naechte", 0)} for p in t["punkte"]]
    data = _json({"tour": {**_daten(t, k, touren.LINE_POINTS), "orte": orte}, "sonder": _sonder()})
    teile.append(f'<script type="application/json" id="tk-data">{data}</script>')
    zahlen = f" {k['tage']} Tage, {_de(k['km'])} km" if k else ""
    return _seite(request, "Tour", '<a href="/touren">← Alle Touren</a>', "".join(teile), f"{t['titel']}: Wohnmobil-Tour mit Karte | RigAnalyzer",
                  f"{t['kurz']}{zahlen}. Karte, Etappen, Steigungen und Budget fürs Wohnmobil.", f"/touren/{t['slug']}")


@router.get("/api/touren/{slug}")
def api_tour(slug: str):
    """Planer-Punkte einer Katalogtour (der Planer ruft das bei /?katalog=<slug> auf)."""
    t = touren.tour(slug)
    if not t:
        raise HTTPException(404, "Diese Tour gibt es nicht.")
    return {"slug": t["slug"], "titel": t["titel"], "pts": touren.punkte(t)}


def public_paths():
    """Ohne Anmeldung erreichbar (Erweiterungspunkt app.public.rig); dazu PREFIXES (app.public_prefix.rig)."""
    return PUBLIC


def sitemap():
    """(Pfad, Stand) fuer die Sitemap der Hauptseite (Erweiterungspunkt app.sitemap.rig)."""
    ks = [(t["slug"], touren.kennzahlen(t)) for t in touren.alle()]
    return [("/touren", _iso([k for _, k in ks])), *((f"/touren/{s}", _iso([k])) for s, k in ks)]


def _iso(ks):
    return max((k["stand"] for k in ks if k), default=None)
