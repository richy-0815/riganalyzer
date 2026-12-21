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
    """{"toll": bool, "ferry": bool} aus Anfrage/Tour (Ticket #22, 0.42.0) – alles andere zaehlt als nein."""
    a = avoid if isinstance(avoid, dict) else {}
    return {"toll": a.get("toll") is True, "ferry": a.get("ferry") is True}


def _rig_costing(veh, avoid_motorway, avoid=None):
    """Wie RigCosting.kt in RigNavi (gleiche Werte!). avoid: Maut/Faehren meiden (0.42.0) – nur gesetzt, wenn gewollt,
    sonst gilt Valhallas Standard (0,5)."""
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


def plan(points, app, mode="fast", vehicle=None, name=None, avoid_zones=None, nights=None, avoid=None):
    """points: [{lat, lon, stop?, mode?}] -> dict(gpx, km, minutes, stages, leg_modes, costing, night_hints).
    nights (nur Rig): {"hours": 5, "km": 500, "per_stage": [2, None]} -> Nachtplatz-Vorschlaege fuer zu lange Etappen.
    Abschnitte mit eigener Einstellung (mode je Punkt) werden stueckweise geplant und aneinandergehaengt."""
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

    def ask(locs, costing, opts):
        nonlocal excl, lez_note
        req = {"locations": locs, "costing": costing, "costing_options": {costing: opts},
               "units": "kilometers", "language": "de-DE", "directions_type": "none"}
        if excl:
            req["exclude_polygons"] = excl
        try:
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
    return {"gpx": gpx, "km": round(s["length"], 1), "minutes": round(s["time"] / 60), "costing": costing,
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


def _gpx_shape(gpx):
    import re
    return [(float(la), float(lo)) for la, lo in re.findall(r'<trkpt lat="([-\d.]+)" lon="([-\d.]+)"', gpx)]


VIA_MAX = 3               # hoechstens so viele Zwischenpunkte, um eine Variante nachzubauen
VIA_OK_KM = 1.0           # nachgebaute Strecke weicht nirgends weiter ab -> passt
REF_KM = 30               # „über A 2“: so viele km auf der Autobahn, die die Planung kaum nutzt
OVERLAP_MIN = 0.3         # „Anderer Rückweg“ erst, wenn die Planung so viel schon Gefahrenes nutzt …
OVERLAP_GAIN = 0.2        # … und die Variante deutlich weniger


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


def _ask(locs, costing, opts, excl, alternates=0):
    """Eine Valhalla-Anfrage -> [{km, minutes, shape, refs}] (Hauptroute zuerst, dann Alternativen) oder []."""
    req = {"locations": locs, "costing": costing, "costing_options": {costing: opts}, "units": "kilometers",
           "language": "de-DE", "directions_type": "maneuvers"}
    if alternates:
        req["alternates"] = alternates
    if excl:
        req["exclude_polygons"] = excl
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


def _rebuild(cand, sub, costing, opts, excl):
    """Variante mit Zwischenpunkten nachbauen, damit sie beim Speichern und in RigNavi bleibt: Punkt an der Stelle
    groesster Abweichung setzen, neu planen, pruefen – hoechstens VIA_MAX Punkte. -> (order, km, minutes, shape) oder None.
    order: die Punkte zwischen Anfang und Ende des Abschnitts in Fahrreihenfolge – {"keep": k} = k-ter bisheriger
    Punkt im Abschnitt, sonst ein neuer Zwischenpunkt {lat, lon, heading}."""
    shape = cand["shape"]
    inner = [(_num(p.get("lat"), -90, 90, 0), _num(p.get("lon"), -180, 180, 0)) for p in sub[1:-1]]
    vias, got = [], None
    for _ in range(VIA_MAX + 1):
        pts = [sub[0], *sorted([{"lat": la, "lon": lo, "heading": hd, "_at": at} for la, lo, hd, at in vias]
                               + [{**p, "_at": _pos(shape, q), "_keep": k} for k, (p, q) in enumerate(zip(sub[1:-1], inner), 1)],
                               key=lambda x: x["_at"]), sub[-1]]
        res = _ask(_locs(pts, list(range(len(pts)))), costing, opts, excl)
        if not res:
            return None
        got = res[0]
        miss = _via_for(shape, got["shape"])
        if miss[3] <= VIA_OK_KM and abs(got["km"] - cand["km"]) <= max(1.0, cand["km"] * 0.02):
            order = [{"keep": p["_keep"]} if "_keep" in p else {"lat": round(p["lat"], 6), "lon": round(p["lon"], 6), "heading": p["heading"]}
                     for p in pts[1:-1]]
            return order, got["km"], got["minutes"], got["shape"]
        if len(vias) == VIA_MAX:
            return None
        la, lo, hd, _ = miss
        vias.append((la, lo, hd, _pos(shape, (la, lo))))
    return None


def _pos(shape, p):
    """Lage eines Punkts auf einer Strecke als Anteil 0..1 (naechster Stuetzpunkt)."""
    s = _thin(shape, 600)
    k = min(range(len(s)), key=lambda i: _hav(s[i], p))
    return k / max(1, len(s) - 1)


def _tags(vs, vehicle=None, other=None):
    """Schilder fuer die gefundenen Strecken: Schnellste/Kürzeste (bei Gleichstand alle), dazu mit Spritschaetzung
    (sprit.py, seit 0.68.0) Spritsparend/Ausgewogen und – wenn es schon gefahrene Strecke gibt (other = Rest der
    Reise) – „Anderer Rückweg“ fuer die Variante mit der geringsten Ueberschneidung."""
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
        main, best = vs[0], min(vs[1:], key=lambda v: v["overlap"], default=None)
        if best and main["overlap"] >= OVERLAP_MIN and best["overlap"] <= main["overlap"] - OVERLAP_GAIN:
            best["tags"].append("Anderer Rückweg")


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
    # „Anderer Rückweg“: was faehrt die Reise sonst noch? Die Teile davor und danach selbst planen (nicht „alles ausser
    # in der Naehe dieses Abschnitts“ – faehrt der Rueckweg den Hinweg zurueck, fiele der Hinweg sonst mit weg)
    parts = [pts[:a + 1], pts[b:]] if rest else []
    f_rest = [pool.submit(plan, [dict(p) for p in part], "rig", mode, vehicle, None, avoid_zones, None, avoid)
              for part in parts if len(part) >= 2]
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
        o = f_other.result()
        o_shape = _gpx_shape(o["gpx"]) if o else []

        def same_as_other(c):   # „kuerzeste“ ist oft genau „ohne Autobahn“ – die gibt es schon, ohne teuren Nachbau
            return o and abs(c["km"] - o["km"]) <= max(0.5, o["km"] * 0.01) and _deviation(c["shape"], o_shape) < VARIANT_MIN_KM
        cands = [(cid, c) for cid, c in cands if not known(c["shape"], c["km"], c["minutes"]) and not same_as_other(c)]
        built = list(pool.map(lambda x: _rebuild(x[1], sub, costing, opts, excl), cands))
    for (cid, c), rb in zip(cands, built):
        if not rb:
            log.info("Variante %s liess sich nicht nachbauen", cid)
            continue
        order, km, minutes, shape = rb
        if all("keep" in x for x in order) or known(shape, km, minutes):
            continue
        label = _label(c, base) or "Andere Strecke"
        n = sum(1 for v in out if v["label"].split(" (")[0] == label)
        out.append({"id": cid, "label": f"{label} ({n + 1})" if n else label, "km": km, "minutes": minutes, "shape": shape,
                    "apply": {"section": [a, b], "order": order}, "tags": []})
    if o and not known(o_shape, o["km"], o["minutes"]):
        out.append({"id": other, "label": "Ohne Autobahn" if other == "noway" else "Mit Autobahn", "km": o["km"],
                    "minutes": o["minutes"], "shape": _gpx_shape(o["gpx"]), "apply": {"section": [a, b], "mode": other}, "tags": []})
    other = []
    for f in f_rest:
        try:
            other += _gpx_shape(f.result()["gpx"])
        except PlanError:
            pass
    _tags(out, vehicle, other)
    return out


def _name(p, i):
    return (p.get("name") or f"Punkt {i + 1}").split(",")[0]


def variants(points, vehicle=None, mode="fast", avoid_zones=None, avoid=None, section=None):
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
    secs = sections(pts)
    names = [{"from": _name(pts[a], a), "to": _name(pts[b], b)} for a, b in secs]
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
        _tags(out, vehicle)
    for v in out:
        v["coords"] = [[round(la, 5), round(lo, 5)] for la, lo in _thin(v.pop("shape"), VARIANT_SHAPE)]
    return {"variants": out, "sections": info, "section": section}


def stay_min(v):
    """Aufenthalt in Minuten (0.47.0, Ticket #2): ganze Minuten, hoechstens 24 h; Unsinn (auch True/False) -> 0."""
    if isinstance(v, bool):
        return 0
    m = _num(v, 0, 1440, None)
    return int(round(m)) if m and m == m else 0


def night_hints(stages, vehicle, nights):
    """Tageslimit {"hours", "km", "per_stage"} -> Nachtplatz-Vorschlaege (nights.suggest) oder None (aus / Fehler).
    per_stage: je Etappe eigene Stunden (km = h × 100), 0 = aus, None = globaler Wert."""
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
    try:
        import nights as nt
        import osmdb
        return {"hours": hours, "km": km,
                "stages": [{"hours": _round(h), "km": _round(k), "own": own} for h, k, own in eff],
                "items": nt.suggest(stages, vehicle, None, None, osmdb.get(), limits=limits, reach=_reach(vehicle))}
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


def nav_route(body, vehicle, avoid_motorway=False, avoid_zones=None, avoid=None):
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
    costing, opts = _rig_costing(vehicle, avoid_motorway, avoid)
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
