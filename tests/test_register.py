"""Registrieren mit Freischaltung (v0.20.0) und Mail-Bestaetigung (0.88.0): erst der Knopf hinter dem Link aus der Mail
legt den gesperrten Login an und sagt den Admins Bescheid; dann Freischalten im Admin-Bereich."""
import json
import os
import re
import stat

import pytest

os.environ.setdefault("DEMO_WARM", "0")
os.environ.setdefault("OSM_AUTOBUILD", "0")

import auth
import rechtliches
import register

RIG = "https://riganalyzer.petrick.top"
RIDE = "https://rideanalyzer.petrick.top"
UA = {"user-agent": "Mozilla/5.0"}
FORM = {"user": "Neuling1", "mail": "neu@example.org", "pw": "langespasswort", "pw2": "langespasswort",
        "note": "Kumpel vom XJR-Treffen", "terms": "1"}


@pytest.fixture
def env(data_dir, monkeypatch):
    from fastapi.testclient import TestClient
    import mailer
    import main

    h = auth.hash_pw("geheim12345")
    (data_dir / "users.json").write_text(json.dumps({"users": {
        "bofh": {"hash": h, "apps": ["ride", "rig"], "admin": True, "mail": "bofh@example.org"}}}))
    monkeypatch.setattr(auth, "USERS_FILE", str(data_dir / "users.json"))
    monkeypatch.setattr(auth, "KEY_FILE", str(data_dir / "session.key"))
    auth._users["mtime"] = None
    auth._fails.clear()
    register._ip_hits.clear()
    register._ip_tries.clear()
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body, app=None: sent.append((to, subject, body, app)) or True)
    monkeypatch.setattr(main, "_in_background", lambda fn, *a: fn(*a))
    return TestClient(main.app, base_url=RIG), TestClient(main.app, base_url=RIDE), sent


def link(sent):
    """Token aus der letzten Bestaetigungsmail."""
    return re.search(r"/registrierung-bestaetigen\?t=([\w-]+)", sent[-1][2]).group(1)


def confirm(c, tok):
    return c.post("/registrierung-bestaetigen", data={"t": tok}, headers=UA)


def apply(c, sent, **change):
    """Antrag stellen und bestaetigen."""
    assert c.post("/registrieren", data={**FORM, **change}, headers=UA).status_code == 200
    return confirm(c, link(sent))


def test_page_public_and_linked(env):
    rig, ride, _ = env
    for c in (rig, ride):
        assert c.get("/registrieren", headers=UA, follow_redirects=False).status_code == 200
        assert 'href="/registrieren"' in c.get("/login", headers=UA).text
        assert 'href="/registrieren"' in c.get("/info.html", headers=UA).text
        assert "Frag Richy" not in c.get("/login", headers=UA).text


def test_register_creates_locked_pending_login_and_mails_admin(env):
    rig, _, sent = env
    r = apply(rig, sent)
    assert r.status_code == 200 and "beantragt" in r.text
    del sent[0]   # die Bestaetigungsmail
    u = auth.read_disk()["neuling1"]
    assert u["locked"] and u["pending"] and u["apps"] == ["rig"] and u["mail"] == "neu@example.org"
    assert u["note"] == "Kumpel vom XJR-Treffen" and not u.get("admin") and not u.get("pw_initial")
    assert u["terms"] == rechtliches.NUTZUNG_STAND
    assert auth.check("neuling1", "langespasswort", "rig") is False
    (to, subject, body, app), = sent
    assert to == "bofh@example.org" and "neuling1" in subject and "RigAnalyzer" in subject
    assert f"{RIG}/admin" in body and "Kumpel vom XJR-Treffen" in body and app == "rig"


def test_ride_page_gives_ride_only(env):
    _, ride, sent = env
    apply(ride, sent)
    assert auth.read_disk()["neuling1"]["apps"] == ["ride"]


def test_pending_login_says_so_only_with_right_password(env):
    rig, _, sent = env
    apply(rig, sent)
    r = rig.post("/login", data={"user": "neuling1", "password": "langespasswort"}, headers=UA, follow_redirects=False)
    assert r.status_code == 403 and "Freischaltung" in r.text
    r = rig.post("/login", data={"user": "neuling1", "password": "falschfalsch"}, headers=UA, follow_redirects=False)
    assert r.status_code == 401 and "Freischaltung" not in r.text


