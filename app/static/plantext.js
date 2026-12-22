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

  const api = { hm, signedTime, NAME_MAX, coords, label, rename, afterMove, applySuggestion, stopName, applyVariant,
    PREFERS, PREFER_LABEL, mergeAuto };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.PlanText = api;
})(typeof window !== "undefined" ? window : globalThis);
