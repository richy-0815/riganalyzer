# Routing einrichten

Diese Anleitung bringt den Routenplaner auf deinem eigenen Server zum Laufen. Ihn brauchen auch die Navi-Apps [RigNavi für Android](https://github.com/richy-0815/rignavi-android) und [RigNavi für iPad und iPhone](https://github.com/richy-0815/rignavi-ios).

Die Routen rechnet [Valhalla](https://github.com/valhalla/valhalla), ein eigener Dienst neben dem RigAnalyzer. Er braucht vorbereitete Straßendaten, und die baust du aus OpenStreetMap-Auszügen selbst. Das Skript `werkzeuge/valhalla-bauen.sh` erledigt das.

## Was du brauchst

- Docker mit Compose, dazu `git` und `curl`
- einen Rechner mit x86- oder ARM-Prozessor (64 Bit)
- genug Platz und Arbeitsspeicher für dein Gebiet

| Gebiet | Download | Fertige Daten |
|---|---|---|
| Liechtenstein und Monaco | 4 MB | 6 MB |
| Deutschland, Alpen, Südfrankreich, Katalonien, Norditalien, Skandinavien | 12 GB | 12 GB |

Während des Baus liegen Auszüge, zusammengeführte Datei und Zwischenstände gleichzeitig auf der Platte. Rechne mit dem Vierfachen des Downloads. Für das große Gebiet reichen 8 GB Arbeitsspeicher mit drei Threads. Auf einem kleinen Server baust du besser auf einem anderen Rechner und kopierst das Ergebnis, der fertige Dienst selbst ist genügsam.

## 1. Gebiet wählen

Suche auf [download.geofabrik.de](https://download.geofabrik.de) die Regionen, durch die du fahren willst. Der Name ist der Teil der Adresse zwischen Server und `-latest.osm.pbf`, zum Beispiel `europe/austria` oder `europe/france/alsace`.

Nimm auch die Regionen dazwischen mit: Eine Route kann nur durch Gebiete führen, die in den Daten stecken. Fang für den ersten Versuch mit `europe/liechtenstein` an, das ist in einer Minute fertig.

## 2. Routing-Daten bauen

    git clone https://github.com/richy-0815/riganalyzer.git
    cd riganalyzer
    werkzeuge/valhalla-bauen.sh europe/liechtenstein

Mehrere Regionen gibst du hintereinander an:

    werkzeuge/valhalla-bauen.sh europe/austria europe/switzerland europe/liechtenstein

Danach liegen im Ordner `valhalla/`:

| Datei | Zweck |
|---|---|
| `valhalla_tiles.tar` | Straßennetz, auch Grundlage für Reisepakete |
| `admins.sqlite` | Grenzen, zum Beispiel für Tempolimits je Land |
| `valhalla.json` | Einstellungen für den Dienst |
| `auszuege/` | Downloads, bleiben für den nächsten Bau liegen und können gelöscht werden |
| `bau.log` | Protokoll des letzten Baus |

Umgebungsvariablen für das Skript:

- `ZIEL`: anderer Ausgabeordner
- `THREADS`: gleichzeitige Arbeitsschritte, Standard 3. Mehr geht schneller, braucht aber mehr Arbeitsspeicher.
- `VALHALLA_VERSION`: andere Version. Sie muss zur Version in der Compose-Datei passen.

Das Skript lädt außerdem die Datei `graph.lua` von Valhalla und passt sie an: Schilder mit zulässigem Gesamtgewicht (zum Beispiel 3,5 t in Frankreich) gelten dann als Gewichtsgrenze, und schwere Fahrzeuge werden um sie herumgeplant.

**Auf einem anderen Rechner gebaut?** Kopiere `valhalla_tiles.tar`, `admins.sqlite` und `valhalla.json` in den Ordner `valhalla/` auf dem Server.

## 3. Compose-Datei anpassen

    cp docker-compose.beispiel.yml docker-compose.yml

Diese Werte musst du an dein Gebiet anpassen:

| Variable | Bedeutung | Beispiel |
|---|---|---|
| `PUBLIC_RIG` | öffentliche Adresse deines Servers | `https://rig.example.org` |
| `OSM_REGIONS` | Regionen für die Auswertung, mit Komma getrennt. Der Container lädt und baut sie beim ersten Start selbst | `europe/austria,europe/switzerland` |
| `PLAN_AREA` | Name des Gebiets, wie er in der Oberfläche steht | `Österreich und Schweiz` |
| `PLAN_COUNTRIES` | Länderkürzel, die als „im Gebiet“ gelten | `at,ch,li` |
| `PLAN_VIEWBOX` | Rechteck, in dem die Ortssuche bevorzugt sucht: West, Nord, Ost, Süd | `5.9,49.1,17.2,45.8` |

`MAIL_OFF` und `REPORT` schalten den Mailversand ab. Mit eigenem Mailserver entfernst du beide Zeilen und setzt `SMTP_HOST`, `SMTP_PORT` und `MAIL_FROM`.

## 4. Starten und prüfen

    docker compose up -d --build
    docker compose exec riganalyzer python users.py add NAME rig

Der zweite Befehl legt einen Login an und zeigt einmalig das Passwort. Damit prüfst du das Routing:

    curl -u NAME http://127.0.0.1:8000/api/plan/status

Die Antwort muss `"ok":true` enthalten. Eine Testroute quer durch Liechtenstein:

    curl -u NAME -H 'Content-Type: application/json' \
      'http://127.0.0.1:8000/api/nav/route?h=3.0&w=2.3&l=7&t=3.5&ax=2&vmax=100&trailer=0&nomw=0' \
      -d '{"locations":[{"lat":47.141,"lon":9.521},{"lat":47.211,"lon":9.529}],"costing":"auto","format":"osrm"}'

Sie ist gut 10 km lang und beginnt mit `"code":"Ok"` oder enthält es. In einem anderen Gebiet nimmst du zwei eigene Punkte.

Der Container meldet anfangs noch „starting“, weil er im Hintergrund die OSM-Daten baut. Routen gehen schon vorher.

## 5. HTTPS davor

Der Container ist nur auf dem Server selbst erreichbar (`127.0.0.1:8000`). Für den Zugriff von außen stellst du einen Reverse-Proxy davor. Die Navi-Apps verlangen HTTPS mit gültigem Zertifikat. Mit [Caddy](https://caddyserver.com) genügt diese `Caddyfile`, das Zertifikat holt Caddy selbst:

    rig.example.org {
        reverse_proxy 127.0.0.1:8000
    }

Danach trägst du in RigNavi `https://rig.example.org` und den Login ein.

## Daten aktualisieren

OpenStreetMap ändert sich täglich, ein Bau alle ein bis drei Monate reicht. Rufe das Skript mit denselben Regionen noch einmal auf. Auszüge, die älter als eine Woche sind, lädt es neu. Der bisherige Stand bleibt in Betrieb, bis der neue fertig ist. Zum Übernehmen:

    docker compose restart valhalla riganalyzer

Während `riganalyzer` neu startet, brechen laufende Paket-Baue ab.

## Wenn etwas nicht geht

| Problem | Ursache und Lösung |
|---|---|
| Bau bricht ab, im Protokoll steht `Killed` | zu wenig Arbeitsspeicher: `THREADS=1` setzen, kleinere Regionen nehmen oder Docker mehr Speicher geben |
| „… bau gibt es schon“ | ein anderer Bau läuft, oder einer wurde hart abgebrochen. Läuft keiner mehr, den Ordner `valhalla/bau` löschen |
| `/api/plan/status` meldet `"ok":false` | `docker compose logs valhalla` ansehen. Meist fehlen die Dateien im Ordner `valhalla/`, oder die Version passt nicht zum Bau |
| Keine Route gefunden | Start, Ziel oder ein Stück dazwischen liegen außerhalb der gebauten Regionen, oder das Fahrzeug passt nirgends durch |
| Reisepaket scheitert | der Container sieht `/valhalla-data/valhalla_tiles.tar` nicht, oder es sind weniger als 8 GB frei (`PACKAGE_MIN_FREE_GB`) |

## Lizenz der Daten

Die Straßendaten stammen von OpenStreetMap und stehen unter der [ODbL](https://opendatacommons.org/licenses/odbl/). Gibst du sie oder Karten daraus weiter, nenne „© OpenStreetMap-Mitwirkende“.
