"""Aufbau der App-Seiten: keine doppelten IDs, ausgeglichene <details>, Fahrzeug-Karte vollständig (seit 0.76.1, #114).

0.76.0 hatte nach einem Umbau einen Rest der alten Fahrzeug-Karte hinter der Karte stehen – mit doppelten IDs,
getElementById fand nur die neuen Felder, also fiel es in keinem Klicktest auf.
"""
import collections
import os
import re
from html.parser import HTMLParser

import pytest

APP = os.path.join(os.path.dirname(__file__), "..", "app")


def _html(folder):
    with open(os.path.join(APP, folder, "index.html"), encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("folder", ["static-rig", "static-ride"])
def test_keine_doppelten_ids(folder):
    ids = re.findall(r'\bid="([^"]+)"', _html(folder))
    doppelt = sorted(k for k, n in collections.Counter(ids).items() if n > 1)
    assert not doppelt, f"{folder}: doppelte IDs {doppelt}"


@pytest.mark.parametrize("folder", ["static-rig", "static-ride"])
def test_details_ausgeglichen(folder):
    s = _html(folder)
    assert s.count("<details") == s.count("</details>"), folder


class _Eltern(HTMLParser):
    """Merkt sich für jede ID die Kette der umschließenden IDs."""
    VOID = {"input", "br", "img", "meta", "link", "hr", "source", "use", "path", "circle", "rect", "line"}

    def __init__(self):
        super().__init__()
        self.stack, self.chain = [], {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.chain[a["id"]] = [x for _, x in self.stack if x]
        if tag not in self.VOID:
            self.stack.append((tag, a.get("id")))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def test_fahrzeugfelder_liegen_in_der_fahrzeugkarte():
    p = _Eltern()
    p.feed(_html("static-rig"))
    for fid in ("v-height", "v-weight", "v-zgg", "v-axle", "v-vmax", "v-cons", "v-adcons", "v-euro", "v-reset", "vg-lez", "veh-pic"):
        assert "vehicle-card" in p.chain.get(fid, []), f"{fid} liegt nicht in #vehicle-card"


def test_diese_reise_liegt_im_planer():
    # #114 Stufe 3: Füllstände und Schätzpreis stehen je Tour im Planer, nicht mehr im Fahrzeugprofil
    html = _html("static-rig")
    p = _Eltern()
    p.feed(html)
    for fid in ("pl-reise", "pl-reise-sum", "pl-reise-edit", "pl-reise-def", "pl-reise-reset"):
        assert "planner-card" in p.chain.get(fid, []), f"{fid} liegt nicht in #planner-card"
    for gone in ('id="v-start"', 'id="v-adstart"', 'id="v-price"'):
        assert gone not in html
