"""werkzeuge/valhalla-tausch.sh (08.12.2026): Routing-Daten auf dem Server tauschen.

Docker bindet beim Containerstart den Ordner selbst ein, nicht seinen Pfad. Nach `mv valhalla valhalla-old` sah
riganalyzer deshalb weiter den alten Ordner, nach `rm -rf valhalla-old` einen leeren – das Reisepaket scheiterte mit
„No such file or directory: /valhalla-data/valhalla_tiles.tar“. Seitdem startet der Tausch jeden Container neu,
der /valhalla-data eingebunden hat.
"""
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "werkzeuge" / "valhalla-tausch.sh"

FAKE_DOCKER = r"""#!/bin/bash
echo "$*" >> "$FAKE_LOG"
case "$1" in
  ps) printf '%s\n' riganalyzer rideanalyzer riganalyzer-qa rideanalyzer-qa rideanalyzer-valhalla ;;
  inspect)
    case "${@: -1}" in
      riganalyzer|riganalyzer-qa) echo "/data /data/osm /valhalla-data " ;;
      rideanalyzer-valhalla) echo "/custom_files " ;;
      *) echo "/data /data/osm " ;;
    esac ;;
  restart) ;;
  exec) [[ "$*" == *urlopen* ]] && exit "${FAKE_STATUS:-0}"; exit 0 ;;
esac
"""


def _setup(tmp_path):
    dest = tmp_path / "rideanalyzer"
    (dest / "valhalla").mkdir(parents=True)
    (dest / "valhalla" / "valhalla_tiles.tar").write_text("alt")
    (dest / "valhalla-new").mkdir()
    (dest / "valhalla-new" / "valhalla_tiles.tar").write_text("neu")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    docker = bindir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    return dest, bindir, tmp_path / "docker.log"


def _run(tmp_path, status=0):
    dest, bindir, log = _setup(tmp_path)
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", FAKE_LOG=str(log), FAKE_STATUS=str(status),
               TAUSCH_PAUSE="0", TAUSCH_VERSUCHE="2")
    # wie im echten Aufruf: per stdin an `bash -s` (ssh HOST bash -s -- DEST < skript)
    r = subprocess.run(["bash", "-s", "--", str(dest)], stdin=SCRIPT.open(), env=env, capture_output=True, text=True)
    calls = log.read_text().splitlines() if log.exists() else []
    return r, dest, calls


def test_erfolg_startet_alle_valhalla_data_container_neu(tmp_path):
    r, dest, calls = _run(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (dest / "valhalla" / "valhalla_tiles.tar").read_text() == "neu"
    assert not (dest / "valhalla-old").exists()
    restarts = [c for c in calls if c.startswith("restart")]
    assert restarts == ["restart rideanalyzer-valhalla", "restart riganalyzer", "restart riganalyzer-qa"]
    # erst neu starten, wenn Valhalla mit dem neuen Stand antwortet
    assert calls.index("restart riganalyzer") > max(i for i, c in enumerate(calls) if "urlopen" in c)
    # danach pruefen, dass die Container die Datei wirklich sehen
    assert "exec riganalyzer test -s /valhalla-data/valhalla_tiles.tar" in calls
    assert "exec riganalyzer-qa test -s /valhalla-data/valhalla_tiles.tar" in calls


def test_fehler_alter_stand_zurueck_ohne_app_neustart(tmp_path):
    r, dest, calls = _run(tmp_path, status=1)
    assert r.returncode == 1
    assert (dest / "valhalla" / "valhalla_tiles.tar").read_text() == "alt"
    assert (dest / "valhalla-bad" / "valhalla_tiles.tar").read_text() == "neu"
    # die App-Container haengen noch am alten Ordner (nur umbenannt und zurueckbenannt) – kein Neustart noetig
    assert [c for c in calls if c.startswith("restart")] == ["restart rideanalyzer-valhalla"] * 2
