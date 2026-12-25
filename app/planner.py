"""Routenplaner: fragt den eigenen Valhalla-Dienst (Open Source, Docker auf dem Server) und liefert GPX.

Ride: Motorrad-Profil in drei Spielarten (schnell / ohne Autobahn / kurvig).
Rig:  plant mit den Fahrzeugmassen – bis 3,5 t ohne Anhaenger als Pkw mit Hoehe/Breite
      (sonst wuerden Lkw-Verbote unnoetig umfahren), schwerer oder mit Anhaenger als Lkw
      mit Hoehe, Breite, Laenge, Gewicht und Achslast.
Haltepunkte mit "stop" (Uebernachtung) teilen die Route in Etappen = Tracks in der GPX,
die der Analyzer dann als Reise mit Fahrplan behandelt.
"""

import json
import logging
import os
from xml.sax.saxutils import escape

import httpx

log = logging.getLogger("planner")

VALHALLA_URL = os.environ.get("VALHALLA_URL", "http://valhalla:8002")
AREA = os.environ.get("PLAN_AREA", "Deutschland, Österreich, Schweiz, Norditalien, Dänemark, Norwegen, Schweden"
                                   " und der Korridor Richtung Verdon/Provence/Katalonien")
MAX_POINTS = 25
MAX_KM = float(os.environ.get("MAX_KM", "1000"))   # Grenze der Analyse je Strecke bzw. Etappe

RIDE_MODES = {
    "fast": ("motorcycle", {"use_highways": 1.0, "use_tolls": 0.5}),
    "noway": ("motorcycle", {"use_highways": 0.0, "use_tolls": 0.0}),
    # kleine Strassen: Roller-Profil meidet Autobahnen/Hauptstrassen, Tempo hoch gesetzt
    "curvy": ("motor_scooter", {"use_primary": 0.0, "use_highways": 0.0, "top_speed": 120, "use_hills": 0.5}),
}


class PlanError(Exception):
    """Fehler mit Text fuer die Seite."""


def _num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return min(max(v, lo), hi)


def avoid_flags(avoid):
    """{"toll": bool, "ferry": bool} aus Anfrage/Tour (Ticket #22, 0.42.0) – alles andere zaehlt als nein.
    Dazu "countries": ["CH", …] (0.84.0, #95), nur wenn Laender gemieden werden."""
    import grenzen
    a = avoid if isinstance(avoid, dict) else {}
    ccs = grenzen.clean(a.get("countries"))
    return {"toll": a.get("toll") is True, "ferry": a.get("ferry") is True, **({"countries": ccs} if ccs else {})}


def _avoid_countries(avoid, coords):
    """Gemiedene Laender (0.84.0, #95) -> (exclude_polygons, wirklich gemiedene Laender, Hinweise). Liegt ein Punkt der
    Tour (lat, lon) im Land, bleibt es erlaubt."""
    import grenzen
    ccs, inside = grenzen.split(avoid_flags(avoid).get("countries", []), coords)
    polys, left = grenzen.boxes(ccs)
    notes = [f"{grenzen.names(inside)} nicht gemieden – dort liegt ein Punkt eurer Tour"] if inside else []
    if left:
        notes.append(f"{grenzen.names(left)} nicht gemieden – so viele Länder gehen nicht auf einmal")
    return polys, [c for c in ccs if c not in left], notes


def trip_avoid(avoid, pts):
    """avoid fuer Teilstuecke einer Tour: Laender, in denen irgendein Punkt der GANZEN Tour liegt, fallen weg – sonst
    wuerde ein Abschnitt ein Land meiden, durch das die Planung der ganzen Tour faehrt (0.84.0, #95)."""
    av = avoid_flags(avoid)
    if "countries" not in av:
        return avoid
    coords = [(_num(p.get("lat"), -90, 90, None), _num(p.get("lon"), -180, 180, None)) for p in pts]
    return {**av, "countries": _avoid_countries(avoid, [c for c in coords if None not in c])[1]}


def _rig_costing(veh, avoid_motorway, avoid=None, prefer=None):
    """Wie RigCosting.kt in RigNavi (gleiche Werte!). avoid: Maut/Faehren meiden (0.42.0) – nur gesetzt, wenn gewollt,
    sonst gilt Valhallas Standard (0,5). prefer "short" (0.70.0): use_distance 1 – die Apps rechnen „Kürzeste“ beim
    Neuberechnen unterwegs so; die Planung haelt die Strecke zusaetzlich mit Zwischenpunkten fest (apply_prefer)."""
    h, w = _num(veh.get("height"), 1.5, 5, 3.2), _num(veh.get("width"), 1, 4, 2.35)
    length, t = _num(veh.get("length"), 3, 25, 7.5), _num(veh.get("weight"), 1, 40, 3.5)
    vmax = int(_num(veh.get("vmax"), 40, 130, 100))
    common = {"height": h, "width": w, "top_speed": vmax, "exclude_unpaved": True,
              "use_highways": 0.0 if avoid_motorway else 1.0}
    av = avoid_flags(avoid)
    if av["toll"]:
        common["use_tolls"] = 0.0
    if av["ferry"]:
        common["use_ferry"] = 0.0
    if prefer == "short":
        common["use_distance"] = 1.0
    if t <= 3.5 and not veh.get("trailer"):
        return "auto", common
    return "truck", {**common, "length": length, "weight": t,
                     "axle_load": _num(veh.get("axle"), 0.5, 12, 2.5), "hazmat": False}


def _decode(poly, precision=6):
    """Valhalla-Polyline (Genauigkeit 1e6) -> [(lat, lon)]."""
    out, idx, lat, lon, f = [], 0, 0, 0, 10 ** precision
    while idx < len(poly):
        for which in (0, 1):
            shift = result = 0
            while True:
                b = ord(poly[idx]) - 63
                idx += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            d = ~(result >> 1) if result & 1 else result >> 1
            if which == 0:
                lat += d
            else:
                lon += d
        out.append((lat / f, lon / f))
    return out


def leg_groups(points, default):
    """Abschnitte gleicher Einstellung in Folge -> [(modus, [punkt-indizes])]. points[i]["mode"] gilt fuer den
    Abschnitt BIS zu Punkt i (Start hat keinen); fehlt er, gilt default. Gruppen teilen den Grenzpunkt."""
    modes = [(p.get("mode") or default) for p in points[1:]]
    groups = []
    for i, m in enumerate(modes, start=1):
        if groups and groups[-1][0] == m:
            groups[-1][1].append(i)
        else:
            groups.append((m, [i - 1, i]))
    return groups


def _avoid(avoid_zones, start, end):
    """Umweltzonen-IDs -> (exclude_polygons, Hinweis). Zonen, die Start oder Ziel (lat, lon) enthalten, bleiben
    drin und kommen in den Hinweis (seit v0.19.0)."""
    import lez
    from shapely.geometry import Point
    if not isinstance(avoid_zones, list):
        return [], None
    ids = [z for z in avoid_zones if isinstance(z, str)]
    polys, kept = lez.exclude_polygons(ids, [start, end])
    by_id = {z["id"]: z for z in lez.zones() or []}
    notes = []
    for zid in kept:
        z = by_id[zid]
        wo = "Start" if z["geom"].intersects(Point(start[1], start[0])) else "Ziel"
        notes.append(f"{wo} liegt in der Umweltzone {z['name']}")
    return polys, "; ".join(dict.fromkeys(notes)) or None


def _diagnose(ask, idx, coords, pts, costing, opts, app):
    """Nach „keine Route“: den ersten Abschnitt finden, der allein nicht geht, und sagen, ob es am Fahrzeug liegt."""
    def nm(i):
        return (pts[i].get("name") or f"Punkt {i + 1}").split(",")[0]

    for a, b in zip(idx, idx[1:]):
        locs = [{"lat": coords[a][0], "lon": coords[a][1], "type": "break"},
                {"lat": coords[b][0], "lon": coords[b][1], "type": "break"}]
        r, _ = ask(locs, costing, opts)
        if r.status_code == 200:
            continue
        if app == "rig":
            car, _ = ask(locs, "auto", {})
            if car.status_code == 200:
                # Liegt es am Startpunkt? Zurueck zum vorigen Punkt muss gehen (von dort kam man gerade hin) – geht auch das
                # nicht, kommt das Fahrzeug aus a nicht heraus (z. B. Ausfahrt eines Platzes gesperrt, Einfahrt erlaubt)
                if a > 0:
                    back, _ = ask([{**locs[0]}, {"lat": coords[a - 1][0], "lon": coords[a - 1][1], "type": "break"}], costing, opts)
                    if back.status_code != 200:
                        return (f"Keine Route ab „{nm(a)}“ mit eurem Fahrzeug: Von „{nm(a)}“ kommt euer Fahrzeug laut Karte nicht wieder weg "
                                f"(nur hinein) – die Ausfahrt ist für euer Fahrzeug gesperrt (Durchfahrtsverbot, Gewicht, Länge oder Höhe), "
                                f"für Pkw geht es. Einen anderen Platz wählen oder „{nm(a)}“ an die Straße davor verschieben.")
                return (f"Keine Route für den Abschnitt {nm(a)} → {nm(b)} mit eurem Fahrzeug: Für Pkw geht es, für euer Fahrzeug "
                        f"ist die Zufahrt laut Karte gesperrt (Durchfahrtsverbot, Gewicht, Länge oder Höhe). "
                        f"„{nm(b)}“ etwas verschieben oder einen anderen Platz wählen.")
        return (f"Keine Route für den Abschnitt {nm(a)} → {nm(b)}. Liegt „{nm(b)}“ an einer Straße im "
                f"Planungsgebiet ({AREA})? Sonst den Punkt etwas verschieben.")
    return None


