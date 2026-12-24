#!/usr/bin/env bash
# Baut die Routing-Daten (Valhalla) fuer einen eigenen RigAnalyzer aus OpenStreetMap-Auszuegen von Geofabrik.
# Braucht nur Docker und curl. Anleitung: ROUTING.md
#
#   werkzeuge/valhalla-bauen.sh REGION [REGION …]      z. B. europe/liechtenstein europe/switzerland
#
# Umgebung (alle freiwillig): ZIEL (Ausgabeordner, Standard ./valhalla), THREADS (Standard 3, mehr braucht mehr RAM),
# VALHALLA_VERSION. Der bisherige Stand im Zielordner wird erst nach erfolgreichem Bau ersetzt.
set -euo pipefail
VERSION="${VALHALLA_VERSION:-3.9.1}"
IMAGE="ghcr.io/valhalla/valhalla:$VERSION"
THREADS="${THREADS:-3}"
HIER="$(cd "$(dirname "$0")" && pwd)"

[ $# -gt 0 ] || { echo "Aufruf: $0 REGION [REGION …]   (Namen wie auf https://download.geofabrik.de, z. B. europe/liechtenstein)"; exit 1; }
for r in "$@"; do
  [[ $r =~ ^[a-z0-9-]+(/[a-z0-9-]+)+$ ]] || { echo "FEHLER: $r ist kein Regionsname wie europe/liechtenstein."; exit 1; }
done
[[ $THREADS =~ ^[1-9][0-9]*$ ]] || { echo "FEHLER: THREADS muss eine Zahl sein."; exit 1; }
docker info >/dev/null 2>&1 || { echo "FEHLER: Docker laeuft nicht oder ist fuer diesen Nutzer gesperrt."; exit 1; }

mkdir -p "${ZIEL:-valhalla}"
ZIEL="$(cd "${ZIEL:-valhalla}" && pwd)"
BAU="$ZIEL/bau"
mkdir "$BAU" 2>/dev/null || { echo "FEHLER: $BAU gibt es schon – laeuft ein anderer Bau? Sonst den Ordner loeschen."; exit 1; }
eigentuemer="$(id -u):$(id -g)"
# Die Container schreiben als root: am Ende (auch nach Fehlern) dem Aufrufer uebergeben und aufraeumen
aufraeumen() {
  docker run --rm -v "$BAU:/data" "$IMAGE" chown -R "$eigentuemer" /data >/dev/null 2>&1 || true
  rm -rf "$BAU"
}
trap aufraeumen EXIT
mkdir -p "$ZIEL/auszuege"

echo "== Auszuege laden"
dateien=()
for r in "$@"; do
  f="$ZIEL/auszuege/${r//\//_}.osm.pbf"
  dateien+=("/auszuege/$(basename "$f")")
  if [ -s "$f" ] && [ -z "$(find "$f" -mtime +6)" ]; then echo "   $r (juenger als eine Woche, bleibt)"; continue; fi
  echo "   $r"
  rm -f "$f.teil"
  if ! curl -fL --retry 3 --progress-bar -o "$f.teil" "https://download.geofabrik.de/$r-latest.osm.pbf" || [ ! -s "$f.teil" ]; then
    echo "FEHLER: $r nicht geladen. Name pruefen auf https://download.geofabrik.de"; exit 1
  fi
  mv "$f.teil" "$f"
done

if [ $# -gt 1 ]; then
  echo "== Auszuege zusammenfuehren"
  docker run --rm -v "$ZIEL/auszuege:/auszuege:ro" -v "$BAU:/data" debian:stable-slim bash -c '
    set -e
    apt-get -qq update && apt-get -qq install -y --no-install-recommends osmium-tool >/dev/null 2>&1
    osmium merge --no-progress --overwrite -o /data/gebiet.osm.pbf "$@"' merge "${dateien[@]}"
else
  cp "$ZIEL/auszuege/$(basename "${dateien[0]}")" "$BAU/gebiet.osm.pbf"
fi

echo "== graph.lua anpassen (Gesamtgewichts-Schilder wie 3,5 t zaehlen als Gewichtsgrenze)"
curl -fsL --retry 3 -o "$BAU/graph.orig.lua" "https://raw.githubusercontent.com/valhalla/valhalla/$VERSION/lua/graph.lua" \
  || { echo "FEHLER: graph.lua fuer Valhalla $VERSION nicht ladbar"; exit 1; }
if ! docker run --rm -v "$HIER:/werkzeuge:ro" -v "$BAU:/data" "$IMAGE" \
    python3 /werkzeuge/valhalla_lua.py /data/graph.orig.lua /data/graph.lua; then
  echo "FEHLER: graph.lua passt nicht zu Valhalla $VERSION (werkzeuge/valhalla_lua.py), der bisherige Stand bleibt."; exit 1
fi

echo "== Routing-Daten bauen ($IMAGE, $THREADS Threads)"
if ! docker run --rm -e THREADS="$THREADS" -v "$BAU:/data" "$IMAGE" bash -c '
  set -e
  cd /data
  valhalla_build_config --mjolnir-tile-dir /data/tiles --mjolnir-tile-extract /valhalla/valhalla_tiles.tar \
    --mjolnir-admin /valhalla/admins.sqlite --mjolnir-concurrency "$THREADS" > valhalla.json
  python3 - <<PY
import json
c = json.load(open("valhalla.json"))
for k in ("auto", "truck", "motorcycle", "motor_scooter"):
    c["service_limits"][k]["max_distance"] = 5000000.0
    c["service_limits"][k]["max_locations"] = 25
c["service_limits"]["max_exclude_polygons_length"] = 1000000
c["service_limits"]["max_exclude_polygons_vertices"] = 100000
c["mjolnir"]["graph_lua_name"] = "/valhalla/graph.lua"   # gepatcht (maxweightrating), nur fuer den Bau – sed -> /data
json.dump(c, open("valhalla.json", "w"), indent=2)
PY
  sed "s#/valhalla/#/data/#g" valhalla.json > bau.json
  valhalla_build_admins -c bau.json gebiet.osm.pbf
  valhalla_build_tiles -c bau.json gebiet.osm.pbf
  valhalla_build_extract -c bau.json -v --overwrite
  chmod 644 valhalla_tiles.tar admins.sqlite valhalla.json' > "$ZIEL/bau.log" 2>&1; then
  tail -20 "$ZIEL/bau.log"
  echo "FEHLER: Bau abgebrochen, der bisherige Stand bleibt. Protokoll: $ZIEL/bau.log"
  echo "Steht dort Killed, war der Arbeitsspeicher zu klein: THREADS=1 oder kleinere Regionen nehmen."
  exit 1
fi
for f in valhalla_tiles.tar admins.sqlite valhalla.json; do
  [ -s "$BAU/$f" ] || { echo "FEHLER: $f fehlt nach dem Bau, der bisherige Stand bleibt. Protokoll: $ZIEL/bau.log"; exit 1; }
done
# Dateien im Ordner tauschen, nicht den Ordner: laufende Container haben ihn eingebunden
for f in valhalla_tiles.tar admins.sqlite valhalla.json; do mv -f "$BAU/$f" "$ZIEL/$f"; done
echo "fertig nach $(( SECONDS / 60 )) min: $ZIEL/valhalla_tiles.tar ($(du -h "$ZIEL/valhalla_tiles.tar" | cut -f1))"
echo "Laufende Container uebernehmen die Daten erst nach: docker compose restart valhalla riganalyzer"
