"""Tourenkatalog (nur RigAnalyzer, Ticket #97): fertige Womo-Touren als Planer-Punkte (touren.json, eigene Planung).

Die Kennzahlen (km, Steigungen, Kehren, Länder, Gespann-Urteil) rechnet der eigene Routenplaner samt Analyse:
- touren_stand.json  mitgelieferter Anfangsstand, damit der Katalog nach dem Ausrollen nicht leer ist
- DATA_DIR/touren/<slug>.json  Nachtrechnung; gilt nur, solange die Punkte der Tour noch dieselben sind
Nachts prueft loop(), welche Tour veraltet ist (Code, Kartenstand, Alter), und rechnet sie einzeln in einem eigenen
Prozess (`python -m touren <slug>`): Speicher ist danach wieder frei, die App blockiert nicht.
Maut und Budget rechnet weiter der Browser (toll.js, budget.js) – hier stehen nur die Eingaben dafuer.
"""

import datetime
import hashlib
import json
import logging
import os
import subprocess
import sys
import time

import analyze
import jobqueue
import osmdb
import planner

log = logging.getLogger("touren")

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "touren.json")
SEED = os.path.join(HERE, "touren_stand.json")
DATA = os.path.join(os.environ.get("DATA_DIR", "/data"), "touren")
MAX_AGE = 30 * 86400            # auch ohne neue Karten: Routing-Daten kommen monatlich
NIGHT = (3, 6)                  # Stunden, in denen gerechnet wird
TIMEOUT = 30 * 60               # je Tour
LINE_POINTS = 400               # Punkte je Tour fuer die Karte

# Womit gerechnet wird. Womo wie das Standardprofil in rig.js (DEFAULTS), Gespann = Zugfahrzeug + Wohnwagen.
WOMO = {"height": 2.87, "width": 2.33, "length": 7.43, "weight": 3.5, "axle": 2.0, "vmax": 110, "trailer": False}
GESPANN = {"height": 2.7, "width": 2.5, "length": 12.0, "weight": 3.5, "trailer": True}   # Gewichtsschilder gelten je Fahrzeug
KEHRE_ENG = GESPANN["length"] * 0.9    # wie evaluate() in rig.js: darunter nur mit Rangieren
KEHREN_VIELE = 20
LANG = 1000                            # m – Steigung = Schnitt ueber mindestens so viel Strecke. Die Spitzenwerte des
STEIL = 11                             # %   90-m-Hoehenmodells springen an Tunneln und Felswaenden auf 20 % und mehr
ARTEN = {"berge": "Berge", "wasser": "Seen & Fjorde", "strand": "Küste & Strand", "kultur": "Städte & Kultur", "wein": "Wein & Genuss"}
URTEIL = {"ja": "gut für Gespanne", "bedingt": "Gespann: nur mit Erfahrung", "nein": "Gespann: andere Strecke nötig"}

_ENGINE = ("touren.py", "analyze.py", "rig.py", "osmdb.py", "dem.py", "planner.py", "sondermaut.json", "passsperren.json")
_cache = {}


# ---------------------------------------------------------------- Katalog
def alle():
    """Die Touren aus touren.json, in Katalog-Reihenfolge."""
    if "touren" not in _cache:
        with open(FILE, encoding="utf-8") as f:
            _cache["touren"] = json.load(f)["touren"]
    return _cache["touren"]


def tour(slug):
    return next((t for t in alle() if t["slug"] == slug), None)


def punkte(t):
    """Planer-Punkte der Tour: {lat, lon, name, stop, nights?}."""
    out = []
    for p in t["punkte"]:
        n = p.get("naechte", 0)
        out.append({"lat": p["lat"], "lon": p["lon"], "name": p["name"], "stop": n > 0, **({"nights": n} if n else {})})
    return out


def naechte(t):
    return sum(p.get("naechte", 0) for p in t["punkte"])


