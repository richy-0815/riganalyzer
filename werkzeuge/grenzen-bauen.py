#!/usr/bin/env python3
"""Baut app/geo/grenzen.json: je Land des Planungsgebiets die vereinfachte Flaeche und alle Grenzuebergaenge (0.84.0, #95).

„Land meiden“ sperrt im Routing nicht die ganze Flaeche – Valhalla braucht dafuer ueber 1 GB je Anfrage und stuerzt ab –,
sondern nur kleine Kaesten dort, wo eine Strasse oder Faehre die Grenze kreuzt.

    python3 werkzeuge/grenzen-bauen.py gebiet.osm.pbf            # Kartenauszug des Planungsgebiets (vom Valhalla-Bau)
    python3 werkzeuge/grenzen-bauen.py gebiet.osm.pbf --neu      # Laenderflaechen neu laden (sonst aus dem Arbeitsordner)

Braucht shapely, pyyaml und osmium-tool. Laenderflaechen: Nominatim (OpenStreetMap, ODbL), eine Anfrage je Land.
Nach jeder groesseren Kartenerneuerung oder neuen Laendern im Planungsgebiet neu bauen, sonst fehlen neue Uebergaenge."""
import argparse
import collections
import datetime
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import shapely
import yaml
from shapely import STRtree
from shapely.geometry import LineString, box, mapping, shape

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EUROPA = box(-12, 35, 45, 72)      # ohne Ueberseegebiete
ROADS = "motorway,trunk,primary,secondary,tertiary,motorway_link,trunk_link,primary_link,secondary_link,tertiary_link," \
        "unclassified,residential,living_street,service,track,road"
BAND = 0.01                        # Grad um die Grenze, aus denen Strassen gelesen werden (weit genug fuer lange gerade Stuecke)
FLAECHE_TOL = 0.001                # ~100 m: reicht fuer „liegt der Punkt im Land?“


def flaeche(cc, ordner, neu):
    pfad = os.path.join(ordner, f"{cc}.json")
    if neu or not os.path.exists(pfad):
        q = urllib.parse.urlencode({"country": cc, "countrycodes": cc, "featureType": "country", "format": "geojson",
                                    "polygon_geojson": 1, "limit": 1, "accept-language": "de"})
        req = urllib.request.Request("https://nominatim.openstreetmap.org/search?" + q, headers={"User-Agent": "border-data-script/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r, open(pfad, "wb") as f:  # noqa: S310 – feste https-Quelle
            f.write(r.read())
        time.sleep(1.5)
    with open(pfad, encoding="utf-8") as f:
        d = json.load(f)["features"][0]
    return d["properties"]["name"], shapely.make_valid(shape(d["geometry"])).intersection(EUROPA)


def strassen(pbf, grenzen, ordner):
    """Strassen im Band um alle Grenzen, dazu alle Faehren -> [(LineString, tags)]. Faehren kommen aus dem ganzen Auszug:
    zwischen den Haefen haben sie oft keinen Punkt nahe der Grenze und fehlten im Band (Puttgarden–Rødby)."""
    band = shapely.union_all([g.simplify(0.002).boundary.buffer(BAND, quad_segs=1) for g in grenzen]).simplify(0.001)
    def pfad(n):
        return os.path.join(ordner, n)

    def osmium(*cmd):
        subprocess.run(["osmium", cmd[0], "--overwrite", *cmd[1:]], check=True, stdout=subprocess.DEVNULL)  # noqa: S603,S607 – nur osmium, Argumente aus dem Skript

    def lesen(n):
        osmium("export", "-f", "geojsonseq", "-x", "print_record_separator=false", "--geometry-types=linestring",
               "-o", pfad(n + ".geojsonseq"), pfad(n + ".osm.pbf"))
        with open(pfad(n + ".geojsonseq"), encoding="utf-8") as f:
            return [(shape(d["geometry"]), d["properties"]) for d in map(json.loads, f)]

    def nur_strassen():
        with open(pfad("band.geojson"), "w", encoding="utf-8") as f:
            json.dump({"type": "Feature", "properties": {}, "geometry": mapping(band)}, f)
        osmium("extract", "-s", "complete_ways", "-p", pfad("band.geojson"), "-o", pfad("band.osm.pbf"), pbf)
        osmium("tags-filter", "-o", pfad("strassen.osm.pbf"), pfad("band.osm.pbf"), f"w/highway={ROADS}")
        return lesen("strassen")

    def faehren():
        osmium("tags-filter", "-o", pfad("faehren.osm.pbf"), pbf, "w/route=ferry")
        return [x for x in lesen("faehren") if not x[1].get("highway")]

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(nur_strassen), pool.submit(faehren)
        return a.result() + b.result()


def uebergaenge(g, linien, baum):
    teile = []
    for ring in shapely.get_parts(g.boundary):
        k = list(ring.coords)
        teile += [LineString(k[i:i + 20]) for i in range(0, len(k) - 1, 19)]
    treffer = collections.defaultdict(list)
    for t, i in zip(*baum.query(teile, predicate="intersects")):
        treffer[i].append(teile[t])
    shapely.prepare(g)
    out = set()
    for i, ts in treffer.items():
        linie, tags = linien[i]
        if tags.get("route") == "ferry" and not tags.get("highway"):
            # Faehre nur sperren, wenn sie im Land an- oder ablegt – Kiel–Oslo quert nur daenische Gewaesser
            a, b = (shapely.contains_xy(g, *linie.coords[k]) for k in (0, -1))
            if a == b:
                continue
        for t in ts:
            for p in shapely.get_parts(linie.intersection(t)):
                q = p if p.geom_type == "Point" else p.representative_point()
                out.add((round(q.x, 4), round(q.y, 4)))
    return sorted(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pbf")
    ap.add_argument("--neu", action="store_true")
    ap.add_argument("--ordner", default=os.path.expanduser("~/grenzen-rideanalyzer"))
    ap.add_argument("--stand", default=None, help="Datum des Kartenauszugs (sonst Dateidatum)")
    a = ap.parse_args()
    os.makedirs(a.ordner, exist_ok=True)
    with open(os.path.join(REPO, "plan-regionen.yml"), encoding="utf-8") as f:
        ccs = yaml.safe_load(f)["rideanalyzer_plan_countries"].split(",")
    laender = {cc.upper(): flaeche(cc, a.ordner, a.neu) for cc in ccs}
    linien = strassen(a.pbf, [g for _, g in laender.values()], a.ordner)
    baum = STRtree([x for x, _ in linien])
    out = {}
    for cc, (name, g) in laender.items():
        x = uebergaenge(g, linien, baum)
        teile = [t for t in shapely.get_parts(g.simplify(FLAECHE_TOL)) if t.geom_type == "Polygon"]
        out[cc] = {"name": name, "poly": [[[round(lon, 4), round(lat, 4)] for lon, lat in t.exterior.coords] for t in teile],
                   "x": [list(p) for p in x]}
        print(f"{cc} {name}: {len(x)} Übergänge, {sum(map(len, out[cc]['poly']))} Punkte Fläche")
    stand = a.stand or datetime.date.fromtimestamp(os.path.getmtime(a.pbf)).isoformat()
    with open(os.path.join(REPO, "app", "geo", "grenzen.json"), "w", encoding="utf-8") as f:
        json.dump({"stand": stand, "source": "© OpenStreetMap-Mitwirkende (ODbL)", "countries": out}, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


if __name__ == "__main__":
    main()