def plan(points, app, mode="fast", vehicle=None, name=None, avoid_zones=None, nights=None, avoid=None, compare=False):
    """points: [{lat, lon, stop?, mode?}] -> dict(gpx, km, minutes, stages, leg_modes, costing, night_hints).
    nights (nur Rig): {"hours": 5, "km": 500, "per_stage": [2, None]} -> Nachtplatz-Vorschlaege fuer zu lange Etappen.
    Abschnitte mit eigener Einstellung (mode je Punkt) werden stueckweise geplant und aneinandergehaengt.
    compare (0.84.0, #95): werden Laender gemieden, zum Vergleich auch ohne das planen -> country_base {km, minutes}."""
    pts = [p for p in points or [] if isinstance(p, dict)]
    if len(pts) < 2:
        raise PlanError("Mindestens Start und Ziel setzen.")
    if len(pts) > MAX_POINTS:
        raise PlanError(f"Höchstens {MAX_POINTS} Punkte.")
    allowed = ("fast", "noway") if app == "rig" else tuple(RIDE_MODES)
    mode = mode if mode in allowed else "fast"
    for p in pts:
        if p.get("mode") not in allowed:
            p.pop("mode", None)
    for i, p in enumerate(pts):   # Aufenthalt am Zwischenpunkt: Minuten, nur zwischen Start und Ziel
        st = stay_min(p.get("stay"))
        if st and 0 < i < len(pts) - 1 and not p.get("stop"):
            p["stay"] = st
        else:
            p.pop("stay", None)
    coords = []
    for p in pts:
        lat, lon = _num(p.get("lat"), -90, 90, None), _num(p.get("lon"), -180, 180, None)
        if lat is None or lon is None:
            raise PlanError("Ungültiger Punkt.")
        coords.append((lat, lon))

    # Umweltzonen umfahren: nur Rig; Zonen an Start/Ziel bleiben drin (Hinweis)
    excl, lez_note = _avoid(avoid_zones, coords[0], coords[-1]) if app == "rig" else ([], None)
    # Laender meiden (0.84.0, #95): ebenso, gesperrt werden nur die Grenzuebergaenge
    borders, countries, country_notes = _avoid_countries(avoid, coords) if app == "rig" else ([], [], [])

    def ask(locs, costing, opts):
        nonlocal excl, lez_note, borders, countries
        req = {"locations": locs, "costing": costing, "costing_options": {costing: opts},
               "units": "kilometers", "language": "de-DE", "directions_type": "none"}
        if excl or borders:
            req["exclude_polygons"] = [*excl, *borders]
        try:
            r = httpx.post(f"{VALHALLA_URL}/route", json=req, timeout=180)
            if borders and r.status_code != 200:   # erst die Laender wieder erlauben, Umweltzonen bleiben gemieden
                import grenzen
                log.info("Valhalla ohne Route ohne %s, plane mit", countries)
                country_notes.append(f"Ohne {grenzen.names(countries)} gibt es keinen Weg – geplant wie sonst")
                borders, countries = [], []
                req.pop("exclude_polygons")
                if excl:
                    req["exclude_polygons"] = excl
                r = httpx.post(f"{VALHALLA_URL}/route", json=req, timeout=180)
            if excl and r.status_code != 200:   # mit Ausschluss keine Route -> ohne Ausschluss neu planen
                log.info("Valhalla ohne Route mit Umweltzonen-Ausschluss, plane ohne")
                excl, lez_note = [], "; ".join(filter(None, [lez_note, "Umfahren nicht möglich"]))
                del req["exclude_polygons"]
                r = httpx.post(f"{VALHALLA_URL}/route", json=req, timeout=180)
        except httpx.HTTPError as e:
            log.warning("Valhalla nicht erreichbar: %s", e)
            raise PlanError("Der Routenplaner ist gerade nicht erreichbar.") from e
        return r, (r.json() if r.headers.get("content-type", "").startswith("application/json") else {})

    groups = leg_groups(pts, mode)
    legs, ends, note, costing_used, total_len, total_time = [], [], None, None, 0.0, 0.0
    has_toll = has_ferry = False
    for gmode, idx in groups:
        # Zwischenpunkte "through": keine Wende am Punkt; Uebernachtungen, Gruppengrenzen + Ende "break"
        # auch Punkte mit Aufenthalt: dort haelt man an, und der Abschnitt endet dort (km fuer den Fahrplan)
        locs = [{"lat": coords[i][0], "lon": coords[i][1],
                 "type": "break" if i in (idx[0], idx[-1]) or pts[i].get("stop") or pts[i].get("stay") else "through"}
                for i in idx]
        # Fahrtrichtung (Eckdaten aus einem GPX-Import): Punkte auf Autobahnen sonst oft auf der Gegenfahrbahn
        for loc, i in zip(locs, idx):
            h = _num(pts[i].get("heading"), 0, 360, None)
            if h is not None and h == h:   # nicht NaN
                loc["heading"], loc["heading_tolerance"] = round(h) % 360, 60
        if app == "rig":
            costing, opts = _rig_costing(vehicle or {}, gmode == "noway", avoid)
        else:
            costing, opts = RIDE_MODES.get(gmode, RIDE_MODES["fast"])
        r, data = ask(locs, costing, opts)
        # Roller-Profil (kleine Strassen) darf keine Kraftfahrstrassen: ist ein Punkt nur so erreichbar,
        # mit dem Motorrad ohne Autobahn nochmal versuchen
        if r.status_code != 200 and costing == "motor_scooter" and data.get("error_code") in (442, 443):
            costing, opts = RIDE_MODES["noway"]
            r, data = ask(locs, costing, opts)
            note = "Nur über kleine Straßen ging es nicht durchgehend – geplant ohne Autobahn."
        if r.status_code != 200:
            code, msg = data.get("error_code"), data.get("error", getattr(r, "text", "")[:200])
            log.info("Valhalla %s: %s", code, msg)
            where = ""
            if len(groups) > 1:
                def nm(i):
                    return pts[i].get("name") or f"Punkt {i + 1}"

                where = f" für den Abschnitt {nm(idx[0])} → {nm(idx[-1])}"
            if code in (171, 170, 442, 443):
                # Welcher Abschnitt klemmt? Paarweise nachfragen; geht er mit Pkw, liegt es am Fahrzeug
                # (Durchfahrtsverbot, Gewicht/Laenge/Hoehe) – typisch: Platz nur ueber eine gesperrte Zufahrt erreichbar.
                why = _diagnose(ask, idx, coords, pts, costing, opts, app) if len(idx) >= 2 else None
                if why:
                    raise PlanError(why)
                raise PlanError(f"Keine Route{where} gefunden. Liegen alle Punkte an einer Straße im Planungsgebiet ({AREA})?")
            raise PlanError(f"Keine Route{where} gefunden ({msg}).")
        trip = data["trip"]
        has_toll = has_toll or bool(trip["summary"].get("has_toll"))
        has_ferry = has_ferry or bool(trip["summary"].get("has_ferry"))
        costing_used = costing_used or costing
        total_len += trip["summary"]["length"]
        total_time += trip["summary"]["time"]
        brk = [i for i, loc in zip(idx, locs) if loc["type"] == "break"][1:]
        for leg, end in zip(trip["legs"], brk):
            legs.append({"km": round(leg["summary"]["length"], 1), "min": round(leg["summary"]["time"] / 60),
                         "sec": leg["summary"]["time"], "shape": _decode(leg["shape"]),
                         "stay": pts[end].get("stay", 0)})   # Aufenthalt am Ende des Abschnitts (nights.py)
            ends.append(end)
    # Etappen = zusammenhaengende Legs bis zur naechsten Uebernachtung
    stages, cur = [], []
    for leg, end in zip(legs, ends):
        cur.append(leg)
        if pts[end].get("stop") or end == len(pts) - 1:
            stages.append(cur)
            cur = []
    costing = costing_used
    s = {"length": total_len, "time": total_time}
    leg_modes = [(p.get("mode") or mode) for p in pts[1:]]
    title = name or ("Geplante Reise" if len(stages) > 1 else "Geplante Route")
    trk = []
    for n, st in enumerate(stages, 1):
        pts_xml = "".join(f'<trkpt lat="{la:.6f}" lon="{lo:.6f}"/>' for leg in st for la, lo in leg["shape"])
        nm = f"Etappe {n}" if len(stages) > 1 else title
        trk.append(f"<trk><name>{escape(nm)}</name><trkseg>{pts_xml}</trkseg></trk>")
    gpx = ('<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="RideAnalyzer-Routenplaner (Valhalla)" '
           f'xmlns="http://www.topografix.com/GPX/1/1"><metadata><name>{escape(title)}</name></metadata>{"".join(trk)}</gpx>\n')
    st_out = [{"km": round(sum(leg["km"] for leg in st), 1), "min": sum(leg["min"] for leg in st)} for st in stages]
    base = None
    if compare and countries:
        try:
            b = plan([dict(p) for p in pts], app, mode, vehicle, None, avoid_zones, None, {**avoid_flags(avoid), "countries": []})
            base = {"km": b["km"], "minutes": b["minutes"]}
        except PlanError as e:   # der Vergleich ist Beiwerk
            log.info("Vergleich ohne gemiedene Laender: %s", e)
    return {"gpx": gpx, "km": round(s["length"], 1), "minutes": round(s["time"] / 60), "costing": costing,
            "countries_avoided": countries, "country_note": "; ".join(country_notes) or None, "country_base": base,
            "stages": st_out, "max_km": MAX_KM, "too_long": any(x["km"] > MAX_KM for x in st_out), "note": note,
            "leg_modes": leg_modes, "lez_note": lez_note,
            # je Abschnitt Laenge, Fahrzeit und Zielpunkt – daraus legt der Fahrplan Aufenthalte auf den km
            "legs": [{"km": leg["km"], "min": leg["min"], "to": end} for leg, end in zip(legs, ends)],
            # faehrt die Route trotzdem ueber Maut/Faehre? avoid_note sagt es, wenn „meiden“ an war
            "has_toll": has_toll, "has_ferry": has_ferry, "avoid_note": _avoid_note(avoid, has_toll, has_ferry) if app == "rig" else None,
            "night_hints": night_hints(stages, vehicle, nights) if app == "rig" else None}


