#!/bin/bash
# Tauscht auf dem Server die Routing-Daten (DEST/valhalla-new -> DEST/valhalla), startet Valhalla neu und prueft es.
# Bei Fehler zurueck auf den alten Stand. Aufruf von werkzeuge/valhalla-mac.sh ueber SSH:
#
#   ssh HOST bash -s -- DEST < werkzeuge/valhalla-tausch.sh
#
# Wichtig: Docker bindet beim Containerstart den Ordner selbst ein, nicht seinen Pfad. Container mit /valhalla-data
# (Rig: Reisepakete schneiden den Streifen aus der Tar-Datei) saehen nach dem Tausch weiter den alten, danach
# geloeschten Ordner („No such file or directory: /valhalla-data/valhalla_tiles.tar“, 12/2026). Deshalb werden sie
# nach erfolgreichem Tausch ebenfalls neu gestartet – laufende Paket-Baue brechen dabei ab.
set -euo pipefail
DEST="${1:?Zielordner fehlt}"
PAUSE="${TAUSCH_PAUSE:-5}"
VERSUCHE="${TAUSCH_VERSUCHE:-30}"

# Laufende Container, die /valhalla-data eingebunden haben
nutzer() {
  local c m
  for c in $(docker ps --format '{{.Names}}'); do
    m=" $(docker inspect -f '{{range .Mounts}}{{.Destination}} {{end}}' "$c") "
    [[ "$m" == *" /valhalla-data "* ]] && echo "$c"
  done
  return 0
}

cd "$DEST"
chmod 644 valhalla-new/*
rm -rf valhalla-old
if [ -d valhalla ]; then mv valhalla valhalla-old; fi
mv valhalla-new valhalla
docker restart rideanalyzer-valhalla >/dev/null
ok=0
for _ in $(seq 1 "$VERSUCHE"); do
  sleep "$PAUSE"
  if docker exec rideanalyzer python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://valhalla:8002/status', timeout=5).status == 200 else 1)" 2>/dev/null; then ok=1; break; fi
done
if [ "$ok" != 1 ]; then
  # Die App-Container haengen noch am alten Ordner (nur umbenannt, gleich zurueckbenannt): kein Neustart noetig
  echo "   FEHLER: Valhalla antwortet nicht – alter Stand zurueck."
  rm -rf valhalla-bad; mv valhalla valhalla-bad
  if [ -d valhalla-old ]; then mv valhalla-old valhalla; fi
  docker restart rideanalyzer-valhalla >/dev/null; exit 1
fi
echo "   Valhalla antwortet – neuer Stand ist aktiv."

fehlt=0
for c in $(nutzer); do
  echo "   $c neu starten (sieht sonst den alten Ordner)"
  docker restart "$c" >/dev/null
  sieht=0
  for _ in $(seq 1 "$VERSUCHE"); do
    if docker exec "$c" test -s /valhalla-data/valhalla_tiles.tar 2>/dev/null; then sieht=1; break; fi
    sleep "$PAUSE"
  done
  [ "$sieht" = 1 ] || { echo "   FEHLER: $c sieht /valhalla-data/valhalla_tiles.tar nicht."; fehlt=1; }
done
rm -rf valhalla-old
du -sh valhalla
exit "$fehlt"
