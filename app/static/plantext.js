/* Kleine Text-Helfer fuer den Routenplaner (planner.js, Ride + Rig) – im Browser window.PlanText,
   in Node per require (tests/js/plantext.test.cjs). */
(function (root) {
  // Fahrzeit wie in der Planer-Anzeige: 654 -> "10:54 h"
  const hm = (min) => `${Math.floor(min / 60)}:${String(Math.round(min % 60)).padStart(2, "0")} h`;

  // Zeitunterschied der Varianten: unter 60 Minuten „+25 min“, ab 60 wie die Fahrzeit „+10:54 h“
  function signedTime(dm) {
    const n = Math.round(dm);
    const sign = n > 0 ? "+" : n < 0 ? "−" : "±";
    const a = Math.abs(n);
    return a >= 60 ? `${sign}${hm(a)}` : `${sign}${a} min`;
  }

  // Punkt-Namen. custom = selbst vergeben (bleibt beim Verschieben, wird nie durch Vorschlaege ersetzt),
  // auto = Vorschlag aus /api/place (wird nach dem Verschieben neu ermittelt).
  const NAME_MAX = 60;
  const coords = (p) => `${p.lat.toFixed(4)}, ${p.lon.toFixed(4)}`;
  const label = (p) => p.name || coords(p);
  function rename(p, text) {
    const v = String(text == null ? "" : text).replace(/\s+/g, " ").trim().slice(0, NAME_MAX);
    delete p.auto;
    if (v) { p.name = v; p.custom = true; } else { p.name = ""; delete p.custom; }
    return p;
  }
  // nach dem Verschieben: eigener Name bleibt, alles andere (Vorschlag, Suchtreffer) passt nicht mehr zum Ort
  function afterMove(p) {
    if (!p.custom) { p.name = ""; delete p.auto; }
    return p;
  }
  // Vorschlag nur in einen noch namenlosen, nicht selbst benannten Punkt uebernehmen
  function applySuggestion(p, name) {
    if (!name || p.custom || p.name) return false;
    p.name = String(name).slice(0, NAME_MAX); p.auto = true;
    return true;
  }
  // Name fuer Navi/Tour-Stopps: Suchtreffer nur bis zum ersten Komma („Wetzlar, Hessen, …“), eigene Namen ganz
  const stopName = (p) => (!p.name ? "" : p.custom ? p.name : p.name.split(",")[0]);

  /* Variante eines Abschnitts uebernehmen (Rig, seit 0.67.0, Ticket #85) -> neue Punktliste; alle anderen Abschnitte
     bleiben unveraendert. apply = {section: [a, b], order: [{keep: k} | {lat, lon, heading}]} setzt die Punkte zwischen
     a und b neu (keep k = k-ter bisheriger Punkt im Abschnitt), oder {section, mode} stellt nur diesen Abschnitt um.
     mode an einem Punkt gilt fuer den Weg BIS zu ihm – ein neuer Zwischenpunkt erbt ihn vom naechsten alten Punkt. */
  function applyVariant(pts, apply, name) {
    // ganze Reise aus mehreren Abschnitten (0.69.0): der Server liefert die Teile von hinten nach vorn – so verschieben
    // neue Zwischenpunkte keine Punkte, die noch dran sind
    if (apply.parts) return apply.parts.reduce((acc, part) => applyVariant(acc, part, name), pts);
    const [a, b] = apply.section;
    if (apply.mode) return pts.map((p, i) => (i > a && i <= b ? { ...p, mode: apply.mode } : p));
    const inner = apply.order.map((x) => ("keep" in x ? pts[a + x.keep]
      : { lat: x.lat, lon: x.lon, heading: x.heading, name, stop: false, via: true }));
    for (let i = inner.length - 1, next = pts[b]; i >= 0; i--) {
      if (inner[i].via) {
        const p = { ...inner[i] };
        delete p.via;
        if (next.mode) p.mode = next.mode;
        inner[i] = p;
      } else next = inner[i];
    }
    return [...pts.slice(0, a + 1), ...inner, ...pts.slice(b)];
  }

  // Route bevorzugen (0.70.0): Werte wie planner.PREFERS, Beschriftung wie im Auswahlfeld
  const PREFERS = ["std", "fast", "short", "eco", "balanced"];
  const PREFER_LABEL = { std: "Standard", fast: "Schnellste", short: "Kürzeste", eco: "Spritsparend", balanced: "Ausgewogen" };
  /* Antwort der Planung mit gesetzten/entfernten automatischen Zwischenpunkten (auto) uebernehmen: die eigenen
     Punkte bleiben dieselben Objekte (mit Platz-/POI-Angaben, die nicht zum Server gehen), in derselben Reihenfolge. */
  function mergeAuto(pts, server) {
    const own = pts.filter((p) => !p.auto);
    let k = 0;
    const out = server.map((q) => (q.auto ? { ...q } : own[k++]));
    return k === own.length && out.every(Boolean) ? out : pts;   // passt nicht zusammen -> nichts aendern
  }

  /* Umfahren (0.81.0): in welchem Teilstueck der Planung liegt eine Stelle? Naechster Punkt der Linie [[lat, lon]],
     km bis dorthin entlang der Linie, dann das Leg ({km, to}) dazu -> dessen to (Punkt-Index) oder null. */
  function legAt(line, legs, lat, lon) {
    if (!line || line.length < 1 || !legs || !legs.length) return null;
    const kx = Math.cos((lat * Math.PI) / 180);
    const d2 = (p) => ((p[0] - lat) * 111.2) ** 2 + ((p[1] - lon) * 111.2 * kx) ** 2;
    let best = 0;
    for (let i = 1; i < line.length; i++) if (d2(line[i]) < d2(line[best])) best = i;
    let km = 0;
    for (let i = 1; i <= best; i++) {
      const a = line[i - 1], b = line[i], k = Math.cos((a[0] * Math.PI) / 180);
      km += Math.hypot((b[0] - a[0]) * 111.2, (b[1] - a[1]) * 111.2 * k);
    }
    let sum = 0;
    for (const l of legs) { sum += l.km; if (km <= sum) return l.to; }
    return legs[legs.length - 1].to;
  }

  /** Vergleich nach „Land meiden“ (0.84.0): „ohne Schweiz: +276 km, +4:24 h, −42 € Maut“. toll = {eur, chf} Unterschied, optional. */
  function countryDiff({ names, km, min, toll }) {
    const sg = (v, unit, dig = 0) => {
      const a = Math.abs(v).toLocaleString("de-DE", { maximumFractionDigits: dig });
      return a === "0" ? null : `${v > 0 ? "+" : "−"}${a} ${unit}`;
    };
    const who = names.length > 1 ? `${names.slice(0, -1).join(", ")} und ${names[names.length - 1]}` : names[0];
    const money = toll ? [sg(toll.eur, "€"), sg(toll.chf, "CHF", 2)].filter(Boolean).join(" und ") : "";
    return `ohne ${who}: ${sg(km, "km") || "±0 km"}, ${signedTime(min)}${toll ? `, ${money ? `${money} Maut` : "Maut gleich"}` : ""}`;
  }

  // Anfahrt vor eine fertige Tour haengen (Katalog, #97): neuer Start davor. Der alte Start wird ab APPROACH_KM Luftlinie zum
  // Etappen-Ende (Nacht), sonst zum Zwischenpunkt; liegt der neue Start praktisch dort, ersetzt er ihn.
  const APPROACH_KM = 100, SAME_KM = 3, MAX_POINTS = 25;
  function withApproach(pts, start) {
    const list = pts.map((p) => ({ ...p })), a = list[0];
    if (!a) return [start];
    const rad = Math.PI / 180, dx = (start.lon - a.lon) * Math.cos((start.lat + a.lat) / 2 * rad), dy = start.lat - a.lat;
    const km = Math.hypot(dx, dy) * 111.2;
    if (km <= SAME_KM) return [{ ...a, ...start }, ...list.slice(1)];
    if (list.length >= MAX_POINTS) return list;
    if (km > APPROACH_KM) list[0] = { ...a, stop: true, nights: a.nights || 1 };
    return [{ ...start }, ...list];
  }

  const api = { withApproach, countryDiff, hm, signedTime, NAME_MAX, coords, label, rename, afterMove, applySuggestion, stopName, applyVariant,
    PREFERS, PREFER_LABEL, mergeAuto, legAt };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.PlanText = api;
})(typeof window !== "undefined" ? window : globalThis);