def _avoid_note(avoid, has_toll, has_ferry):
    av = avoid_flags(avoid)
    miss = [w for w, on, has in (("Maut", av["toll"], has_toll), ("Fähre", av["ferry"], has_ferry)) if on and has]
    return f"{' und '.join(miss)} ließ sich nicht ganz vermeiden" if miss else None


# ---------------------------------------------------------------- Alternativrouten (nur Rig)
VARIANT_MIN_KM = 1.0      # Alternative muss irgendwo so weit von der Hauptroute abweichen, sonst ist sie keine
VARIANT_SHAPE = 400       # Punkte je Variante fuer die Karte


def _hav(a, b):
    import math
    dla, dlo = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    h = math.sin(dla / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlo / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def _bearing(a, b):
    import math
    la1, la2, dlo = math.radians(a[0]), math.radians(b[0]), math.radians(b[1] - a[1])
    y = math.sin(dlo) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dlo)
    return round(math.degrees(math.atan2(y, x)) + 360) % 360


def _thin(shape, n):
    if len(shape) <= n:
        return list(shape)
    step = (len(shape) - 1) / (n - 1)
    return [shape[round(k * step)] for k in range(n)]


def _dense(shape, step_km=0.5):
    """Lange gerade Stuecke mit Zwischenpunkten fuellen – sonst misst der Vergleich nur an den Stuetzpunkten."""
    out = list(shape[:1])
    for a, b in zip(shape, shape[1:]):
        n = min(200, int(_hav(a, b) / step_km))
        out += [(a[0] + (b[0] - a[0]) * k / (n + 1), a[1] + (b[1] - a[1]) * k / (n + 1)) for k in range(1, n + 1)]
        out.append(b)
    return out


def _via_for(alt, main):
    """Punkt der Alternative, der am weitesten von der Hauptroute weg liegt -> (lat, lon, heading, abstand_km).
    Als Zwischenpunkt gesetzt, faehrt der Planer (und RigNavi) genau diese Variante nach."""
    a, m = _thin(_dense(alt), 300), _thin(_dense(main), 800)
    best, bd = 0, -1.0
    for i, p in enumerate(a):
        d = min(_hav(p, q) for q in m)
        if d > bd:
            best, bd = i, d
    p, q = a[max(0, best - 1)], a[min(len(a) - 1, best + 1)]
    return a[best][0], a[best][1], _bearing(p, q), bd


def _vias_for(alt, main, tol=1.0):
    """Wie _via_for, aber je abweichendem Stueck einen Punkt (dort, wo es am weitesten weg ist), in Fahrreihenfolge –
    so braucht der Nachbau langer Strecken nicht je Punkt eine eigene Runde (0.69.0)."""
    a, m = _thin(_dense(alt), 300), _thin(_dense(main), 800)
    d = [min(_hav(p, q) for q in m) for p in a]
    runs, cur = [], None
    for i, x in enumerate(d):
        if x > tol:
            cur = i if cur is None or x > d[cur] else cur
        elif cur is not None:
            runs.append(cur)
            cur = None
    if cur is not None:
        runs.append(cur)
    out = []
    for i in runs:
        p, q = a[max(0, i - 1)], a[min(len(a) - 1, i + 1)]
        out.append((a[i][0], a[i][1], _bearing(p, q), d[i]))
    return out


def _gpx_shape(gpx):
    import re
    return [(float(la), float(lo)) for la, lo in re.findall(r'<trkpt lat="([-\d.]+)" lon="([-\d.]+)"', gpx)]


VIA_MAX = 3               # hoechstens so viele Zwischenpunkte, um eine Variante nachzubauen
VIA_ROUNDS = 3            # so viele Runden „Punkte setzen, neu planen“ (je eine Valhalla-Anfrage ueber den Abschnitt)
VIA_OK_MAX_KM = 3.0       # … bei langen Strecken bis zu so viel (s. _rebuild)
VIA_OK_KM = 1.0           # nachgebaute Strecke weicht nirgends weiter ab -> passt
REF_KM = 30               # „über A 2“: so viele km auf der Autobahn, die die Planung kaum nutzt
OVERLAP_MIN = 0.3         # „Anderer Rückweg“ erst, wenn die Planung so viel schon Gefahrenes nutzt …
OVERLAP_GAIN = 0.2        # … und die Variante deutlich weniger
AWAY_WIDTHS = (0.05, 0.15)  # „Hinweg meiden“ (0.69.0): Breiten der gemiedenen Huelle in Grad (~4 und ~11 km)
AWAY_END_KM = 15          # Start und Ende des Abschnitts bleiben frei – so weit (oder 15 %) ab dort wird nicht gemieden
AWAY_MIN_KM = 10          # kuerzere gemeinsame Stuecke lohnen keinen eigenen Rueckweg
AWAY_VIA_MAX = 5          # Umwege um den Hinweg brauchen mehr Zwischenpunkte zum Nachbauen
MORE_PARALLEL = int(os.environ.get("PLAN_MORE_PARALLEL", "1"))   # Abschnitte zugleich – 2 war nicht schneller (Valhalla)
MORE_MAX_SECTIONS = 6     # „Mehr Strecken“ fuer die ganze Reise: je Abschnitt 5–30 s – mehr Abschnitte einzeln antippen
AWAY_MAX_KM = 400         # Valhalla nimmt nur Huellen bis 1000 km Umfang (error 167)


def sections(points):
    """Abschnitte zwischen zwei Halten (Start, Nacht, Aufenthalt, Ziel) -> [(a, b)] Punkt-Indizes.
    Reine Durchfahrtspunkte (stop false, ohne Aufenthalt) liegen innerhalb eines Abschnitts."""
    halts = [i for i, p in enumerate(points) if i in (0, len(points) - 1) or p.get("stop") or stay_min(p.get("stay"))]
    return list(zip(halts, halts[1:]))


def _refs(legs):
    """Autobahn-km je Nummer aus Valhalla-Manoeuvern: {"A 2": 228.0}"""
    import re
    km = {}
    for leg in legs:
        for m in leg.get("maneuvers") or []:
            for s in m.get("street_names") or []:
                if re.fullmatch(r"A ?\d+[a-z]?", s):
                    s = "A " + s[1:].strip()
                    km[s] = km.get(s, 0.0) + m.get("length", 0.0)
    return km


def _ask(locs, costing, opts, excl, alternates=0, exclude_locations=None):
    """Eine Valhalla-Anfrage -> [{km, minutes, shape, refs}] (Hauptroute zuerst, dann Alternativen) oder [].
    exclude_locations (0.81.0, Umfahren): [{lat, lon}] – Valhalla meidet die Kanten an diesen Punkten."""
    req = {"locations": locs, "costing": costing, "costing_options": {costing: opts}, "units": "kilometers",
           "language": "de-DE", "directions_type": "maneuvers"}
    if alternates:
        req["alternates"] = alternates
    if excl:
        req["exclude_polygons"] = excl
    if exclude_locations:
        req["exclude_locations"] = exclude_locations
    try:
        r = httpx.post(f"{VALHALLA_URL}/route", json=req, timeout=180)
        data = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError) as e:
        log.info("Variante nicht verfuegbar: %s", e)
        return []
    out = []
    for trip in [data.get("trip")] + [a.get("trip") for a in data.get("alternates") or []]:
        if not trip:
            continue
        legs = trip.get("legs") or []
        out.append({"km": round(trip["summary"]["length"], 1), "minutes": round(trip["summary"]["time"] / 60),
                    "shape": [pt for leg in legs for pt in _decode(leg["shape"])], "refs": _refs(legs)})
    return out


