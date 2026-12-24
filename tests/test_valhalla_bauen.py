"""werkzeuge/valhalla-bauen.sh (oeffentliche Anleitung ROUTING.md): Eingaben, Grenzen, alter Stand bleibt bei Fehlern."""
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "werkzeuge" / "valhalla-bauen.sh"
INTERN = ROOT / "werkzeuge" / "valhalla-mac.sh"
DATEIEN = ("valhalla_tiles.tar", "admins.sqlite", "valhalla.json")

FAKE_DOCKER = r"""#!/bin/bash
case "$*" in
  info|*chown*) exit 0 ;;
  *valhalla_lua.py*) [ "$FAKE_LUA" = ok ] || { echo "FEHLER: Zeile nicht gefunden"; exit 1; } ;;
  *valhalla_build_tiles*)
    [ "$FAKE_BAU" = ok ] || { echo Killed; exit 137; }
    for a in "$@"; do [[ "$a" == *:/data ]] && d="${a%:/data}"; done
    for f in valhalla_tiles.tar admins.sqlite valhalla.json; do echo neu > "$d/$f"; done ;;
esac
"""
FAKE_CURL = r"""#!/bin/bash
while [ $# -gt 0 ]; do [ "$1" = -o ] && ziel="$2"; shift; done
[ "$FAKE_LADEN" = leer ] || echo pbf > "$ziel"
"""


def _run(tmp_path, *regionen, bau="ok", laden="ok", lua="ok"):
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    for name, text in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
        (b / name).write_text(text)
        (b / name).chmod(0o755)
    ziel = tmp_path / "valhalla"
    ziel.mkdir(exist_ok=True)
    for f in DATEIEN:
        (ziel / f).write_text("alt\n")
    env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", ZIEL=str(ziel), FAKE_BAU=bau, FAKE_LADEN=laden, FAKE_LUA=lua)
    r = subprocess.run([str(SCRIPT), *regionen], env=env, capture_output=True, text=True)
    return r, {(ziel / f).read_text().strip() for f in DATEIEN}, ziel


@pytest.mark.parametrize("regionen", [("europe/liechtenstein",), ("europe/liechtenstein", "europe/monaco")])
def test_erfolg_ersetzt_alle_dateien(tmp_path, regionen):
    r, stand, ziel = _run(tmp_path, *regionen)
    assert r.returncode == 0, r.stdout + r.stderr
    assert stand == {"neu"} and not (ziel / "bau").exists()


def test_fehlgeschlagener_bau_laesst_alten_stand(tmp_path):
    r, stand, ziel = _run(tmp_path, "europe/monaco", bau="oom")
    assert r.returncode == 1 and "THREADS=1" in r.stdout
    assert stand == {"alt"} and not (ziel / "bau").exists()


def test_graph_lua_passt_nicht_laesst_alten_stand(tmp_path):
    r, stand, ziel = _run(tmp_path, "europe/monaco", lua="kaputt")
    assert r.returncode == 1 and "graph.lua passt nicht" in r.stdout
    assert stand == {"alt"} and not (ziel / "bau").exists()


def test_leerer_download_wird_gemeldet(tmp_path):
    r, stand, _ = _run(tmp_path, "europe/gibtsnicht", laden="leer")
    assert r.returncode == 1 and "Name pruefen" in r.stdout and stand == {"alt"}


@pytest.mark.parametrize("region", ["x;rm", "../etc", "liechtenstein", "europe/"])
def test_ungueltige_region(tmp_path, region):
    r, stand, _ = _run(tmp_path, region)
    assert r.returncode == 1 and "kein Regionsname" in r.stdout and stand == {"alt"}


def test_laufender_bau_sperrt(tmp_path):
    (tmp_path / "valhalla" / "bau").mkdir(parents=True)
    r, stand, ziel = _run(tmp_path, "europe/monaco")
    assert r.returncode == 1 and stand == {"alt"} and (ziel / "bau").exists()


def test_versionen_passen_zusammen():
    v = re.search(r"VALHALLA_VERSION:-([\d.]+)", SCRIPT.read_text())[1]
    assert f"valhalla/valhalla:{v}" in (ROOT / "docker-compose.beispiel.yml").read_text()
    if INTERN.exists():   # fehlt im oeffentlichen Export
        intern = INTERN.read_text()
        assert f"VALHALLA_VERSION:-{v}" in intern
        grenzen = re.compile(r'c\["service_limits"\]\S* = [\d.]+')
        assert grenzen.findall(SCRIPT.read_text()) == grenzen.findall(intern)
    # beide Bauwege nehmen die gepatchte graph.lua (maxweightrating zaehlt als Gewichtsgrenze, 0.81.0)
    for text in (SCRIPT.read_text(), intern if INTERN.exists() else SCRIPT.read_text()):
        assert "valhalla_lua.py" in text and 'c["mjolnir"]["graph_lua_name"] = "/valhalla/graph.lua"' in text
