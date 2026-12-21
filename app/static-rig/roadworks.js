/* Autobahn-Baustellen (RigAnalyzer, seit 0.61.0, #59): Urteil je Baustelle gegen Fahrzeugbreite und Reisedatum.
   Daten vom Server (/api/nav/incidents, Feld „roadworks“, Quelle Autobahn-API des Bundes):
   width = „Maximale Durchfahrtsbreite“ (Gesamtbreite der Engstelle), lanes = eigene Fahrstreifen,
   split = eigene Streifen auf zwei Gruppen verteilt (Ueberleitung 3+1/4+0).
   Die Breite des linken Streifens steht NICHT in den Daten. Bei Ueberleitung und bei verengten Streifen (Breite je
   Streifen < 3,25 m, z. B. 2 Streifen auf 6 m) ist links meist ein Breiten-Schild – je Baustelle 2,00, 2,10 oder 2,20 m.
   Darum nur „wahrscheinlich“ und ein Bereich statt eines festen Werts (#59, RigNavi #11).
   Reine Funktionen, im Browser window.Roadworks, in Node per require. */
(function (root) {
  "use strict";
  const MIRROR = 0.6;   // Spiegel beidseits + etwas Luft
  const LEFT_LANE_MIN = 2.0;   // haeufigstes Schild links
  const LEFT_LANE_MAX = 2.2;   // breitestes uebliches Schild links
  const NARROW_LANE = 3.25;    // Breite je Streifen darunter = verengt
  const fmt = (n, d = 2) => String(Math.round(n * 10 ** d) / 10 ** d).replace(".", ",");
  const de = (iso) => (iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.` : "");

  /** Gilt die Baustelle am Tag `when` (ISO) – ohne Datum: nur die aktuell gueltigen */
  function activeOn(rw, when) {
    if (!when) return !rw.future;
    if (rw.from && when < rw.from) return false;
    if (rw.to && when > rw.to) return false;
    return true;
  }

  /** Linker Streifen vermutlich breitenbeschraenkt: "split" (uebergeleitet), "narrow" (verengt) oder null */
  function leftLimit(rw) {
    if (rw.split) return "split";
    if (rw.lanes >= 2 && rw.width / rw.lanes < NARROW_LANE) return "narrow";
    return null;
  }

  /** -> null (unwichtig/nicht am Tag) oder {sev: "amber"|"info", title, text} */
  function verdict(rw, veh, when) {
    if (!rw || rw.width == null || !activeOn(rw, when)) return null;
    const vw = Number(veh && veh.width) || 2.3;
    const extra = [rw.speed ? `max. ${rw.speed} km/h` : "", rw.length ? String(rw.length).replace(/(\d)\.(\d)/, "$1,$2") : "",
      rw.to ? `${rw.short ? "am" : "bis"} ${de(rw.to)}` : "", rw.dir ? `Richtung ${rw.dir.replace(/^.*->\s*/, "")}` : ""]
      .filter(Boolean).join(" · ");
    const tail = extra ? ` · ${extra}` : "";
    if (rw.width < vw + MIRROR) {
      return { sev: "amber", title: `Enge Baustelle: ${fmt(rw.width)} m`,
        text: `Nur ${fmt(rw.width)} m Durchfahrtsbreite, euer Fahrzeug ${fmt(vw)} m ohne Spiegel – langsam und mittig${tail}` };
    }
    const left = leftLimit(rw);
    if (left && vw > LEFT_LANE_MIN) {
      const title = left === "split" ? "Baustelle: Fahrstreifen aufgeteilt" : "Baustelle: Fahrstreifen verengt";
      const m2 = (n) => n.toFixed(2).replace(".", ",");
      const range = `${m2(LEFT_LANE_MIN)}–${m2(LEFT_LANE_MAX)} m`;
      if (vw > LEFT_LANE_MAX) {
        return { sev: "amber", title,
          text: `Linker Streifen meist nur bis ${range} Breite – rechts bleiben (wahrscheinlich, Schilder beachten)${tail}` };
      }
      return { sev: "info", title,
        text: `Linker Streifen meist nur bis ${range} Breite – euer Fahrzeug ${fmt(vw)} m kann passen, Schild beachten${tail}` };
    }
    if (rw.lanes === 1 && rw.width < 3.5) {
      return { sev: "info", title: `Baustelle einspurig: ${fmt(rw.width)} m`, text: `Kein Überholen, Platz für euch reicht${tail}` };
    }
    return null;
  }

  /** Stuetzpunkte der Route fuer die Anfrage: [[lat, lon], …], hoechstens max, Anfang und Ende immer dabei */
  function samplePoints(segments, max = 3000) {
    const all = [];
    for (const s of segments || []) for (const c of s.c || []) all.push(c);
    if (all.length <= max) return all.map((c) => [c[0], c[1]]);
    const step = (all.length - 1) / (max - 1);
    const out = [];
    for (let i = 0; i < max; i++) { const c = all[Math.round(i * step)]; out.push([c[0], c[1]]); }
    return out;
  }

  const api = { MIRROR, LEFT_LANE_MIN, LEFT_LANE_MAX, NARROW_LANE, activeOn, leftLimit, verdict, samplePoints };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Roadworks = api;
})(typeof window !== "undefined" ? window : globalThis);