def _deviation(a, b):
    """Groesster Abstand (km) eines Punkts von a zur Strecke b."""
    return _via_for(a, b)[3] if a and b else 0.0


def _label(cand, base):
    """Was unterscheidet die Variante? Autobahnen, die sie lange faehrt und die Planung kaum: „über A 2“."""
    own = [r for r, km in sorted(cand["refs"].items(), key=lambda kv: -kv[1])
           if km >= REF_KM and base["refs"].get(r, 0.0) < km * 0.3]
    return "über " + " und ".join(own[:2]) if own else None


def _locs(pts, idx):
    out = []
    for i in idx:
        p = pts[i]
        loc = {"lat": _num(p.get("lat"), -90, 90, 0), "lon": _num(p.get("lon"), -180, 180, 0),
               "type": "break" if i in (idx[0], idx[-1]) else "through"}
        h = _num(p.get("heading"), 0, 360, None)
        if h is not None and h == h:
            loc["heading"], loc["heading_tolerance"] = round(h) % 360, 60
        out.append(loc)
    return out


def _rebuild(cand, sub, costing, opts, excl, via_max=VIA_MAX):
    """Variante mit Zwischenpunkten nachbauen, damit sie beim Speichern und in RigNavi bleibt: an jedem Stueck, das
    noch abweicht, einen Punkt setzen (seit 0.69.0 alle auf einmal), neu planen, pruefen – hoechstens via_max Punkte
    (lange Strecken je 300 km einen mehr) in VIA_ROUNDS Runden. -> (order, km, minutes, shape) oder None.
    order: die Punkte zwischen Anfang und Ende des Abschnitts in Fahrreihenfolge – {"keep": k} = k-ter bisheriger
    Punkt im Abschnitt, sonst ein neuer Zwischenpunkt {lat, lon, heading}."""
    shape = cand["shape"]
    inner = [(_num(p.get("lat"), -90, 90, 0), _num(p.get("lon"), -180, 180, 0)) for p in sub[1:-1]]
    vias, got = [], None
    via_max += int(cand["km"] // 300)
    # gemessen wird an ~300 Stuetzpunkten: bei langen Strecken liegen die 2–3 km auseinander, 1 km waere dort Rauschen
    tol = max(VIA_OK_KM, min(VIA_OK_MAX_KM, cand["km"] / 300))
    for _ in range(VIA_ROUNDS + 1):
        pts = [sub[0], *sorted([{"lat": la, "lon": lo, "heading": hd, "_at": at} for la, lo, hd, at in vias]
                               + [{**p, "_at": _pos(shape, q), "_keep": k} for k, (p, q) in enumerate(zip(sub[1:-1], inner), 1)],
                               key=lambda x: x["_at"]), sub[-1]]
        res = _ask(_locs(pts, list(range(len(pts)))), costing, opts, excl)
        if not res:
            return None
        got = res[0]
        miss = _vias_for(shape, got["shape"], tol)
        if not miss and abs(got["km"] - cand["km"]) <= max(1.0, cand["km"] * 0.02):
            order = [{"keep": p["_keep"]} if "_keep" in p else {"lat": round(p["lat"], 6), "lon": round(p["lon"], 6), "heading": p["heading"]}
                     for p in pts[1:-1]]
            return order, got["km"], got["minutes"], got["shape"]
        if not miss or len(vias) >= via_max:   # deckt sich, Laenge passt aber nicht (Schleife) – oder keine Punkte mehr frei
            return None
        top = sorted(miss, key=lambda x: -x[3])[:via_max - len(vias)]   # die groessten Abweichungen zuerst
        vias += [(la, lo, hd, _pos(shape, (la, lo))) for la, lo, hd, _ in top]
    return None


def _pos(shape, p):
    """Lage eines Punkts auf einer Strecke als Anteil 0..1 (naechster Stuetzpunkt)."""
    s = _thin(shape, 600)
    k = min(range(len(s)), key=lambda i: _hav(s[i], p))
    return k / max(1, len(s) - 1)


def _tags(vs, vehicle=None, other=None):
    """Schilder fuer die gefundenen Strecken: Schnellste/Kürzeste (bei Gleichstand alle), dazu mit Spritschaetzung
    (sprit.py, seit 0.68.0) Spritsparend/Ausgewogen und – wenn es schon gefahrene Strecke gibt (other = Teil der
    Reise davor) – „Anderer Rückweg“ fuer die schnellste Variante, die sie weitgehend meidet."""
    import sprit
    for key, tag in (("minutes", "Schnellste"), ("km", "Kürzeste")):
        best = min(v[key] for v in vs)
        for v in vs:
            if v[key] <= best:
                v["tags"].append(tag)
    veh = vehicle or {}
    try:
        ups = sprit.ascents([v["shape"] for v in vs])   # alle auf einmal: jede Hoehenkachel nur einmal lesen
    except Exception as e:   # noqa: BLE001 – Hoehenmodell nicht da: dann eben ohne Schaetzung
        log.info("Hoehenmeter fuer Varianten nicht verfuegbar: %s", e)
        ups = [None] * len(vs)
    for v, up in zip(vs, ups):
        if up is None:
            v["liters"] = v["eur"] = v["up_m"] = None
            continue
        v["up_m"] = round(up)
        v["liters"] = round(sprit.liters(v["km"], v["minutes"], up, veh), 1)
        v["eur"] = round(sprit.euro(v["liters"], veh))
    sprit.tags(vs)
    if other:
        for v in vs:
            v["overlap"] = round(sprit.overlap(v["shape"], other), 2)
        main = vs[0]
        ok = [v for v in vs[1:] if v["overlap"] <= main["overlap"] - OVERLAP_GAIN]
        # die schnellste, die den Hinweg weitgehend meidet (seit 0.69.0 – vorher die mit der geringsten Ueberschneidung,
        # das war oft „Ohne Autobahn“ mit einer Stunde mehr); meidet ihn keine weitgehend, die mit der geringsten
        low = [v for v in ok if v["overlap"] < OVERLAP_MIN]
        best = min(low, key=lambda v: (v["minutes"], v["overlap"])) if low else min(ok, key=lambda v: v["overlap"], default=None)
        if best and main["overlap"] >= OVERLAP_MIN:
            best["tags"].append("Anderer Rückweg")


def _corridor(shape, before, w):
    """Was der Abschnitt vom schon Gefahrenen nochmal faehrt, als EINE Huelle fuer exclude_polygons (viele Kaesten
    sprengen Valhallas Umfangsgrenze) – Anfang und Ende des Abschnitts bleiben frei. -> [[lon, lat], …] oder None."""
    import sprit
    from shapely.geometry import LineString
    m, b = sprit._resample(shape, 2.0), sprit._resample(before, 0.5)
    if len(m) < 4 or len(b) < 2:
        return None
    near = sprit._near_mask(m, b, 0.3)
    end = max(AWAY_END_KM, len(m) * 2.0 * 0.15) / 2.0   # in Punkten (alle 2 km)
    runs, cur = [], []
    for i, ok in enumerate(near):
        if ok and end <= i <= len(m) - 1 - end:
            cur.append(i)
        elif cur and i - cur[-1] > 3:   # kleine Luecken (Parallelfahrbahn, Abfahrt) ueberbruecken
            runs.append(cur)
            cur = []
    runs.append(cur)
    run = max(runs, key=len)
    if len(run) * 2.0 < AWAY_MIN_KM:
        return None
    lo, hi = run[0], run[-1]
    cap = int(AWAY_MAX_KM / 2.0)
    if hi - lo > cap:
        mid = (lo + hi) // 2
        lo, hi = mid - cap // 2, mid + cap // 2
    poly = LineString([(q[1], q[0]) for q in m[lo:hi + 1]]).buffer(w, cap_style=2).simplify(0.01)
    if poly.geom_type != "Polygon":
        return None
    return [[round(x, 5), round(y, 5)] for x, y in poly.exterior.coords]


def _section_variants(pts, a, b, vehicle, mode, avoid_zones, avoid, rest=False):
    """Varianten fuer den Abschnitt a..b: Valhalla-Alternativen (nur ohne Durchfahrtspunkte), kuerzeste Strecke
    (use_distance), Gegenvariante zur Autobahn – jede mit Zwischenpunkten nachgebaut und neu gemessen."""
    from concurrent.futures import ThreadPoolExecutor

    sub = [dict(p) for p in pts[a:b + 1]]
    legs = [(p.get("mode") or mode) for p in sub[1:]]
    sec_mode = "noway" if all(m == "noway" for m in legs) else "fast"
    other = "fast" if sec_mode == "noway" else "noway"
    costing, opts = _rig_costing(vehicle or {}, sec_mode == "noway", avoid)
    excl, _ = _avoid(avoid_zones, (sub[0]["lat"], sub[0]["lon"]), (sub[-1]["lat"], sub[-1]["lon"]))
    excl = [*excl, *_avoid_countries(avoid, [])[0]]   # avoid kommt aus trip_avoid: Laender mit Tourpunkten sind schon raus
    all_idx = list(range(len(sub)))

    def other_mode():
        try:
            return plan([{k: v for k, v in p.items() if k != "mode"} for p in sub], "rig", other, vehicle, None, avoid_zones, avoid=avoid)
        except PlanError:
            return None

    pool = ThreadPoolExecutor(5)   # Valhalla rechnet parallel – auf dem Server sonst ~20 s je Abschnitt
    f_main = pool.submit(plan, [dict(p) for p in sub], "rig", mode, vehicle, None, avoid_zones, None, avoid)
    f_base = pool.submit(_ask, _locs(sub, all_idx), costing, opts, excl)
    f_other = pool.submit(other_mode)
    f_alt = pool.submit(_ask, _locs(sub, [0, 1]), costing, opts, excl, 2) if len(sub) == 2 else None   # nur zwischen zwei Punkten
    f_short = pool.submit(_ask, _locs(sub, all_idx), costing, {**opts, "use_distance": 1.0}, excl)
    # „Anderer Rückweg“: was ist die Reise vorher schon gefahren? Den Teil davor selbst planen (nicht „alles ausser
    # in der Naehe dieses Abschnitts“ – faehrt der Rueckweg den Hinweg zurueck, fiele der Hinweg sonst mit weg).
    # Nur davor: der erste Abschnitt ist nie ein Rueckweg (bis 0.68.1 zaehlte auch der Teil danach)
    f_before = pool.submit(plan, [dict(p) for p in pts[:a + 1]], "rig", mode, vehicle, None, avoid_zones, None, avoid) \
        if rest and a > 0 else None
    try:
        main = f_main.result()
    except PlanError:
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    main_shape = _gpx_shape(main["gpx"])
    base = (f_base.result() or [{"refs": {}}])[0]
    out = [{"id": "aktuell", "label": "Aktuelle Planung", "km": main["km"], "minutes": main["minutes"],
            "shape": main_shape, "apply": None, "tags": []}]

    def known(shape, km, minutes):
        return any(abs(km - v["km"]) <= max(0.5, v["km"] * 0.01) and abs(minutes - v["minutes"]) <= max(1, v["minutes"] * 0.01)
                   and _deviation(shape, v["shape"]) < VARIANT_MIN_KM for v in out)

    with pool:
        cands = [(f"alt{n}", c) for n, c in enumerate(f_alt.result()[1:], 1)] if f_alt else []
        # kuerzeste Strecke nur, wenn sie wirklich kuerzer ist – sonst lohnt der Nachbau nicht
        cands += [("kurz", c) for c in f_short.result()[:1] if c["km"] < main["km"] - max(1.0, main["km"] * 0.01)]
        before = []
        if f_before:
            try:
                before = _gpx_shape(f_before.result()["gpx"])
            except PlanError:
                pass
        # „Hinweg meiden“ (0.69.0): faehrt der Abschnitt Gefahrenes nochmal, gezielt drumherum fragen – Valhallas
        # Alternativen bleiben sonst fast immer am Hinweg (Lüneburg zurück über A 2 statt A 7)
        hulls = [h for h in (_corridor(main_shape, before, w) for w in AWAY_WIDTHS) if h] if before else []
        away = list(pool.map(lambda h: _ask(_locs(sub, all_idx), costing, opts, [*(excl or []), h]), hulls))
        cands += [(f"weg{n}", r[0]) for n, r in enumerate(away, 1) if r]
        o = f_other.result()
        o_shape = _gpx_shape(o["gpx"]) if o else []

        def same_as_other(c):   # „kuerzeste“ ist oft genau „ohne Autobahn“ – die gibt es schon, ohne teuren Nachbau
            return o and abs(c["km"] - o["km"]) <= max(0.5, o["km"] * 0.01) and _deviation(c["shape"], o_shape) < VARIANT_MIN_KM
        cands = [(cid, c) for cid, c in cands if not known(c["shape"], c["km"], c["minutes"]) and not same_as_other(c)]
        built = list(pool.map(lambda x: _rebuild(x[1], sub, costing, opts, excl,
                                                 AWAY_VIA_MAX if x[0].startswith("weg") else VIA_MAX), cands))
    for (cid, c), rb in zip(cands, built):
        if not rb:
            log.info("Variante %s liess sich nicht nachbauen", cid)
            continue
        order, km, minutes, shape = rb
        if all("keep" in x for x in order) or known(shape, km, minutes):
            continue
        label = _label(c, base) or ("Abseits vom Hinweg" if cid.startswith("weg") else "Andere Strecke")
        n = sum(1 for v in out if v["label"].split(" (")[0] == label)
        out.append({"id": cid, "label": f"{label} ({n + 1})" if n else label, "km": km, "minutes": minutes, "shape": shape,
                    "apply": {"section": [a, b], "order": order}, "tags": []})
    if o and not known(o_shape, o["km"], o["minutes"]):
        out.append({"id": other, "label": "Ohne Autobahn" if other == "noway" else "Mit Autobahn", "km": o["km"],
                    "minutes": o["minutes"], "shape": _gpx_shape(o["gpx"]), "apply": {"section": [a, b], "mode": other}, "tags": []})
    _tags(out, vehicle, before)
    return out


# ---------------------------------------------------------------- Route bevorzugen (0.70.0, Ticket #85 Stufe 3)
PREFERS = ("std", "fast", "short", "eco", "balanced")
PREFER_LABEL = {"fast": "Schnellste", "short": "Kürzeste", "eco": "Spritsparend", "balanced": "Ausgewogen"}
PREFER_SUPERLATIV = {"fast": "schnellste", "short": "kürzeste", "eco": "sparsamste", "balanced": "ausgewogenste"}
PREFER_CACHE = 300        # gemerkte Entscheidungen (je Abschnitt 5–30 s Rechnen) – Neuplanen ohne Aenderung geht sofort
_prefer_cache = {}


DETOUR_TOUCH_M = 30       # Umfahren (0.81.0): so nah an der Stelle zaehlt als „faehrt drueber“
DETOUR_END_M = 200        # … liegt die Stelle so nah am Start/Ende des Abschnitts, gibt es keinen Umweg
DETOUR_ON_M = 100         # … und so weit darf die bisherige Planung von ihr weg sein (sonst ist die Tour veraltet)
DETOUR_VIA_TOL = 0.05     # km: jedes Stueck des Umwegs, das so weit von der alten Strecke abweicht, bekommt einen Punkt


def _seg_dist_m(p, a, b):
    """Abstand (m) des Punkts p zur Strecke a–b, (lat, lon), flach genaehert – fuer kurze Stuecke genau genug."""
    import math
    kx = 111320 * math.cos(math.radians(p[0]))
    ax, ay, bx, by = (a[1] - p[1]) * kx, (a[0] - p[0]) * 110540, (b[1] - p[1]) * kx, (b[0] - p[0]) * 110540
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
    return math.hypot(ax + t * dx, ay + t * dy)


def _touch_m(shape, p):
    """Kleinster Abstand (m) einer Strecke zum Punkt p."""
    if len(shape) < 2:
        return _hav(shape[0], p) * 1000 if shape else float("inf")
    return min(_seg_dist_m(p, a, b) for a, b in zip(shape, shape[1:]))


def _rebuild_avoiding(cand, main, sub, costing, opts, excl, spot):
    """Umweg mit Zwischenpunkten nachbauen, die ihn auch OHNE exclude_locations halten: anders als _rebuild (1 km
    Toleranz) zaehlt hier jede Abweichung ab DETOUR_VIA_TOL – ein Umweg um eine Bruecke weicht oft nur wenige hundert
    Meter ab. Punkte nach Abweichung, einer mehr je Runde, bis die Strecke die Stelle nicht mehr beruehrt.
    -> (order, km, minutes, shape) oder None (order wie bei _rebuild)."""
    cands = sorted(_vias_for(cand["shape"], main["shape"], DETOUR_VIA_TOL), key=lambda x: -x[3])
    shape = cand["shape"]
    for n in range(1, min(VIA_MAX, len(cands)) + 1):
        vias = [{"lat": la, "lon": lo, "heading": hd, "_at": _pos(shape, (la, lo))} for la, lo, hd, _ in cands[:n]]
        inner = [{**p, "_at": _pos(shape, (_num(p.get("lat"), -90, 90, 0), _num(p.get("lon"), -180, 180, 0))), "_keep": k}
                 for k, p in enumerate(sub[1:-1], 1)]
        pts = [sub[0], *sorted(vias + inner, key=lambda x: x["_at"]), sub[-1]]
        res = _ask(_locs(pts, list(range(len(pts)))), costing, opts, excl)
        if not res:
            return None
        got = res[0]
        if _touch_m(got["shape"], spot) >= DETOUR_TOUCH_M:
            order = [{"keep": p["_keep"]} if "_keep" in p else {"lat": round(p["lat"], 6), "lon": round(p["lon"], 6), "heading": p["heading"]}
                     for p in pts[1:-1]]
            return order, got["km"], got["minutes"], got["shape"]
    return None


def detour(points, leg_to, spot, vehicle=None, mode="fast", avoid_zones=None, avoid=None):
    """Rote Stelle umfahren (0.81.0, nur Rig): den Abschnitt, in dem die Strecke zu Punkt leg_to liegt, ohne die
    Stelle planen (exclude_locations) und mit Zwischenpunkten nachbauen. -> {"ok": True, section, km, minutes, dkm,
    dmin, coords, apply: {section, order}} (apply wie bei Abschnitts-Varianten) oder {"ok": False, "reason"}."""
    pts = [p for p in points or [] if isinstance(p, dict)]
    if not 2 <= len(pts) <= MAX_POINTS:
        raise PlanError(f"Zwei bis {MAX_POINTS} Punkte.")
    lat = _num((spot or {}).get("lat"), -90, 90, None)
    lon = _num((spot or {}).get("lon"), -180, 180, None)
    if lat is None or lon is None:
        raise PlanError("Ungültige Stelle.")
    sec = next(((a, b) for a, b in sections(pts) if isinstance(leg_to, int) and a < leg_to <= b), None)
    if sec is None:
        raise PlanError("Abschnitt nicht gefunden.")
    a, b = sec
    sub = [dict(p) for p in pts[a:b + 1]]
    p0 = (_num(sub[0].get("lat"), -90, 90, 0), _num(sub[0].get("lon"), -180, 180, 0))
    p1 = (_num(sub[-1].get("lat"), -90, 90, 0), _num(sub[-1].get("lon"), -180, 180, 0))
    if min(_hav(p0, (lat, lon)), _hav(p1, (lat, lon))) * 1000 < DETOUR_END_M:
        return {"ok": False, "reason": "Die Stelle liegt direkt am Start oder Ziel dieses Abschnitts."}
    legs = [(p.get("mode") or mode) for p in sub[1:]]
    sec_mode = "noway" if all(m == "noway" for m in legs) else "fast"
    costing, opts = _rig_costing(vehicle or {}, sec_mode == "noway", avoid)
    excl, _ = _avoid(avoid_zones, p0, p1)
    excl = [*excl, *_avoid_countries(trip_avoid(avoid, pts), [])[0]]
    locs = _locs(sub, list(range(len(sub))))
    main = (_ask(locs, costing, opts, excl) or [None])[0]
    if not main:
        raise PlanError("Planung gerade nicht möglich.")
    if _touch_m(main["shape"], (lat, lon)) > DETOUR_ON_M:
        return {"ok": False, "reason": "Die Stelle liegt nicht mehr auf der geplanten Strecke – erst neu planen."}
    cand = (_ask(locs, costing, opts, excl, exclude_locations=[{"lat": lat, "lon": lon}]) or [None])[0]
    if not cand or _touch_m(cand["shape"], (lat, lon)) < DETOUR_TOUCH_M:
        return {"ok": False, "reason": "Kein Umweg gefunden."}
    rb = _rebuild_avoiding(cand, main, sub, costing, opts, excl, (lat, lon))
    if not rb:
        return {"ok": False, "reason": "Kein Umweg gefunden."}
    order, km, minutes, shape = rb
    return {"ok": True, "section": [a, b], "km": km, "minutes": minutes, "dkm": round(km - main["km"], 1),
            "dmin": minutes - main["minutes"], "coords": [[round(x, 5), round(y, 5)] for x, y in _thin(shape, VARIANT_SHAPE)],
            "apply": {"section": [a, b], "order": order}}


def prefer_of(p, trip_prefer="std"):
    """Vorliebe fuer den Abschnitt, der an Punkt p endet: eigene Einstellung, sonst die der Reise."""
    v = p.get("prefer") if isinstance(p, dict) else None
    return v if v in PREFERS else (trip_prefer if trip_prefer in PREFERS else "std")


def leg_prefers(points, trip_prefer="std"):
    """Je Teilstrecke (Punkt i -> i+1) die Vorliebe ihres Abschnitts – fuers Reisepaket (RigNavi rechnet damit neu)."""
    out = []
    for a, b in sections(points):
        out += [prefer_of(points[b], trip_prefer)] * (b - a)
    return out


def _pick(vs, prefer):
    """Variante nach Vorliebe (nur aktuell und nachgebaute – keine, die die Autobahn-Einstellung umstellt) oder None."""
    import sprit
    vs = [v for v in vs if v["apply"] is None or v["apply"].get("order")]
    if prefer in ("eco", "balanced") and any(v.get("liters") is None for v in vs):
        return None
    key = {"fast": lambda v: (v["minutes"], v["km"]), "short": lambda v: (v["km"], v["minutes"]),
           "eco": lambda v: (v["liters"], v["minutes"]),
           "balanced": lambda v: (v["eur"] + v["minutes"] * sprit.ZEITWERT, v["minutes"])}[prefer]
    return min(vs, key=key)


def apply_prefer(points, vehicle=None, mode="fast", avoid_zones=None, avoid=None, prefer="std"):
    """Vor dem Planen: je Abschnitt mit Vorliebe (Schnellste, Kürzeste, Spritsparend, Ausgewogen) die Varianten
    rechnen (_section_variants), die passende waehlen und mit Zwischenpunkten festhalten. Diese Punkte tragen
    "auto": <vorliebe> und werden jedes Mal neu bestimmt (gemerkt in _prefer_cache); bei „Standard“ fliegen sie raus.
    -> (punkte, hinweise). Abschnitte ohne Vorliebe bleiben unveraendert."""
    pts = [dict(p) for p in points or [] if isinstance(p, dict)]
    prefer = prefer if prefer in PREFERS else "std"
    if not any(prefer_of(p, prefer) != "std" for p in pts) and not any(p.get("auto") for p in pts):
        return pts, []
    base = [p for p in pts if not p.get("auto")]
    if len(base) < 2:
        return pts, []
    avoid = trip_avoid(avoid, base)
    notes, out = [], list(base)
    for a, b in reversed(sections(base)):   # von hinten: neue Punkte verschieben keine, die noch dran sind
        pref = prefer_of(base[b], prefer)
        if pref == "std":
            continue
        sec = f"{_name(base[a], a)} → {_name(base[b], b)}"
        key = json.dumps([[(p.get("lat"), p.get("lon"), p.get("mode"), bool(p.get("stop"))) for p in base[:b + 1]],
                          vehicle, mode, avoid_zones, avoid, pref, b], sort_keys=True, default=str)
        hit = _prefer_cache.get(key)
        if hit is None:
            try:
                vs = _section_variants(base, a, b, vehicle, mode, avoid_zones, avoid, rest=a > 0)
            except PlanError:
                vs = []
            best = _pick(vs, pref) if vs else None
            hit = (best["apply"]["order"], best["label"]) if best and best["apply"] else ((), None) if best else None
            if hit is not None:
                if len(_prefer_cache) >= PREFER_CACHE:
                    _prefer_cache.pop(next(iter(_prefer_cache)))
                _prefer_cache[key] = hit
        if hit is None:
            notes.append(f"{PREFER_LABEL[pref]} für {sec} ließ sich nicht bestimmen – geplant wie Standard")
            continue
        order, label = hit
        if not order:
            notes.append(f"{sec}: die Planung ist schon die {PREFER_SUPERLATIV[pref]} Strecke")
            continue
        inner, nxt = [], base[b]
        for x in reversed(order):   # neue Punkte erben die Autobahn-Einstellung des naechsten bisherigen Punkts
            if "keep" in x:
                nxt = base[a + x["keep"]]
                inner.insert(0, nxt)
            else:
                q = {"lat": x["lat"], "lon": x["lon"], "heading": x["heading"], "name": f"{PREFER_LABEL[pref]} (automatisch)",
                     "stop": False, "auto": pref}
                if nxt.get("mode"):
                    q["mode"] = nxt["mode"]
                inner.insert(0, q)
        out[a + 1:b] = inner
        n = sum(1 for q in inner if q.get("auto"))
        notes.append(f"{PREFER_LABEL[pref]} für {sec}: {label}, mit {n} Zwischenpunkt{'en' if n > 1 else ''} festgehalten")
    if len(out) > MAX_POINTS:
        return base, [f"Zu viele Punkte für „Route bevorzugen“ (höchstens {MAX_POINTS}) – geplant wie Standard"]
    return out, notes[::-1]


def _name(p, i):
    return (p.get("name") or f"Punkt {i + 1}").split(",")[0]


def _whole_trip(pts, secs, vehicle, mode, avoid_zones, avoid, known=()):
    """„Mehr Strecken suchen“ (0.69.0): je Abschnitt die Varianten rechnen und daraus ganze Reisen bauen – kuerzeste,
    sparsamste, ausgewogene Strecke und der Rueckweg abseits vom Hinweg. -> Liste ohne „aktuell“ (je mit apply.parts)."""
    from concurrent.futures import ThreadPoolExecutor

    import sprit
    if len(secs) > MORE_MAX_SECTIONS:
        raise PlanError(f"Mehr Strecken für die ganze Reise gibt es bis {MORE_MAX_SECTIONS} Abschnitte – "
                        "tippt oben einen Abschnitt an.")
    with ThreadPoolExecutor(MORE_PARALLEL) as pool:   # je Abschnitt rechnet Valhalla schon parallel
        per = list(pool.map(lambda s: _section_variants(pts, *s, vehicle, mode, avoid_zones, avoid, rest=True), secs))

    def cost(v):
        return v["eur"] + v["minutes"] * sprit.ZEITWERT if v.get("eur") is not None else None

    picks = (("kurz", "Kürzeste Strecke", lambda vs: min(vs, key=lambda v: (v["km"], v["minutes"]))),
             ("spar", "Sparsamste Strecke", lambda vs: min(vs, key=lambda v: (v["liters"], v["minutes"]))
              if all(v.get("liters") is not None for v in vs) else None),
             ("ausgewogen", "Ausgewogene Strecke", lambda vs: min(vs, key=lambda v: (cost(v), v["minutes"]))
              if all(cost(v) is not None for v in vs) else None),
             ("rueck", "Rückweg abseits vom Hinweg", lambda vs: next((v for v in vs if "Anderer Rückweg" in v["tags"]), None)))
    out, seen = [], set()
    for vid, label, pick in picks:
        chosen = [pick(vs) or vs[0] for vs in per]
        key = tuple(v["id"] for v in chosen)
        if all(v["apply"] is None for v in chosen) or key in seen:
            continue
        km, minutes = round(sum(v["km"] for v in chosen), 1), sum(v["minutes"] for v in chosen)
        if any(abs(km - o["km"]) <= max(0.5, o["km"] * 0.005) and abs(minutes - o["minutes"]) <= max(1, o["minutes"] * 0.005)
               for o in known):
            continue   # z. B. „sparsamste“ = ueberall ohne Autobahn – die steht schon da
        seen.add(key)
        parts = [v["apply"] for v in chosen if v["apply"]]
        names = [f"{_name(pts[a], a)} → {_name(pts[b], b)}" for (a, b), v in zip(secs, chosen) if v["apply"]]
        out.append({"id": f"ganz-{vid}", "label": label, "km": km, "minutes": minutes, "shape": [q for v in chosen for q in v["shape"]],
                    # von hinten nach vorn anwenden: neue Zwischenpunkte verschieben sonst die Punkte spaeterer Abschnitte
                    "apply": {"parts": parts[::-1]}, "changes": names, "tags": []})
    return out


def variants(points, vehicle=None, mode="fast", avoid_zones=None, avoid=None, section=None, more=False):
    """Varianten zur aktuellen Planung (seit 0.67.0 je Abschnitt, Ticket #85) ->
    {"variants": [{id, label, km, minutes, coords, apply, tags}], "sections": [{from, to, km, minutes}], "section": n|None}.
    Erste Variante = aktuelle Planung. Hat die Tour mehrere Abschnitte (Halte: Nacht, Aufenthalt) und ist kein
    Abschnitt gewaehlt, gibt es nur die Gegenvariante zur Autobahn fuer alles; die Abschnitts-Varianten laedt die
    Seite erst auf Wunsch (bis zu 25 Punkte – nicht alles auf einmal). apply.section = [a, b] aendert nur diesen
    Abschnitt: apply.order = neue Punktfolge innerhalb des Abschnitts (s. _rebuild) oder apply.mode."""
    mode = mode if mode in ("fast", "noway") else "fast"
    pts = [p for p in points or [] if isinstance(p, dict)]
    if not 2 <= len(pts) <= MAX_POINTS:
        raise PlanError(f"Zwei bis {MAX_POINTS} Punkte.")
    avoid = trip_avoid(avoid, pts)
    secs = sections(pts)
    names = [{"from": _name(pts[a], a), "to": _name(pts[b], b), "a": a, "b": b} for a, b in secs]
    if section is None and len(secs) == 1:
        section = 0
    if isinstance(section, int) and not isinstance(section, bool) and 0 <= section < len(secs):
        # nur dieser Abschnitt: die ganze Reise nicht noch einmal planen (die Seite kennt sie schon)
        out = _section_variants(pts, *secs[section], vehicle, mode, avoid_zones, avoid, rest=len(secs) > 1)
        info = names
    else:
        section = None
        main = plan(pts, "rig", mode, vehicle, None, avoid_zones, avoid=avoid)
        info = [{**n, "km": round(sum(x["km"] for x in main["legs"] if a < x["to"] <= b), 1),
                 "minutes": sum(x["min"] for x in main["legs"] if a < x["to"] <= b)} for n, (a, b) in zip(names, secs)]
        out = [{"id": "aktuell", "label": "Aktuelle Planung", "km": main["km"], "minutes": main["minutes"],
                "shape": _gpx_shape(main["gpx"]), "apply": None, "tags": []}]
        legs = [(p.get("mode") or mode) for p in pts[1:]]
        other = "fast" if all(m == "noway" for m in legs) else "noway"
        try:
            o = plan([{k: v for k, v in p.items() if k != "mode"} for p in pts], "rig", other, vehicle, None, avoid_zones, avoid=avoid)
        except PlanError:
            o = None
        if o and not (abs(o["km"] - main["km"]) <= main["km"] * 0.01 and abs(o["minutes"] - main["minutes"]) <= max(1, main["minutes"] * 0.01)):
            out.append({"id": other, "label": "Ohne Autobahn" if other == "noway" else "Mit Autobahn", "km": o["km"],
                        "minutes": o["minutes"], "shape": _gpx_shape(o["gpx"]), "apply": {"mode": other}, "tags": []})
        if more and len(secs) > 1:
            out += _whole_trip(pts, secs, vehicle, mode, avoid_zones, avoid, known=list(out))
        _tags(out, vehicle)
        if not (more and len(secs) > 1):
            # nur Planung gegen „Ohne Autobahn“: „Kürzeste“/„Ausgewogen“ waeren hier nichts wert – gesucht ist noch nichts
            for v in out:
                v["tags"] = [x for x in v["tags"] if x not in ("Kürzeste", "Ausgewogen")]
    for v in out:
        v["coords"] = [[round(la, 5), round(lo, 5)] for la, lo in _thin(v.pop("shape"), VARIANT_SHAPE)]
    return {"variants": out, "sections": info, "section": section, "more": bool(more and section is None and len(secs) > 1)}


def stay_min(v):
    """Aufenthalt in Minuten (0.47.0, Ticket #2): ganze Minuten, hoechstens 24 h; Unsinn (auch True/False) -> 0."""
    if isinstance(v, bool):
        return 0
    m = _num(v, 0, 1440, None)
    return int(round(m)) if m and m == m else 0


def night_hints(stages, vehicle, nights):
    """Tageslimit {"hours", "km", "per_stage", "split"} -> Nachtplatz-Vorschlaege (nights.suggest) oder None (aus / Fehler).
    per_stage: je Etappe eigene Stunden (km = h × 100), 0 = aus, None = globaler Wert.
    split (Ticket #92): Etappen verteilen – "limit" (Standard), "even", "first_long"."""
    if not isinstance(nights, dict):
        return None
    hours, km = _num(nights.get("hours"), 2, 12, None), _num(nights.get("km"), 100, 1200, None)
    per = nights.get("per_stage") if isinstance(nights.get("per_stage"), list) else []
    eff = []   # je Etappe (Stunden, km, eigene Einstellung)
    for i in range(len(stages)):
        o = per[i] if i < len(per) and not isinstance(per[i], bool) else None
        h = _num(o, 0, 12, None) if isinstance(o, (int, float)) else None
        if h is None or h != h:
            eff.append((hours, km, False))
        elif h == 0:
            eff.append((None, None, True))
        else:
            h = max(h, 2)
            eff.append((h, h * 100, True))
    if not any(h is not None or k is not None for h, k, _ in eff):
        return None
    limits = [((h or 99) * 60, k or 9999) if h is not None or k is not None else None for h, k, _ in eff]
    split = nights.get("split") if nights.get("split") in ("limit", "even", "first_long") else "limit"
    try:
        import nights as nt
        import osmdb
        return {"hours": hours, "km": km, "split": split,
                "stages": [{"hours": _round(h), "km": _round(k), "own": own} for h, k, own in eff],
                "items": nt.suggest(stages, vehicle, None, None, osmdb.get(), limits=limits, reach=_reach(vehicle), split=split)}
    except Exception as e:   # noqa: BLE001 – Vorschlaege sind Beiwerk: die Route kommt trotzdem
        log.warning("Nachtplatz-Vorschlaege fehlgeschlagen: %s", e)
        return None


def _reach(vehicle):
    """Fuer die Nachtvorschlaege: kommt das Fahrzeug von der Strecke (origin) zum Platz UND wieder weg? Erst eine Matrix fuer
    alle Plaetze (eine Anfrage); was dort nicht geht, per echter Route bestaetigen – die Matrix ist strenger (z. B. bei
    Zufahrten „nur Anlieger“). -> [True|False|None] je Platz (None = Valhalla gab keine klare Antwort)."""
    costing, opts = _rig_costing(vehicle or {}, False)

    def route_ok(a, b):
        req = {"locations": [{"lat": a[0], "lon": a[1], "type": "break"}, {"lat": b[0], "lon": b[1], "type": "break"}],
               "costing": costing, "costing_options": {costing: opts}, "units": "kilometers", "directions_type": "none"}
        r = httpx.post(f"{VALHALLA_URL}/route", json=req, timeout=60)
        if r.status_code == 200:
            return True
        return False if r.status_code == 400 else None

    def fn(origin, places):
        locs = [{"lat": la, "lon": lo} for la, lo in [origin, *places]]
        r = httpx.post(f"{VALHALLA_URL}/sources_to_targets", json={"sources": locs, "targets": locs, "costing": costing,
                       "costing_options": {costing: opts}, "units": "kilometers", "verbose": True}, timeout=60)
        if r.status_code != 200:
            return [None] * len(places)
        m = r.json().get("sources_to_targets") or []
        out = []
        for k, p in enumerate(places, 1):
            try:
                fine = m[0][k].get("distance") is not None and m[k][0].get("distance") is not None
            except (IndexError, AttributeError):
                fine = None
            if fine is False:   # Verdacht: mit echter Route nachpruefen, hin und zurueck
                there = route_ok(origin, p)
                fine = None if there is None else there and route_ok(p, origin)
            out.append(fine)
        return out
    return fn


def _round(v):
    return None if v is None else (int(v) if v == int(v) else v)


def status():
    try:
        r = httpx.get(f"{VALHALLA_URL}/status", timeout=5)
        return {"ok": r.status_code == 200, "area": AREA}
    except httpx.HTTPError:
        return {"ok": False, "area": AREA}


# ---------------------------------------------------------------- Ortssuche (Nominatim, OSM)
# Nutzungsregeln: max. 1 Anfrage/s, eigener User-Agent, Ergebnisse cachen.
_geo_cache, _geo_last = {}, [0.0]
GEO_COUNTRIES = os.environ.get("PLAN_COUNTRIES", "de,at,ch,li,fr,es,ad,it,mc,dk,no,se")
# Ortssuche: ganz Europa finden, das Planungsgebiet nur bevorzugen (viewbox ohne bounded)
GEO_VIEWBOX = os.environ.get("PLAN_VIEWBOX", "-2.0,55.5,17.5,40.5")   # lon1,lat1,lon2,lat2


GEO_QUEUE_S = 2.5


class GeoBusy(Exception):
    pass


def geocode(q):
    import threading
    import time
    q = " ".join(str(q or "").split())[:120]
    if len(q) < 2:
        return []
    key = q.lower()
    if key in _geo_cache:
        return _geo_cache[key]
    lock = globals().setdefault("_geo_lock", threading.Lock())
    # hoechstens kurz anstellen – sonst warten beliebig viele Suchen am Lock und belegen je einen Thread
    # des gemeinsamen Pools (Login, RigNavi-Anmeldung, Planung standen dann sekundenlang)
    if not lock.acquire(timeout=GEO_QUEUE_S):
        raise GeoBusy("Die Ortssuche ist gerade ausgelastet – bitte gleich nochmal.")
    try:
        wait = 1.05 - (time.time() - _geo_last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            r = httpx.get("https://nominatim.openstreetmap.org/search",
                          params={"q": q, "format": "jsonv2", "limit": 8, "viewbox": GEO_VIEWBOX,
                                  "addressdetails": 1, "accept-language": "de"},
                          headers={"User-Agent": "RideAnalyzer-Prototyp/0.7 (+https://rideanalyzer.petrick.top)"},
                          timeout=15)
            r.raise_for_status()
            area = set(GEO_COUNTRIES.split(","))
            res = [{"name": h.get("display_name", ""), "lat": float(h["lat"]), "lon": float(h["lon"]),
                    "in_area": (h.get("address") or {}).get("country_code", "") in area} for h in r.json()]
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.warning("Ortssuche fehlgeschlagen: %s", e)
            raise PlanError("Die Ortssuche ist gerade nicht erreichbar – Punkt bitte auf der Karte setzen.") from e
        finally:
            _geo_last[0] = time.time()
    finally:
        lock.release()
    if len(_geo_cache) > 2000:
        _geo_cache.clear()
    _geo_cache[key] = res
    return res


# ---------------------------------------------------------------- Navi-App (Ferrostar)
# Die App schickt eine Valhalla-Anfrage (format=osrm mit Banner-/Sprachanweisungen). Wir lassen
# nur bekannte Felder durch und setzen Profil, Sprache und Einheiten selbst – das Fahrzeug kommt
# aus den URL-Parametern der App.
NAV_KEYS = {"locations", "format", "banner_instructions", "voice_instructions", "directions_options",
            "alternates", "roundabout_exits", "id", "filters", "linear_references"}


def nav_route(body, vehicle, avoid_motorway=False, avoid_zones=None, avoid=None, prefer=None):
    """-> (status, bytes, costing, lez_note). Mit avoid_zones (nur Rig) wird `exclude_polygons` mitgegeben (seit v0.19.0);
    gibt Valhalla damit keine Route, geht die Antwort ohne Ausschluss zurueck und lez_note sagt es."""
    if not isinstance(body, dict):
        raise PlanError("Ungültige Anfrage.")
    locs = body.get("locations")
    if not isinstance(locs, list) or not 2 <= len(locs) <= MAX_POINTS:
        raise PlanError("Start und Ziel fehlen.")
    for loc in locs:
        if not isinstance(loc, dict) or _num(loc.get("lat"), -90, 90, None) is None or _num(loc.get("lon"), -180, 180, None) is None:
            raise PlanError("Ungültiger Punkt.")
    costing, opts = _rig_costing(vehicle, avoid_motorway, avoid, prefer)
    req = {k: v for k, v in body.items() if k in NAV_KEYS}
    req.update(costing=costing, costing_options={costing: opts}, units="kilometers", language="de-DE")
    if "alternates" in req:
        req["alternates"] = min(int(_num(req["alternates"], 0, 2, 0)), 2)
    excl, lez_note = [], None
    if avoid_zones:   # kein list -> _avoid ignoriert es
        a, b = locs[0], locs[-1]
        excl, lez_note = _avoid(avoid_zones, (float(a["lat"]), float(a["lon"])), (float(b["lat"]), float(b["lon"])))
        if excl:
            req["exclude_polygons"] = excl
    try:
        r = httpx.post(f"{VALHALLA_URL}/route", json=req, timeout=120)
        if excl and r.status_code != 200:
            log.info("Navi-Route ohne Route mit Umweltzonen-Ausschluss, plane ohne")
            del req["exclude_polygons"]
            lez_note = "; ".join(filter(None, [lez_note, "Umfahren nicht möglich"]))
            r = httpx.post(f"{VALHALLA_URL}/route", json=req, timeout=120)
    except httpx.HTTPError as e:
        raise PlanError("Der Routenplaner ist gerade nicht erreichbar.") from e
    content = r.content
    if r.status_code != 200:
        content = _nav_explain(r, req, costing)
    return r.status_code, content, costing, lez_note


def _nav_explain(r, req, costing):
    """Fehlerantwort fuers Navi um `ra_message` ergaenzen (seit v0.26.3): wie im Planer sagen, ob es am Fahrzeug liegt."""
    try:
        data = r.json()
    except ValueError:
        return r.content
    if not isinstance(data, dict):
        return r.content
    if data.get("error_code") in (170, 171, 442, 443):
        msg = ("Keine Route gefunden. Liegt das Ziel an einer Straße im Planungsgebiet "
               f"({AREA})? Sonst das Ziel etwas verschieben.")
        car = {k: v for k, v in req.items() if k not in ("costing_options", "exclude_polygons")}
        car.update(costing="auto", alternates=0)   # Pkw ohne Hoehe/Breite/Gewicht
        try:
            ok = httpx.post(f"{VALHALLA_URL}/route", json=car, timeout=60).status_code == 200
        except httpx.HTTPError:
            ok = False
        if ok:
            msg = ("Keine Route mit eurem Fahrzeug: Für Pkw geht es, die Zufahrt ist laut Karte für euer Fahrzeug "
                   "gesperrt (Durchfahrtsverbot, Gewicht, Länge oder Höhe). Ziel etwas verschieben oder einen "
                   "anderen Platz wählen.")
        data["ra_message"] = msg
    return json.dumps(data).encode()
