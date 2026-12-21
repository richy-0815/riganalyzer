"""Spritschaetzung fuer Routen-Varianten (RigAnalyzer, seit 0.68.0, Ticket #85 Stufe 2) – rein gerechnet, ohne KI.

Physik, grob: Rollwiderstand + Luftwiderstand (Stirnflaeche aus Hoehe x Breite, waechst mit dem Quadrat des
Tempos) je km, dazu die Hubarbeit fuer die Hoehenmeter bergauf; langsame Strecken (Ortsdurchfahrten, Ampeln) kosten
zusaetzlich, und je Stunde Fahrt kommt ein Grundbedarf des Motors dazu (BASIS_KW). Absolut stimmt die Zahl ueber den
Verbrauch im Fahrzeugprofil: eine gewoehnliche Strecke (REF_KMH, REF_UP_PER_KM) ergibt genau ihn. Die Unterschiede
zwischen zwei Strecken kommen also nur aus Tempo und Hoehenmetern – deshalb immer „geschaetzt“ und Schilder erst ab
UNSICHER Abstand.
"""

import math

G, RHO = 9.81, 1.2
CRR = 0.011            # Rollwiderstand Reisemobil/Gespann
CD = 0.6               # Kastenaufbau
A_FAKTOR = 0.85        # Stirnflaeche ~ Hoehe x Breite x A_FAKTOR (Ecken, Bodenfreiheit)
REF_KMH = 85           # „gewoehnliche Strecke“, auf die der Profilverbrauch passt
REF_UP_PER_KM = 8.0    # m bergauf je km auf dieser Strecke
BASIS_KW = 9           # Motor laeuft: Reibung, Nebenaggregate, schlechter Wirkungsgrad bei wenig Last – je Stunde Fahrt
STOP_GO_KMH = 50       # darunter (Schnitt) Zuschlag fuer Anfahren/Ortsdurchfahrten
STOP_GO_MAX = 0.5      # hoechstens +50 %
UNSICHER = 0.06        # so ungenau ist die Schaetzung mindestens -> „Spritsparend“ erst ab diesem Abstand
MIN_LITER = 1.0        # und mindestens so viele Liter weniger
ZEITWERT = 0.25        # €/min wie im Tankplan (15 €/h) – fuer „Ausgewogen“


def _num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return default if v != v else min(max(v, lo), hi)


def _per_km(kmh, veh):
    """Energie je km (J) fuer Rollen + Luft bei kmh."""
    m = _num(veh.get("weight"), 1, 40, 3.5) * 1000
    a = _num(veh.get("height"), 1.5, 5, 2.9) * _num(veh.get("width"), 1, 4, 2.3) * A_FAKTOR
    v = kmh / 3.6
    return 1000 * (m * G * CRR + 0.5 * RHO * CD * a * v * v)


def _energy(km, kmh, up_m, veh):
    m = _num(veh.get("weight"), 1, 40, 3.5) * 1000
    stop_go = 1 + STOP_GO_MAX * max(0.0, (STOP_GO_KMH - kmh) / STOP_GO_KMH)
    basis = BASIS_KW * 1000 * km / kmh * 3600
    return (km * _per_km(kmh, veh) + m * G * up_m) * stop_go + basis


def liters(km, minutes, up_m, veh):
    """Geschaetzter Verbrauch (l) fuer km Strecke in minutes Fahrzeit mit up_m Hoehenmetern bergauf."""
    if not km or km <= 0:
        return 0.0
    kmh = min(km / max(minutes, 1) * 60, _num(veh.get("vmax"), 40, 130, 100))
    cons = _num(veh.get("cons"), 3, 50, 11.5)
    ref = _energy(100, REF_KMH, 100 * REF_UP_PER_KM, veh)
    return cons * _energy(km, kmh, up_m, veh) / ref


def euro(liter, veh):
    return liter * _num(veh.get("price"), 0.5, 5, 1.85)


