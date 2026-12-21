"""Ticket #43: `.stop` heisst auch der Nacht-Kreis im Planer (`wp stop`) – Tankplan-Regeln nur unter #fuelplan."""
import re
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "app" / "static-rig" / "rig.css"


def test_keine_allgemeine_stop_regel():
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    # Selektor, der mit .stop beginnt (Zeilenanfang, nach } oder ,) – .wp.stop und #fuelplan .stop sind ok
    frei = re.findall(r"(?:^|[},])\s*(\.stop\b[^{,]*)", css, flags=re.M)
    assert not frei, frei


def test_tankplan_regeln_unter_fuelplan():
    # seit 0.60.0 teilen sich Tank- und Wasserplan die Regeln (gruppierter Selektor)
    css = CSS.read_text(encoding="utf-8")
    for box in ("#fuelplan", "#waterplan"):
        assert re.search(rf"{box} \.stop\s*[,{{]", css), box
