"""Spritschaetzung der Varianten (0.68.0, Ticket #85 Stufe 2)."""
import pytest

import sprit

WOMO = {"height": 2.87, "width": 2.33, "weight": 3.5, "vmax": 110, "cons": 11.5, "price": 2.0}


def test_gewoehnliche_strecke_ergibt_den_profilverbrauch():
    assert sprit.liters(100, 100 / sprit.REF_KMH * 60, 800, WOMO) == pytest.approx(11.5, rel=0.001)
    assert sprit.liters(250, 250 / sprit.REF_KMH * 60, 2000, WOMO) == pytest.approx(11.5 * 2.5, rel=0.001)


def test_schneller_und_bergauf_kostet_mehr_langsam_innerorts_auch():
    flach_85 = sprit.liters(100, 100 / 85 * 60, 0, WOMO)
    assert sprit.liters(100, 100 / 110 * 60, 0, WOMO) > flach_85 * 1.15         # Luftwiderstand ~ Tempo²
    assert sprit.liters(100, 100 / 85 * 60, 1500, WOMO) > flach_85 * 1.15         # Hoehenmeter
    assert sprit.liters(100, 100 / 70 * 60, 0, WOMO) < flach_85                   # Landstrasse spart
    assert sprit.liters(100, 100 / 30 * 60, 0, WOMO) > sprit.liters(100, 100 / 55 * 60, 0, WOMO)   # Stop-and-go


def test_hoeher_und_schwerer_braucht_mehr_vmax_deckelt():
    hoch = {**WOMO, "height": 3.4, "weight": 5}
    t = 100 / 100 * 60
    assert sprit.liters(100, t, 500, hoch) / 11.5 != pytest.approx(sprit.liters(100, t, 500, WOMO) / 11.5)
    langsam = {**WOMO, "vmax": 80}
    assert sprit.liters(100, 50, 0, langsam) == pytest.approx(sprit.liters(100, 75, 0, langsam))   # 120 km/h geht nicht


def test_unsinn_im_profil_faellt_auf_standard():
    assert sprit.liters(100, 70, 800, {"cons": "x", "price": None}) > 0
    assert sprit.liters(0, 10, 0, WOMO) == 0 and sprit.euro(10, {}) == pytest.approx(18.5)


def _v(i, liter, minutes):
    return {"id": i, "liters": liter, "eur": liter * 2.0, "minutes": minutes, "tags": []}


def test_spritsparend_nur_mit_deutlichem_abstand():
    vs = [_v("a", 40.0, 240), _v("b", 37.0, 250), _v("c", 45.0, 230)]
    sprit.tags(vs)
    assert "Spritsparend" in vs[1]["tags"]
    vs = [_v("a", 40.0, 240), _v("b", 38.5, 250)]                       # 3,75 % – innerhalb der Ungenauigkeit
    sprit.tags(vs)
    assert not any("Spritsparend" in v["tags"] for v in vs)


def test_ausgewogen_rechnet_zeit_in_euro():
    vs = [_v("schnell", 40.0, 200), _v("sparsam", 36.0, 240)]          # 80+50=130 € gegen 72+60=132 €
    sprit.tags(vs)
    assert vs[0]["tags"] == ["Ausgewogen"] and "Spritsparend" in vs[1]["tags"]


def test_hoehenmeter_aus_dem_hoehenmodell(monkeypatch):
    import dem
    monkeypatch.setattr(dem, "sample", lambda la, lo: [100.0 + 50 * (i // 20 % 2) for i in range(len(la))])   # Stufen
    shape = [(48.0, 10.0), (48.0, 10.5)]                                # ~37 km
    up = sprit.ascent(shape)
    assert 150 < up < 250                                               # ~37 km / 0,25 = 148 Punkte, alle 40 eine Stufe: ~4 × 50 m
    assert sprit.ascent([(48.0, 10.0)]) == 0


def test_ueberschneidung_mit_dem_hinweg():
    hin = [(48.0, 10.0), (48.0, 11.0)]
    gleich = [(48.0, 11.0), (48.0, 10.0)]
    anders = [(48.0, 11.0), (48.4, 10.5), (48.0, 10.0)]
    assert sprit.overlap(gleich, hin) == pytest.approx(1.0)
    assert sprit.overlap(anders, hin) < 0.1
    assert sprit.overlap([(48.0, 10.0)], hin) == 0.0


def test_mehrere_strecken_in_einer_abfrage(monkeypatch):
    import dem
    aufrufe = []

    def sample(la, lo):
        aufrufe.append(len(la))
        return [100.0 + 50 * (i // 20 % 2) for i in range(len(la))]
    monkeypatch.setattr(dem, "sample", sample)
    a, b = [(48.0, 10.0), (48.0, 10.5)], [(48.0, 10.0), (48.0, 10.2)]
    ups = sprit.ascents([a, b, [(48.0, 10.0)]])
    assert len(aufrufe) == 1 and len(ups) == 3 and ups[0] > 0 and ups[2] == 0