@pytest.mark.parametrize("change,err", [
    ({"user": "a b"}, "Benutzername"),
    ({"user": "bofh"}, "gibt es schon"),
    ({"mail": "kaputt"}, "Mailadresse"),
    ({"pw": "kurz", "pw2": "kurz"}, "mindestens"),
    ({"terms": ""}, "Nutzungsbedingungen zu"),
    ({"pw2": "anderespasswort"}, "verschieden"),
])
def test_validation(env, change, err):
    rig, _, sent = env
    r = rig.post("/registrieren", data={**FORM, **change}, headers=UA)
    assert r.status_code == 422 and err in r.text
    assert "neuling1" not in auth.read_disk() and not sent


def test_honeypot_does_nothing(env):
    rig, _, sent = env
    r = rig.post("/registrieren", data={**FORM, "website": "http://spam"}, headers=UA)
    assert r.status_code == 200 and "neuling1" not in auth.read_disk() and not sent


def test_ip_throttle(env):
    rig, _, _ = env
    for i in range(register.IP_MAX):
        assert rig.post("/registrieren", data={**FORM, "user": f"bot{i}", "mail": f"b{i}@x.de"}, headers=UA).status_code == 200
    assert rig.post("/registrieren", data={**FORM, "user": "botx", "mail": "bx@x.de"}, headers=UA).status_code == 429


def test_admin_approves_and_user_gets_mail(env):
    rig, _, sent = env
    apply(rig, sent)
    sent.clear()
    from test_admin import login
    h = login(rig)
    lst = rig.get("/api/admin/users", headers=h).json()
    me = next(u for u in lst if u["name"] == "neuling1")
    assert me["pending"] and me["locked"] and me["note"]
    r = rig.patch("/api/admin/users/neuling1", json={"locked": False}, headers=h)
    assert r.status_code == 200 and not r.json()["pending"] and not r.json()["locked"]
    u = auth.read_disk()["neuling1"]
    assert "pending" not in u and "note" not in u
    (to, subject, body, app), = sent
    assert to == "neu@example.org" and "freigeschaltet" in subject and f"{RIG}/login" in body
    assert rig.get("/api/admin/log", headers=h).json()[0]["what"] == "freigeschaltet"
    assert auth.check("neuling1", "langespasswort", "rig")
    # spaeter sperren/entsperren schickt keine Freischalt-Mail mehr
    rig.patch("/api/admin/users/neuling1", json={"locked": True}, headers=h)
    rig.patch("/api/admin/users/neuling1", json={"locked": False}, headers=h)
    assert len(sent) == 1


# ---------------------------------------------------------------- Mail-Bestaetigung (0.88.0)
def test_antrag_zaehlt_erst_nach_bestaetigung(env, data_dir):
    rig, _, sent = env
    r = rig.post("/registrieren", data=FORM, headers=UA)
    assert r.status_code == 200 and "bestätig" in r.text and "neu@example.org" not in r.text
    assert "neuling1" not in auth.read_disk() and register.pending_count() == 0
    (to, subject, body, app), = sent   # nur an die Adresse selbst, noch nichts an die Admins
    assert to == "neu@example.org" and app == "rig" and f"{RIG}/registrierung-bestaetigen?t=" in body
    raw = (data_dir / "registrierungen.json").read_text()
    assert link(sent) not in raw and "langespasswort" not in raw
    assert stat.S_IMODE(os.stat(data_dir / "registrierungen.json").st_mode) == 0o600


def test_link_aufrufen_bestaetigt_noch_nichts(env):
    """Mail-Scanner rufen Links vorab auf – erst der Knopf zaehlt."""
    rig, _, sent = env
    rig.post("/registrieren", data=FORM, headers=UA)
    r = rig.get("/registrierung-bestaetigen", params={"t": link(sent)}, headers=UA, follow_redirects=False)
    assert r.status_code == 200 and "<form" in r.text and r.headers["cache-control"] == "no-store"
    assert "noindex" in r.headers.get("x-robots-tag", "")
    assert "neuling1" not in auth.read_disk()
    evil = rig.get("/registrierung-bestaetigen", params={"t": '"><script>x'}, headers=UA).text
    assert "<script>x" not in evil


def test_link_gilt_nur_einmal_und_nicht_ewig(env, monkeypatch):
    rig, _, sent = env
    apply(rig, sent)
    n = len(sent)
    assert "ungültig" in confirm(rig, link(sent[:1])).text and len(sent) == n
    assert "ungültig" in confirm(rig, "").text
    rig.post("/registrieren", data={**FORM, "user": "spaet", "mail": "spaet@example.org"}, headers=UA)
    tok = link(sent)
    now = register.time.time()
    monkeypatch.setattr(register.time, "time", lambda: now + register.TTL + 1)
    assert "ungültig" in confirm(rig, tok).text and "spaet" not in auth.read_disk()


