"""Tourenkatalog (#97): Daten, Kennzahlen, Nachtlauf und die öffentlichen Seiten."""
import datetime
import json
import os
import re
import subprocess

import pytest

import main
import rig
import touren

RIG = "https://riganalyzer.petrick.top"
RIDE = "https://rideanalyzer.petrick.top"
APP = os.path.dirname(main.__file__)


@pytest.fixture
def client(data_dir):
    from fastapi.testclient import TestClient
    return lambda host=RIG: TestClient(main.app, base_url=host)


@pytest.fixture
def stand(tmp_path, monkeypatch):
    monkeypatch.setattr(touren, "DATA", str(tmp_path / "touren"))
    monkeypatch.setattr(touren, "_cache", {})
    return tmp_path


# ---------------------------------------------------------------- Daten
def test_katalog_vollstaendig():
    ts = touren.alle()
    assert 15 <= len(ts) <= 25
    assert len({t["slug"] for t in ts}) == len(ts)
    for t in ts:
        assert re.fullmatch(r"[a-z0-9-]{3,60}", t["slug"])
        assert set(t["arten"]) <= set(touren.ARTEN) and t["arten"]
        assert 1 <= t["saison"][0] <= t["saison"][1] <= 12
        assert 3 <= len(t["punkte"]) <= 24, t["slug"]   # Platz fuer „Ab meinem Ort“
        # Start und Ziel haben keine Nacht: der Planer kennt dort keine
        assert not t["punkte"][0].get("naechte") and not t["punkte"][-1].get("naechte"), t["slug"]
        assert touren.naechte(t) >= 1 and t["kurz"] and len(t["text"]) >= 2


def test_mitgelieferter_stand_passt_zu_den_touren(stand):
    """Punkte geaendert -> touren_stand.json neu rechnen (python -m touren --seed), sonst fehlen Zahlen nach dem Ausrollen."""
    for t in touren.alle():
        k = touren.kennzahlen(t)
        assert k, f"{t['slug']}: kein gueltiger Stand"
        assert k["sperren"] == [], f"{t['slug']}: {k['sperren']} – Punkt verlegen"
        assert k["naechte"] == touren.naechte(t) and k["tage"] == k["naechte"] + 1
        assert sum(e["naechte"] for e in k["etappen"]) == k["naechte"]
        assert 100 < k["km"] < 1500 and len(k["linie"]) > 50
        assert all(e["h"] < 5 for e in k["etappen"]), t["slug"]   # gemuetliche Tagesetappen
        assert k["gespann"]["urteil"] in touren.URTEIL


def test_womo_ist_das_standardprofil():
    with open(os.path.join(APP, "static-rig", "rig.js"), encoding="utf-8") as f:
        src = f.read()
    d = src[src.index("const DEFAULTS = {"):]
    for k in ("height", "width", "length", "weight", "axle", "vmax"):
        assert float(re.search(rf"\b{k}: ([\d.]+)", d).group(1)) == touren.WOMO[k], k


# ---------------------------------------------------------------- Kennzahlen
def _r(**kw):
    return {"stats": {"km": 10}, "segments": [{"km0": 0, "km1": 10, "rv": 50, "c": [[45, 10], [45.1, 10.1]]}],
            "rig": {"restrictions": [], "hairpins": [], "steep": [], "profile": [[0, 100, 0], [5, 900, 0]], "ascent": 800,
                    "countries": [{"cc": "IT", "name": "Italien", "km": 10, "motorway_km": 0, "toll_km": 0}], "passes": [], "special": [], **kw}}


def _x(kind, value=None, length=100):
    return {"kind": kind, "value": value, "len": length}


@pytest.mark.parametrize("kw,urteil", [
    ({}, "ja"),
    ({"restrictions": [_x("length", 10)]}, "nein"),
    ({"restrictions": [_x("caravan")]}, "nein"),
    ({"restrictions": [_x("weight", 3.5)]}, "ja"),            # Schild gilt je Fahrzeug
    ({"restrictions": [_x("motorhome")]}, "ja"),              # trifft das Womo, nicht den Wohnwagen
    ({"restrictions": [_x("singlelane", None, 6000)]}, "bedingt"),
    ({"restrictions": [_x("roadwidth", 3.0)]}, "bedingt"),    # eng, aber kein Verbot
    ({"hairpins": [{"r": 9, "cls": "kehre"}]}, "bedingt"),
    ({"hairpins": [{"r": 9, "cls": "eng"}]}, "ja"),           # Abbiegen im Ort ist keine Kehre
    ({"hairpins": [{"r": 15, "cls": "kehre"}] * 20}, "bedingt"),
    ({"steep": [{"len": 1200, "max": 14, "avg": 11.2}]}, "bedingt"),
    ({"steep": [{"len": 600, "max": 27.4, "avg": 19.7}]}, "ja"),   # Sprung im Hoehenmodell
])
def test_gespann(kw, urteil):
    assert touren.gespann([_r(**kw)])["urteil"] == urteil