# ---------------------------------------------------------------- gespeicherte Kennzahlen
def punkte_key(t):
    """Fingerabdruck der Tour selbst: andere Punkte -> alte Kennzahlen gelten nicht mehr."""
    raw = json.dumps(t["punkte"], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def stand_key():
    """Fingerabdruck von Code und Kartenstand: anders -> nachts neu rechnen."""
    if "engine" not in _cache:
        h = hashlib.sha256()
        for f in _ENGINE:
            with open(os.path.join(HERE, f), "rb") as fh:
                h.update(fh.read())
        _cache["engine"] = h.hexdigest()[:12]
    db = osmdb.get()
    built = f"{db.meta.get('built')}/{len(db.regions)}" if db else "-"
    return f"{_cache['engine']}|{built}"


def _file(slug):
    return os.path.join(DATA, f"{slug}.json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _seed():
    if "seed" not in _cache:
        _cache["seed"] = _read(SEED) or {}
    return _cache["seed"]


def kennzahlen(t):
    """Neuester gueltiger Stand der Tour (Nachtrechnung vor Anfangsstand) oder None."""
    pk = punkte_key(t)
    path = _file(t["slug"])
    try:
        mt = os.path.getmtime(path)
    except OSError:
        mt = None
    c = _cache.get(("k", t["slug"]))
    if not c or c[0] != mt:
        c = _cache[("k", t["slug"])] = (mt, _read(path) if mt else None)
    got = [d for d in (c[1], _seed().get(t["slug"])) if d and d.get("punkte_key") == pk]
    return max(got, key=lambda d: d.get("t", 0)) if got else None


def faellig(t, jetzt=None):
    """Muss die Tour neu gerechnet werden? (noch nie, neuer Code/Kartenstand, zu alt)"""
    k = kennzahlen(t)
    return not k or k.get("stand_key") != stand_key() or (jetzt or time.time()) - k.get("t", 0) > MAX_AGE


def speichern(t, k):
    os.makedirs(DATA, exist_ok=True)
    tmp = _file(t["slug"]) + ".neu"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(k, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, _file(t["slug"]))


# ---------------------------------------------------------------- rechnen
def _fahrstunden(r):
    """Fahrzeit einer Etappe wie travelHours() in rig.js."""
    return sum((s["km1"] - s["km0"]) / max(5, min(s.get("rv") or 60, WOMO["vmax"])) for s in r["segments"])


def _linie(teile):
    pts = [p for r in teile for s in r["segments"] for p in s["c"]]
    if not pts:
        return []
    step = max(1, len(pts) // LINE_POINTS)
    out = [[round(a, 4), round(b, 4)] for a, b in pts[::step]]
    end = [round(pts[-1][0], 4), round(pts[-1][1], 4)]
    return out if out[-1] == end else [*out, end]


def sperren(teile, veh):
    """Verbote auf der Strecke, die dieses Fahrzeug treffen – die roten Faelle aus evaluate() in rig.js, als kurze Texte."""
    rs, out = [x for r in teile for x in r["rig"]["restrictions"]], []
    if any(x["kind"] == "closed" for x in rs):
        out.append("ein Abschnitt ist gesperrt")
    if veh["trailer"] and any(x["kind"] in ("trailer", "caravan") for x in rs):
        out.append("ein Abschnitt ist für Anhänger gesperrt")
    if not veh["trailer"] and any(x["kind"] == "motorhome" for x in rs):
        out.append("ein Abschnitt ist für Wohnmobile gesperrt")
    for kind, text in (("height", "Durchfahrt nur {} m hoch"), ("width", "Durchfahrt nur {} m breit"),
                       ("length", "Sperre für Fahrzeuge über {} m Länge"), ("weight", "Gewichtsgrenze {} t")):
        v = [x["value"] for x in rs if x["kind"] == kind and x.get("value") is not None and x["value"] < veh[kind]]
        if v:
            out.append(text.format(f"{min(v):g}".replace(".", ",")))
    return out


def zu_schmal(teile, veh):
    """Strasse kaum breiter als das Fahrzeug (in rig.js ebenfalls rot, aber kein Verbot)."""
    v = [x["value"] for r in teile for x in r["rig"]["restrictions"]
         if x["kind"] == "roadwidth" and x.get("value") is not None and x["value"] < veh["width"] + 0.6]
    return [f"Straße stellenweise nur {min(v):g} m breit".replace(".", ",")] if v else []


def steigung(teile):
    """Steilste laengere Steigung (Schnitt in %, mindestens LANG Meter) oder 0."""
    return max((s["avg"] for r in teile for s in r["rig"]["steep"] if s["len"] >= LANG), default=0)


def gespann(teile):
    """Einschaetzung fuer ein uebliches Gespann (12 m, 2,5 m breit): {urteil, gruende}. Die genaue Pruefung mit dem
    eigenen Fahrzeug macht weiter die Analyse."""
    nein, bedingt = sperren(teile, GESPANN), zu_schmal(teile, GESPANN)
    rs = [x for r in teile for x in r["rig"]["restrictions"]]
    kehren = [h for r in teile for h in r["rig"]["hairpins"] if h["cls"] == "kehre"]
    eng = sum(1 for h in kehren if h["r"] < KEHRE_ENG)
    if eng:
        bedingt.append(f"{eng} sehr enge {'Kehre' if eng == 1 else 'Kehren'}")
    elif len(kehren) >= KEHREN_VIELE:
        bedingt.append(f"{len(kehren)} Kehren")
    steil = round(steigung(teile))
    if steil >= STEIL:
        bedingt.append(f"lange Steigungen um {steil} %")
    schmal = sum(x["len"] for x in rs if x["kind"] in ("singlelane", "roadwidth")) / 1000
    if schmal >= 5:
        bedingt.append(f"{round(schmal)} km schmale Straße")
    return {"urteil": "nein" if nein else "bedingt" if bedingt else "ja", "gruende": nein + bedingt}


def zusammenfassen(t, plan, teile):
    """Analyse-Ergebnisse der Etappen -> die Kennzahlen, die Katalog und Tourseite zeigen."""
    ends = [p for i, p in enumerate(t["punkte"]) if i and (p.get("naechte") or i == len(t["punkte"]) - 1)]
    von, etappen = t["punkte"][0]["name"], []
    for r, p in zip(teile, ends):
        etappen.append({"von": von, "nach": p["name"], "km": round(r["stats"]["km"]), "h": round(_fahrstunden(r), 2),
                        "naechte": p.get("naechte", 0)})
        von = p["name"]
    laender = {}
    for r in teile:
        for c in r["rig"]["countries"]:
            e = laender.setdefault(c["cc"], {"cc": c["cc"], "name": c["name"], "km": 0, "motorway_km": 0, "toll_km": 0, "days": 0})
            for k in ("km", "motorway_km", "toll_km"):
                e[k] += c[k]
            e["days"] += 1      # jede Etappe im Land = ein Reisetag, wie combine() in rig.js
    paesse = {p["name"]: {"name": p["name"], "ele": p["ele"], "offen": p.get("offen")} for r in teile for p in r["rig"]["passes"]}
    special = [{"id": s["id"], "km": s["km"]} for r in teile for s in r["rig"]["special"]]
    return {
        "km": round(sum(r["stats"]["km"] for r in teile)), "h": round(sum(e["h"] for e in etappen), 1),
        "tage": len(etappen) if not naechte(t) else naechte(t) + 1, "naechte": naechte(t), "etappen": etappen,
        "hm": sum(r["rig"]["ascent"] or 0 for r in teile),
        "hoechster": max((p[1] for r in teile for p in r["rig"]["profile"]), default=None),
        "steigung": round(steigung(teile)),
        "kehren": sum(1 for r in teile for h in r["rig"]["hairpins"] if h["cls"] == "kehre"),
        "paesse": list(paesse.values()), "laender": sorted(laender.values(), key=lambda c: -c["km"]), "special": special,
        "faehre": bool(plan.get("has_ferry")), "maut": bool(plan.get("has_toll")),
        "sperren": sperren(teile, WOMO) + zu_schmal(teile, WOMO), "gespann": gespann(teile), "linie": _linie(teile),
    }


def rechnen(t):
    """Tour mit dem Standard-Womo planen und jede Etappe analysieren. PlanError/AnalyzeError gehen durch."""
    plan = planner.plan(punkte(t), "rig", "fast", dict(WOMO), t["titel"])
    stages, _ = analyze.parse_stages(plan["gpx"].encode())
    teile = []
    for _name, _n, pts in stages:
        gpx = analyze.stage_gpx(pts)
        if analyze.needs_live(gpx):
            raise analyze.AnalyzeError("Karten fuer die Tour fehlen")   # nie nebenbei Overpass fragen
        r = analyze.analyze(gpx, "etappe.gpx", options={"rig": True, "coord_step": 5})
        if not r["rig"].get("elevation"):
            raise analyze.AnalyzeError("Höhendaten fehlen gerade")      # sonst staende „keine Steigung“ im Katalog
        teile.append({"stats": {"km": r["stats"]["km"]}, "rig": r["rig"],
                      "segments": [{k: s.get(k) for k in ("km0", "km1", "rv", "c")} for s in r["segments"]]})
    now = time.time()
    return {"t": round(now), "stand": datetime.date.fromtimestamp(now).isoformat(), "punkte_key": punkte_key(t),
            "stand_key": stand_key(), **zusammenfassen(t, plan, teile)}


# ---------------------------------------------------------------- Nachtlauf
def nacht(frei=lambda: True, jetzt=None, starten=None, pause=time.sleep):
    """Alle faelligen Touren nacheinander rechnen, solange Nacht ist. frei(): laeuft gerade keine Analyse?
    -> Anzahl gerechneter Touren. Ein Fehler laesst den alten Stand stehen, morgen wieder."""
    jetzt, starten, n = jetzt or datetime.datetime.now, starten or _starten, 0
    for t in alle():
        if not faellig(t):
            continue
        while not frei() and NIGHT[0] <= jetzt().hour < NIGHT[1]:
            pause(60)
        if not NIGHT[0] <= jetzt().hour < NIGHT[1]:
            break
        try:
            starten(t["slug"])
            n += 1
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("Katalogtour %s nicht gerechnet: %s", t["slug"], e)
    return n


def _starten(slug):
    env = {**os.environ, "DATA_DIR": os.path.dirname(DATA), "TRAFFIC_PRELOAD": "0"}   # Verkehrslage braucht der Katalog nicht
    subprocess.run([sys.executable, "-m", "touren", slug], cwd=HERE, env=env, check=True, timeout=TIMEOUT)  # noqa: S603 – feste Argumente


def loop(frei=lambda: True):
    jobqueue.lower_priority(19)
    while True:
        now = datetime.datetime.now()
        start = now.replace(hour=NIGHT[0], minute=10, second=0, microsecond=0)
        if start <= now:
            start += datetime.timedelta(days=1)
        time.sleep((start - now).total_seconds())
        try:
            n = nacht(frei)
            if n:
                log.info("Tourenkatalog: %d Touren neu gerechnet", n)
        except Exception:
            log.exception("Tourenkatalog: Nachtlauf abgebrochen")


def main(argv):
    """`python -m touren <slug>` rechnet eine Tour; `--seed <datei> [slug …]` schreibt den Anfangsstand."""
    logging.basicConfig(level=logging.INFO)
    jobqueue.lower_priority(19)
    if argv[:1] == ["--seed"]:
        out = _read(argv[1]) or {}
        for t in [x for x in alle() if not argv[2:] or x["slug"] in argv[2:]]:
            t0 = time.monotonic()
            try:
                out[t["slug"]] = rechnen(t)
            except (planner.PlanError, analyze.AnalyzeError) as e:
                log.error("%s: %s", t["slug"], e)
                continue
            log.info("%s: %d km in %.0f s", t["slug"], out[t["slug"]]["km"], time.monotonic() - t0)
            with open(argv[1], "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        return 0
    t = tour(argv[0]) if argv else None
    if not t:
        log.error("unbekannte Tour")
        return 2
    try:
        speichern(t, rechnen(t))
    except (planner.PlanError, analyze.AnalyzeError) as e:
        log.error("%s: %s", t["slug"], e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
