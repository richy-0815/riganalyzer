# Fremde Bestandteile

Der eigene Code steht unter der GNU Affero General Public License v3.0 (`LICENSE`). Diese Teile stammen von anderen und behalten ihre Lizenz:

| Pfad | Herkunft | Lizenz |
|---|---|---|
| `app/static/vendor/leaflet/` | [Leaflet](https://leafletjs.com) | BSD-2-Clause |
| `navistyle/hell.json`, `navistyle/dunkel.json` | erzeugt mit [Protomaps basemaps](https://github.com/protomaps/basemaps) | BSD-3-Clause |
| `navistyle/fonts/` | Noto Sans aus [protomaps/basemaps-assets](https://github.com/protomaps/basemaps-assets) | SIL Open Font License 1.1 |
| `navistyle/sprites/` | [protomaps/basemaps-assets](https://github.com/protomaps/basemaps-assets) | siehe dort |
| `app/geo/nuts3_fr.json` | Eurostat GISCO, NUTS | © EuroGeographics für die Verwaltungsgrenzen |
| `app/geo/grenzen.json` | [OpenStreetMap](https://www.openstreetmap.org/copyright), gebaut mit `werkzeuge/grenzen-bauen.py` | ODbL 1.0 |
| `app/geo/meteoalarm_areas.json` | [Meteoalarm](https://meteoalarm.org) (EUMETNET) | siehe dort |

Zur Laufzeit nutzt die App Daten Dritter (u. a. OpenStreetMap © OpenStreetMap-Mitwirkende, ODbL; Copernicus DEM;
Tankerkönig CC BY 4.0). Die Bedingungen der jeweiligen Dienste gelten für den Betrieb.