def test_sperren_fuer_das_womo():
    assert touren.sperren([_r(restrictions=[_x("height", 2.7), _x("height", 2.5), _x("motorhome")])], touren.WOMO) == [
        "ein Abschnitt ist für Wohnmobile gesperrt", "Durchfahrt nur 2,5 m hoch"]
    assert touren.zu_schmal([_r(restrictions=[_x("roadwidth", 3.0)])], touren.WOMO) == []
    assert touren.zu_schmal([_r(restrictions=[_x("roadwidth", 2.9)])], touren.WOMO) == ["Straße stellenweise nur 2,9 m breit"]


def test_zusammenfassen():
    t = {"punkte": [{"name": "A"}, {"name": "x"}, {"name": "B", "naechte": 2}, {"name": "C"}]}
    k = touren.zusammenfassen(t, {"has_ferry": True}, [_r(), _r()])
    assert [(e["von"], e["nach"], e["naechte"], e["h"]) for e in k["etappen"]] == [("A", "B", 2, 0.2), ("B", "C", 0, 0.2)]
    assert (k["km"], k["tage"], k["hoechster"], k["hm"], k["faehre"]) == (20, 3, 900, 1600, True)
    assert k["laender"][0]["km"] == 20 and k["laender"][0]["days"] == 2


# ---------------------------------------------------------------- Stand und Nachtlauf
def _voll(t, **kw):
    return {**touren._seed()[t["slug"]], "punkte_key": touren.punkte_key(t), "stand_key": touren.stand_key(), "t": 2e9, **kw}


def test_nachtrechnung_geht_vor_und_veraltete_punkte_zaehlen_nicht(stand):
    t = touren.alle()[0]
    touren.speichern(t, _voll(t, km=777))
    assert touren.kennzahlen(t)["km"] == 777
    touren.speichern(t, _voll(t, km=888, punkte_key="alt"))
    os.utime(touren._file(t["slug"]), (1, 1))   # neue Aenderungszeit -> neu lesen
    assert touren.kennzahlen(t)["km"] != 888    # dann lieber der Anfangsstand


def test_kaputte_datei_ist_kein_absturz(stand):
    t = touren.alle()[0]
    os.makedirs(touren.DATA)
    with open(touren._file(t["slug"]), "w", encoding="utf-8") as f:
        f.write("{kaputt")
    assert touren.kennzahlen(t)["punkte_key"] == touren.punkte_key(t)


def test_faellig(stand):
    t = touren.alle()[0]
    touren.speichern(t, _voll(t))
    assert not touren.faellig(t, jetzt=2e9 + 86400)
    assert touren.faellig(t, jetzt=2e9 + 31 * 86400)
    touren.speichern(t, _voll(t, stand_key="anders"))
    os.utime(touren._file(t["slug"]), (1, 1))
    assert touren.faellig(t, jetzt=2e9)


def test_nacht_rechnet_nur_nachts_und_nur_im_leerlauf(stand, monkeypatch):
    monkeypatch.setattr(touren, "faellig", lambda t: t["slug"] != touren.alle()[0]["slug"])
    uhr = [datetime.datetime(2026, 12, 25, 3, 10)]
    done, waits, busy = [], [], [True, True]

    def pause(s):
        waits.append(s)
        uhr[0] += datetime.timedelta(seconds=s)

    def starten(slug):
        done.append(slug)
        uhr[0] += datetime.timedelta(minutes=50)
        if len(done) == 2:
            raise subprocess.CalledProcessError(1, "x")   # ein Fehler haelt die uebrigen nicht auf
    n = touren.nacht(lambda: not (busy and busy.pop()), lambda: uhr[0], starten, pause)
    assert waits == [60, 60]
    assert done == [t["slug"] for t in touren.alle()[1:5]] and n == 3   # 6 Uhr: Schluss
    assert touren.nacht(jetzt=lambda: datetime.datetime(2026, 12, 25, 12), starten=done.append) == 0


