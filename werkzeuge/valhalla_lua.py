#!/usr/bin/env python3
"""Valhallas graph.lua fuer den Kachelbau anpassen (0.81.0): maxweightrating (zulaessiges Gesamtgewicht, z. B. das
franzoesische 3,5-t-Schild) zaehlt wie maxweight – Valhalla liest sonst nur maxweight, die Rig-Pruefung beides.
Aufruf: valhalla_lua.py <graph.lua> <ziel> – bricht ab, wenn die erwartete Zeile nicht genau einmal vorkommt
(neue Valhalla-Version: dann hier nachziehen statt still ohne Fix zu bauen)."""

import re
import sys

LINE = re.compile(r'^([ \t]*)kv\["maxweight"\] = normalize_weight\(kv\["maxweight"\]\)[ \t]*$', re.M)


def patch(src):
    hits = LINE.findall(src)
    if len(hits) != 1:
        raise ValueError(f"erwartete maxweight-Zeile {len(hits)}x gefunden statt 1x")
    ind = hits[0]
    extra = (f'\n{ind}local rw = normalize_weight(kv["maxweightrating"])'
             f'\n{ind}if rw and (not kv["maxweight"] or rw < kv["maxweight"]) then kv["maxweight"] = rw end')
    return LINE.sub(lambda m: m.group(0) + extra, src, count=1)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Aufruf: valhalla_lua.py <graph.lua> <ziel>")
    with open(sys.argv[1], encoding="utf-8") as f:
        src = f.read()
    try:
        out = patch(src)
    except ValueError as e:
        sys.exit(f"FEHLER: {e}")
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        f.write(out)
