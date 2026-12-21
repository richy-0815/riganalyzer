"""Pass-Wintersperren auf der Route (RigAnalyzer, seit 0.58.0, Ticket #53).

Zwei Quellen:
- passsperren.json: von Hand gepflegte Pässe mit dem üblichen Öffnungszeitraum (schwankt je Jahr um Wochen).
  Erkennung wie bei der Sondermaut ueber einen Punkt – zusaetzlich muss die Route dort hoch genug kommen,
  damit der Tunnel unter dem Pass (Gotthard, Grosser St. Bernhard, San Bernardino) nicht zaehlt.
- OpenStreetMap: Zeitsperren an Strassen wie ``motor_vehicle:conditional=no @ (Nov 1-May 31)``.
  ``seasonal_ranges`` liest daraus die Zeitraeume; rig.way_items meldet sie als Beschraenkung „seasonal“.

Das Urteil zum Reisedatum faellt im Browser (passsperre.js), weil das Datum dort im Fahrplan steht.
"""

import json
import math
import os
import re

import numpy as np

_FILE = os.path.join(os.path.dirname(__file__), "passsperren.json")
_GAP_M = 5000          # zwei Ueberfahrten, wenn dazwischen mehr als 5 km Route liegen
_ELE_SLACK = 200       # Route muss am Punkt mindestens Passhoehe minus so viel erreichen
_R_DEFAULT = 400
_rules = None

MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
_DAYS_IN = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
CONDITIONAL_KEYS = ("motor_vehicle:conditional", "vehicle:conditional", "access:conditional", "motorcar:conditional")
_RANGE = re.compile(r"\b([a-z]{3})\w*\.?\s*(\d{1,2})?\s*-\s*([a-z]{3})\w*\.?\s*(\d{1,2})?\b")


def rules():
    """Tabelle (passsperren.json), einmal geladen."""
    global _rules
    if _rules is None:
        with open(_FILE, encoding="utf-8") as f:
            _rules = json.load(f)
    return _rules


def _hit(p):
    """Treffer-Daten fuer den Browser (die Tabelle steht nicht im Browser – so bleiben alte Ergebnisse lesbar)."""
    st = rules().get("status", {})
    return {"id": p["id"], "name": p["name"], "cc": p["cc"], "ele": p["ele"], "open": list(p["offen"]),
            "status": p.get("status") or st.get(p["cc"]), "margin": rules().get("rand_tage", 21)}


def detect(plat, plon, S, ele_at, way_tags):
    """-> [{id, name, cc, ele, open, status, margin, km, lat, lon}] je Ueberfahrt, nach km sortiert.

    ele_at(i) -> Hoehe der Route am Punkt i (m) oder None (kein Hoehenmodell);
    way_tags(i) -> Tags des Wegs am Punkt i oder None. Ohne Hoehe zaehlt ein Tunnel am Punkt nicht."""
    hits = []
    for p in rules()["paesse"]:
        lat, lon = p["pt"]
        r = p.get("r", _R_DEFAULT)
        dy = (plat - lat) * 111320.0
        dx = (plon - lon) * 111320.0 * math.cos(math.radians(lat))
        d2 = dx * dx + dy * dy
        near = np.nonzero(d2 <= r * r)[0]
        if not len(near):
            continue
        # Ueberfahrten trennen, je Ueberfahrt der naechste Punkt
        groups, cur = [], [int(near[0])]
        for i in near[1:]:
            i = int(i)
            if S[i] - S[cur[-1]] > _GAP_M:
                groups.append(cur)
                cur = []
            cur.append(i)
        groups.append(cur)
        for g in groups:
            if not _high_enough(p, g, ele_at, way_tags):
                continue
            best = min(g, key=lambda i: d2[i])
            hits.append({**_hit(p), "km": round(float(S[best]) / 1000, 1),
                         "lat": round(float(plat[best]), 5), "lon": round(float(plon[best]), 5)})
    return sorted(hits, key=lambda h: h["km"])


def _high_enough(p, idx, ele_at, way_tags):
    eles = [e for e in (ele_at(i) for i in idx) if e is not None]
    if eles:
        return max(eles) >= p["ele"] - _ELE_SLACK
    # ohne Hoehenmodell: nur wenn die Route nicht durchgehend im Tunnel liegt
    tags = [way_tags(i) for i in idx]
    known = [t for t in tags if t is not None]
    return not known or any(t.get("tunnel") in (None, "no") for t in known)


# --------------------------------------------------------------------------- OSM-Zeitsperren

def _mmdd(month, day, end):
    m = MONTHS[month]
    d = int(day) if day else (_DAYS_IN[m - 1] if end else 1)
    return f"{m:02d}-{min(max(d, 1), _DAYS_IN[m - 1]):02d}"


def seasonal_ranges(value):
    """``no @ (Nov 1-May 31)`` -> [("11-01", "05-31")]. Nur Sperren (no/private), nur Monatsbereiche.

    Mehrere Bedingungen (``;``) und Bereiche (``,``) werden alle gelesen; Uhrzeiten, Wochentage und
    Bedingungen wie ``snow`` bleiben aussen vor (die meldet die Karte nicht als Datum)."""
    out = []
    if not value:
        return out
    for part in str(value).split(";"):
        if "@" not in part:
            continue
        what, cond = part.split("@", 1)
        if what.strip().lower() not in ("no", "private"):
            continue
        for m in _RANGE.finditer(cond.lower()):
            a, da, b, db = m.groups()
            if a in MONTHS and b in MONTHS:
                out.append((_mmdd(a, da, False), _mmdd(b, db, True)))
    return out


def seasonal_items(tg):
    """Zeitsperren eines Wegs -> [(kind, value, raw, label)] wie rig.way_items; value = „MM-TT..MM-TT“."""
    for key in CONDITIONAL_KEYS:
        rs = seasonal_ranges(tg.get(key))
        if rs:
            return [("seasonal", ",".join(f"{a}..{b}" for a, b in rs), f"{key}={tg[key]}", "Zeitweise gesperrt (laut Karte)")]
    return []