# ---------------------------------------------------------------- Seiten
def test_katalog_ohne_anmeldung(client, stand):
    r = client().get("/touren", follow_redirects=False)
    assert r.status_code == 200
    for t in touren.alle():
        assert f'href="/touren/{t["slug"]}"' in r.text
    assert '<meta name="description"' in r.text and f'<link rel="canonical" href="{RIG}/touren">' in r.text
    assert "/logout" not in r.text and 'href="/faq.html"' not in r.text and "usermenu.js" not in r.text
    assert "noindex" not in r.headers.get("x-robots-tag", "")
    data = json.loads(re.search(r'id="tk-data">(.*?)</script>', r.text).group(1))
    assert len(data["touren"]) == len(touren.alle()) and all(d["etappen"] for d in data["touren"])


def test_jede_tourseite_hat_eigenen_titel(client, stand):
    c, titel = client(), set()
    for t in touren.alle():
        r = c.get(f"/touren/{t['slug']}", follow_redirects=False)
        assert r.status_code == 200
        titel.add(re.search("<title>(.*?)</title>", r.text).group(1))
        assert f'href="/?katalog={t["slug"]}"' in r.text and f'{RIG}/touren/{t["slug"]}"' in r.text
        assert len(re.search('name="description" content="(.*?)"', r.text).group(1)) <= 200, t["slug"]
    assert len(titel) == len(touren.alle())
    assert c.get("/touren/gibt-es-nicht").status_code == 404


def test_seite_ohne_kennzahlen(client, stand, monkeypatch):
    monkeypatch.setattr(touren, "kennzahlen", lambda t: None)
    c = client()
    assert c.get("/touren").status_code == 200
    assert "in der nächsten Nacht" in c.get("/touren/schwarzwald").text
    assert c.get("/sitemap.xml").status_code == 200


def test_skripte_der_seiten_ohne_anmeldung(client, stand):
    """Alles, was die oeffentliche Seite laedt, muss ohne Login kommen – sonst laedt der Browser die Login-Seite als Skript."""
    c = client()
    urls = set(re.findall(r'(?:src|href)="(/static[^"]+)"', c.get("/touren").text + c.get("/touren/schwarzwald").text))
    assert any("leaflet.js" in u for u in urls) and any("touren.css" in u for u in urls)
    for u in urls:
        assert c.get(u, follow_redirects=False).status_code == 200, u


def test_rest_bleibt_geschuetzt(client, stand):
    c = client()
    for p in ("/releases.html", "/static-rig/rig.js", "/tourenX", "/admin"):
        assert c.get(p, follow_redirects=False).status_code == 303, p
    assert c.get("/api/touren/schwarzwald").status_code == 401
    ride = client(RIDE)
    assert ride.get("/touren", follow_redirects=False).status_code == 303
    assert ride.get("/robots.txt", follow_redirects=False).status_code == 303


def test_login_umweg_behaelt_die_tour(client, stand):
    r = client().get("/?katalog=schwarzwald&ab=Gie%C3%9Fen", follow_redirects=False)
    assert r.headers["location"] == "/login?next=/%3Fkatalog%3Dschwarzwald%26ab%3DGie%25C3%259Fen"


def test_sitemap_und_qa(client, stand, monkeypatch):
    c = client()
    sm = c.get("/sitemap.xml").text
    for t in touren.alle():
        assert re.search(rf"<loc>{re.escape(RIG)}/touren/{t['slug']}</loc><lastmod>\d{{4}}-\d\d-\d\d</lastmod>", sm), t["slug"]
    monkeypatch.setattr(main, "STAGE", "qa")
    assert c.get("/touren").headers["x-robots-tag"] == "noindex"


def test_besucher_finden_den_katalog(client, stand):
    """Von der Hauptseite und vom Projekt aus verlinkt; Hell/Dunkel folgt wie dort dem Geraet."""
    c = client()
    for p in ("/", "/faq", "/info.html"):
        assert 'href="/touren"' in c.get(p).text, p
    assert "data-theme-auto" in c.get("/touren").text


# ---------------------------------------------------------------- Zugangsregel (Fund beim Rechnen der Touren)
@pytest.mark.parametrize("tags,kinds", [
    ({"access": "no", "motor_vehicle": "yes"}, []),                     # Schnellstrasse nur fuer Kfz (MeBo, D 430)
    ({"access": "no", "motor_vehicle": "designated"}, []),
    ({"access": "no"}, ["closed"]),
    ({"motor_vehicle": "yes", "motorcar": "no"}, ["closed"]),
    ({"vehicle": "no", "motor_vehicle": "destination"}, ["destination"]),
    ({"access": "yes", "motor_vehicle": "private"}, ["closed"]),
])
def test_genauere_angabe_gewinnt(tags, kinds):
    assert [k for k, *_ in rig.way_items({"highway": "trunk", **tags}) if k in ("closed", "destination")] == kinds