def ascent(shape, step_km=0.25):
    """Hoehenmeter bergauf entlang einer Strecke [(lat, lon)] aus dem Hoehenmodell (dem.py); geglaettet gegen Rauschen.
    Ohne Hoehendaten (Meer, Kachel fehlt) -> 0 fuer diese Stuecke."""
    return ascents([shape], step_km)[0]


def ascents(shapes, step_km=0.25):
    """Wie ascent, fuer mehrere Strecken in EINER Abfrage: dem.py haelt nur wenige Kacheln (je ~50 MB) im Speicher –
    einzeln abgefragt las jede Variante dieselben Kacheln neu von der Platte (je Strecke ~2,5 s auf dem Server)."""
    import dem
    import numpy as np
    pts = [_resample(s, step_km) for s in shapes]
    flat = [p for ps in pts for p in ps]
    if not flat:
        return [0.0 for _ in shapes]
    h_all = np.asarray(dem.sample([p[0] for p in flat], [p[1] for p in flat]), float)
    out, k0 = [], 0
    for ps in pts:
        h, k0 = h_all[k0:k0 + len(ps)], k0 + len(ps)
        if len(ps) < 3:
            out.append(0.0)
            continue
        if len(h) > 5:
            h = np.convolve(h, np.ones(5) / 5, mode="valid")
        d = np.diff(h)
        out.append(float(d[d > 0].sum()))
    return out


def _hav(a, b):
    dla, dlo = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    x = math.sin(dla / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlo / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(x)))


def _resample(shape, step_km):
    """Punkte im festen Abstand – sonst zaehlen dichte Stuecke (Kurven) mehr als gerade."""
    if len(shape) < 2:
        return list(shape)
    out, rest = [shape[0]], 0.0
    for a, b in zip(shape, shape[1:]):
        d = _hav(a, b)
        t = step_km - rest
        while d > 0 and t <= d:
            f = t / d
            out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
            t += step_km
        rest = (rest + d) % step_km if d else rest
    out.append(shape[-1])
    return out


def tags(variants):
    """Schilder „Spritsparend“ (deutlich weniger als ALLE anderen, s. UNSICHER) und „Ausgewogen“ (Sprit + Zeit in €)
    an Varianten mit l/eur/minutes. Gleichstand bei Ausgewogen: alle mit dem kleinsten Wert."""
    with_l = [v for v in variants if v.get("liters") is not None]
    if len(with_l) < 2:
        return
    best = min(with_l, key=lambda v: v["liters"])
    rest = [v["liters"] for v in with_l if v is not best]
    if all(best["liters"] <= r * (1 - UNSICHER) and r - best["liters"] >= MIN_LITER for r in rest):
        best["tags"].append("Spritsparend")
    cost = {id(v): v["eur"] + v["minutes"] * ZEITWERT for v in with_l}
    low = min(cost.values())
    for v in with_l:
        if cost[id(v)] <= low + 0.5:
            v["tags"].append("Ausgewogen")


def _near_mask(pts, ref, near_km):
    """je Punkt aus pts: liegt er hoechstens near_km neben einem Punkt aus ref? (aequirektangular, in Bloecken)"""
    import numpy as np
    a, b = np.radians(np.asarray(pts, float)), np.radians(np.asarray(ref, float))
    near = np.zeros(len(a), bool)
    for k in range(0, len(a), 400):
        la, lo = a[k:k + 400, 0:1], a[k:k + 400, 1:2]
        x = (b[:, 1][None, :] - lo) * np.cos((b[:, 0][None, :] + la) / 2)
        y = b[:, 0][None, :] - la
        near[k:k + 400] = (np.sqrt(x * x + y * y) * 6371).min(axis=1) <= near_km
    return near


def overlap(shape, other, near_km=0.3):
    """Anteil (0..1) einer Strecke, der hoechstens near_km neben einer anderen liegt – „wie viel davon faehrt man
    schon auf dem Hinweg“."""
    a, b = _resample(shape, 0.5), _resample(other, 0.5)
    if len(a) < 2 or len(b) < 2:
        return 0.0
    return float(_near_mask(a, b, near_km).mean())
