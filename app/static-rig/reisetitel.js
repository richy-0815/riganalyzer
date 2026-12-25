/* Ueberschrift der Reise (nur RigAnalyzer): eigener Tourname > „Rundreise <fernstes Ziel>“ > Name aus Planer/GPX.
   Reine Anzeige – der gespeicherte Name bleibt, daran haengen Datum und Naechte der Reise (rig.js tripKey).
   Im Browser window.ReiseTitel, in Node per require (tests/js/reisetitel.test.cjs). */
(function (root) {
  const LOOP_KM = 2;   // Start und Ziel hoechstens so weit auseinander = Rundreise

  function dist(a, b) {
    const R = Math.PI / 180, s = Math.sin((b.lat - a.lat) * R / 2), t = Math.sin((b.lon - a.lon) * R / 2);
    return 12742 * Math.asin(Math.sqrt(s * s + Math.cos(a.lat * R) * Math.cos(b.lat * R) * t * t));
  }
  const isLoop = (pts) => !!pts && pts.length > 2 && dist(pts[0], pts[pts.length - 1]) <= LOOP_KM;

  /** „A – A“: automatischer Name einer Rundreise */
  const sameEnds = (name) => /^(.+) – \1$/.test((name || "").trim());

  /** Name des Zwischenstopps, der per Luftlinie am weitesten vom Start liegt; Uebernachtungen gehen vor Wegpunkten. */
  function farthest(pts) {
    const mid = pts.slice(1, -1), nights = mid.filter((p) => p.stop);
    const pool = (nights.length ? nights : mid.filter((p) => !p.auto)).filter((p) => p.name);
    let best = null, max = -1;
    for (const p of pool) {
      const d = dist(pts[0], p);
      if (d > max) { max = d; best = p; }
    }
    return best ? best.name : "";
  }

  /** Laender in Reihenfolge der Fahrt; bei einer Rundreise ohne das Startland, wenn es noch andere gibt. */
  function countries(list, loop) {
    const names = [...(list || [])].sort((a, b) => (a.stage || 0) - (b.stage || 0) || (a.enter_km || 0) - (b.enter_km || 0))
      .map((c) => c.name || c.cc).filter(Boolean);
    return loop && names.length > 1 ? names.slice(1) : names;
  }

  /** o = {name: Name der Route, own: Name der gespeicherten Tour, pts: Planer-Punkte oder null, countries} */
  function title(o) {
    const own = (o.own || "").trim(), name = o.name || "";
    if (own && own !== name && !sameEnds(own)) return own;
    // ohne Planer-Punkte (hochgeladene GPX) nur „A – A“ ersetzen – ein echter Name aus der Datei bleibt
    if (!(o.pts ? isLoop(o.pts) : sameEnds(name))) return name;
    const goal = (o.pts && farthest(o.pts)) || countries(o.countries, true).slice(0, 3).join(" · ");
    return goal ? `Rundreise ${goal}` : "Rundreise";
  }

  /** Dateiname ohne Endung: „Rundreise-Verdon“ */
  const fileName = (t) => t.replace(/[^\wäöüÄÖÜßÀ-ɏ -]+/g, "").trim().replace(/\s+/g, "-") || "geplante-route";

  const api = { isLoop, sameEnds, farthest, countries, title, fileName };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.ReiseTitel = api;
})(typeof window !== "undefined" ? window : globalThis);
