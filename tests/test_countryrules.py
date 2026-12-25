"""Laender-Regelcheck (#93): Datentabelle vollstaendig, mit Quelle und frisch; API nur mit Login und nur im Rig."""
import datetime
import json
import os

from test_admin import basic, env  # noqa: F401  (Fixture env)

APP = os.path.join(os.path.dirname(__file__), "..", "app")
# Pflicht laut Ticket + alle Laender mit Routing (PLAN_COUNTRIES) ausser den Zwergstaaten ohne eigene ADAC-Seite
MUST = {"DE", "AT", "CH", "FR", "IT", "ES", "NL", "BE", "DK", "PL", "CZ", "SI", "HR", "PT", "NO", "SE", "LU", "LI"}
TINY = {"AD", "MC"}
KEYS = {"k", "t", "src", "heavy", "trailer", "period", "relevant", "pet", "s", "abroad"}


def _data():
    with open(os.path.join(APP, "countryrules.json"), encoding="utf-8") as f:
        return json.load(f)


def _months_old(as_of, today):
    y, m = (int(x) for x in as_of.split("-"))
    return (today.year - y) * 12 + today.month - m


def test_countries_complete():
    d = _data()
    assert MUST <= set(d["countries"])
    plan = {c.upper() for c in os.environ.get("PLAN_COUNTRIES", "de,at,ch,li,fr,es,ad,it,mc,dk,no,se").split(",")}
    assert plan - TINY <= set(d["countries"]), plan - set(d["countries"])


def test_every_rule_has_source_and_kind():
    d = _data()
    for cc, c in d["countries"].items():
        assert c["name"] and c["adac"] and c["as_of"], cc
        kinds = {r["k"] for r in c["rules"]}
        assert {"promille", "notruf", "stehen"} <= kinds or cc == "LI", (cc, kinds)
        for r in c["rules"] + d["all"]:
            assert set(r) <= KEYS, (cc, set(r) - KEYS)
            assert r["k"] in d["kinds"], (cc, r["k"])
            assert r["src"] in d["pages"] or r["src"] in d["sources"], (cc, r["src"])
            assert r["t"].strip() and len(r["t"]) < 320, (cc, r["t"][:40])
            for f in ("period", "relevant"):
                if f in r:
                    assert len(r[f]) == 2 and all(len(x) == 5 and x[2] == "-" for x in r[f]), (cc, r[f])
    for k, s in d["sources"].items():
        assert s["url"].startswith("https://") and s["as_of"] and s["name"], k



def test_dashcam_and_warnweste_everywhere():
    """Jedes Land sagt etwas zur Dashcam und zur Warnweste – auch wenn es dort keine Pflicht ist."""
    for cc, c in _data()["countries"].items():
        dash = [r for r in c["rules"] if r["k"] == "dashcam"]
        vest = [r for r in c["rules"] if r["k"] == "pflicht" and r["t"].startswith("Warnweste:")]
        assert len(dash) == 1 and not dash[0]["t"].startswith("Dashcam"), (cc, dash)
        assert len(vest) == 1, (cc, vest)
        assert not any("Dashcam" in r["t"] for r in c["rules"] if r["k"] != "dashcam"), cc
        assert not any("Warnweste" in r["t"] for r in c["rules"] if r not in vest), cc
        pflicht = "keine Pflicht" not in vest[0]["t"]
        assert pflicht == bool(vest[0].get("s")), (cc, "Grenzhinweis nur, wenn die Warnweste Pflicht ist")


def test_not_older_than_12_months():
    """Pflege: Stand je Land hoechstens 12 Monate alt – sonst Daten neu pruefen (ADAC-Laenderseiten)."""
    today = datetime.date.today()
    old = [f"{cc} ({c['as_of']})" for cc, c in _data()["countries"].items() if _months_old(c["as_of"], today) > 12]
    assert not old, f"Laender-Regeln veraltet, bitte neu pruefen: {', '.join(old)}"


def test_heavy_and_winter_examples():
    d = _data()["countries"]
    assert any(r.get("heavy") is True for r in d["FR"]["rules"])        # Toter-Winkel-Aufkleber
    assert any(r["k"] == "winter" and r.get("period") for r in d["AT"]["rules"])
    assert d["FR"]["diesel"] == "Gazole"
    # #116: Lkw-Ueberholverbot fuer Womos ueber 3,5 t (DE, PT), Sonntagsfahrverbot gilt nicht fuer Womos (DE)
    for cc in ("DE", "PT"):
        assert any(r.get("heavy") is True and "Überholverbot" in r["t"] for r in d[cc]["rules"]), cc
    assert any("Sonn- und Feiertagsfahrverbot" in r["t"] and r["src"] == "adac_sonntag" for r in d["DE"]["rules"])


def test_ticket_116_rest():
    """#116: wo das Lkw-Ueberholverbot nicht fuer Womos gilt, Fahrverbote AT/CH nur ueber 3,5 t, Einbruchschutz, AdBlue."""
    d = _data()
    c = d["countries"]
    for cc in ("AT", "FR", "IT", "DK", "NO", "SE", "CH"):
        assert any(r.get("heavy") is True and "Überholverbot" in r["t"] and "s" not in r for r in c[cc]["rules"]), cc
    for cc in ("AT", "CH"):
        assert any(r.get("heavy") is True and "achtfahrverbot" in r["t"] for r in c[cc]["rules"]), cc
    for cc in ("ES", "FR", "IT"):
        assert sum(r["k"] == "sicherheit" for r in c[cc]["rules"]) == 1, cc
    assert any(r["k"] == "sprit" and "AUS 32" in r["t"] for r in d["all"])


def test_api_requires_login(env):  # noqa: F811 – Fixture (Import oben)
    assert env.get("/api/countryrules", headers={"user-agent": "okhttp/5"}).status_code == 401
    r = env.get("/api/countryrules", headers=basic("olaf"))
    assert r.status_code == 200 and r.json() == _data()