def test_unbestaetigte_blockieren_niemanden(env, monkeypatch):
    """Der Grund fuer das Ganze: Antraege ohne Zugriff auf die Mailadresse belegen keinen Platz und keinen Namen."""
    rig, _, sent = env
    monkeypatch.setattr(register, "MAX_PENDING", 2)
    for i in range(6):
        register.request(f"bot{i}", f"b{i}@x.de", "langespasswort", "langespasswort", "", "rig", f"198.51.100.{i}", terms=True)
    register.request("neuling1", "fremd@x.de", "langespasswort", "langespasswort", "", "rig", "198.51.100.9", terms=True)
    assert "beantragt" in apply(rig, sent).text and auth.read_disk()["neuling1"]["mail"] == "neu@example.org"


def test_volle_liste_verbraucht_den_link_nicht(env, monkeypatch):
    rig, _, sent = env
    monkeypatch.setattr(register, "MAX_PENDING", 0)
    assert "später" in apply(rig, sent).text and "neuling1" not in auth.read_disk()
    monkeypatch.setattr(register, "MAX_PENDING", 20)
    assert "beantragt" in confirm(rig, link(sent)).text and "neuling1" in auth.read_disk()


def test_name_inzwischen_vergeben(env):
    rig, _, sent = env
    rig.post("/registrieren", data=FORM, headers=UA)
    first = link(sent)
    apply(rig, sent, mail="schneller@example.org")
    r = confirm(rig, first)
    assert "gibt es schon" in r.text and auth.read_disk()["neuling1"]["mail"] == "schneller@example.org"


def test_mailbremse_je_adresse_antwortet_gleich(env):
    """Niemand kann fremde Postfaecher fluten – und an der Antwort sieht man nicht, dass gebremst wird."""
    rig, _, sent = env
    texts = set()
    for i in range(register.MAILS_PER_ADDR + 2):
        register._ip_hits.clear()
        texts.add(rig.post("/registrieren", data={**FORM, "user": f"n{i}", "mail": "Opfer@example.org"}, headers=UA).text)
    assert len(texts) == 1 and len(sent) == register.MAILS_PER_ADDR
    register._ip_hits.clear()
    assert rig.post("/registrieren", data={**FORM, "user": "ex1", "mail": "bofh@example.org"}, headers=UA).text in texts


def test_mailbremse_insgesamt(env, monkeypatch):
    rig, _, sent = env
    monkeypatch.setattr(register, "MAILS_PER_HOUR", 1)
    rig.post("/registrieren", data=FORM, headers=UA)
    r = rig.post("/registrieren", data={**FORM, "user": "zwei", "mail": "zwei@example.org"}, headers=UA)
    assert r.status_code == 422 and "sehr viele Anfragen" in r.text and len(sent) == 1


def test_ipv6_netz_zaehlt_als_eine_adresse():
    register._ip_hits.clear()
    for i in range(register.IP_MAX):
        register.note_ip(f"2001:db8:1:2::{i + 1}")
    assert register.ip_throttled("2001:db8:1:2:ffff::9") and not register.ip_throttled("2001:db8:1:3::1")
    assert not register.ip_throttled("?")


def test_anmelden_vor_der_bestaetigung_sagt_warum(env):
    rig, _, _ = env
    rig.post("/registrieren", data=FORM, headers=UA)
    r = rig.post("/login", data={"user": "neuling1", "password": "langespasswort"}, headers=UA, follow_redirects=False)
    assert r.status_code == 403 and "Mailadresse" in r.text
    r = rig.post("/login", data={"user": "neuling1", "password": "falschfalsch"}, headers=UA, follow_redirects=False)
    assert r.status_code == 401 and "Mailadresse" not in r.text


def test_abgelaufene_verschwinden_auch_ohne_besucher(env, data_dir, monkeypatch):
    register.request("alt", "alt@x.de", "langespasswort", "langespasswort", "", "rig", "198.51.100.1", terms=True)
    now = register.time.time()
    monkeypatch.setattr(register.time, "time", lambda: now + register.TTL + 1)
    assert register.cleanup() is True
    raw = (data_dir / "registrierungen.json").read_text()
    assert "alt@x.de" not in raw and "198.51.100.1" not in raw
    assert register.cleanup() is False
