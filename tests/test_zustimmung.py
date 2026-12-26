"""Zustimmung zu den Nutzungsbedingungen fuer bestehende Logins (0.89.4) und Ziel nach dem Abmelden."""
import base64
import json
import re

import pytest
from fastapi.testclient import TestClient

import auth
import main
import rechtliches
import zustimmung

RIDE, RIG = "https://rideanalyzer.petrick.top", "https://riganalyzer.petrick.top"
HTML = {"accept": "text/html,application/xhtml+xml", "user-agent": "Mozilla/5.0"}


@pytest.fixture
def login(data_dir, monkeypatch):
    h = auth.hash_pw("geheim12345")
    users = {"alt": {"hash": h, "apps": ["ride", "rig"], "mail": "alt@x.de"},
             "frueher": {"hash": h, "apps": ["ride", "rig"], "terms": "2020-01-01"},
             "neu": {"hash": h, "apps": ["ride", "rig"], "terms": rechtliches.NUTZUNG_STAND},
             "bofh": {"hash": h, "apps": ["ride", "rig"], "admin": True}}
    (data_dir / "users.json").write_text(json.dumps({"users": users}))
    monkeypatch.setattr(auth, "USERS_FILE", str(data_dir / "users.json"))
    monkeypatch.setattr(auth, "KEY_FILE", str(data_dir / "session.key"))
    auth._users["mtime"] = None
    auth._fails.clear()

    def make(user, host=RIG):
        c = TestClient(main.app, base_url=host, headers=HTML, follow_redirects=False)
        assert c.post("/login", data={"user": user, "password": "geheim12345"}, headers={"origin": host}).status_code == 303
        return c
    return make


def _token(c):
    return re.search(r'name="token" value="([0-9a-f]+)"', c.get("/zustimmung").text).group(1)


@pytest.mark.parametrize("host", [RIDE, RIG])
def test_einmal_zustimmen(login, host):
    c = login("alt", host)
    r = c.get("/?tour=abc&x=1")
    assert r.status_code == 303 and r.headers["location"].startswith("/zustimmung?next=/")
    page = c.get(r.headers["location"])
    box = page.text[page.text.index('name="terms"'):page.text.index("</label>", page.text.index('name="terms"'))]
    assert page.status_code == 200 and "required" in box and "checked" not in box and 'href="/nutzungsbedingungen"' in box
    assert 'value="/?tour=abc&amp;x=1"' in page.text and "hat jetzt Nutzungsbedingungen" in page.text
    # so schickt es der Browser hinter dem Proxy (Referrer-Policy no-referrer)
    r = c.post("/zustimmung", data={"terms": "1", "token": _token(c), "next": "/?tour=abc&x=1"}, headers={"origin": "null"})
    assert r.status_code == 303 and r.headers["location"] == "/?tour=abc&x=1"
    u = auth.read_disk()["alt"]
    assert u["terms"] == rechtliches.NUTZUNG_STAND and u["mail"] == "alt@x.de" and u["hash"]
    assert c.get("/").status_code == 200
    assert c.get("/zustimmung").headers["location"] == "/"


@pytest.mark.parametrize("data,origin,code", [
    ({}, "null", 400), ({"terms": "1", "token": "falsch"}, "null", 400), ({"terms": "1", "token": "ä"}, "null", 400),
    ({"terms": "1"}, "https://boese.example", 403)])
def test_ohne_haken_token_oder_von_fremder_seite_zaehlt_nicht(login, data, origin, code):
    c = login("alt")
    r = c.post("/zustimmung", data={"token": _token(c), **data}, headers={"origin": origin})
    assert r.status_code == code and "terms" not in auth.read_disk()["alt"]


def test_neue_fassung_fragt_noch_einmal_zugestimmte_nicht(login):
    c = login("frueher")
    assert c.get("/").headers["location"] == "/zustimmung" and "geändert" in c.get("/zustimmung").text
    assert login("neu").get("/").status_code == 200


def test_was_ohne_zustimmung_weiter_geht(login):
    c = login("alt")
    for path in ("/nutzungsbedingungen", "/datenschutz", "/konto", "/rueckmeldung", "/api/me", "/api/me/data", "/static/theme.js"):
        assert c.get(path).status_code == 200, path
    assert c.get("/", headers={"accept": "*/*"}).status_code == 200   # Hintergrund-Abfragen offener Seiten
    basic = "Basic " + base64.b64encode(b"alt:geheim12345").decode()   # RigNavi
    r = TestClient(main.app, base_url=RIG).get("/", headers={"authorization": basic, "user-agent": "okhttp/5", "accept": "text/html"},
                                               follow_redirects=False)
    assert r.status_code == 200 and 'id="upload-card"' in r.text


def test_fremdes_ziel_und_ohne_anmeldung(login):
    c = login("alt")
    r = c.post("/zustimmung", data={"terms": "1", "token": _token(c), "next": "//boese.example"}, headers={"origin": RIG})
    assert r.headers["location"] == "/"
    assert TestClient(main.app, base_url=RIG).get("/zustimmung", follow_redirects=False).headers["location"].startswith("/login")
    assert zustimmung.token("alt") != zustimmung.token("neu")


def test_admin_richtet_erst_2fa_ein(login):
    c = login("bofh")
    assert c.get("/").headers["location"] == "/2fa-einrichten" and c.get("/2fa-einrichten").status_code == 200


def test_abmelden_fuehrt_zur_hauptseite(login):
    for host, ziel in ((RIG, "/"), (RIDE, "/login?bye=1")):   # Ride hat keine Hauptseite
        c = login("neu", host)
        r = c.get("/logout")
        assert r.status_code == 303 and r.headers["location"] == ziel
        assert c.get(ziel).status_code == 200 and "Anmelden" in c.get(ziel).text


def test_datenschutz_nennt_ortungsdienst_nur_rig():
    rig, ride = rechtliches.datenschutz(True), rechtliches.datenschutz(False)
    assert "Google-Play-Diensten" in rig and "Standortgenauigkeit" in rig and "Google-Play" not in ride
