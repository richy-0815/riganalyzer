/* Punktliste im Planer (RigAnalyzer, seit 0.77.0, Ticket #115) – reine Funktionen, im Browser window.PunktListe.
   Die Liste gliedert sich in Etappen (Grenze = Nacht-Punkt); jeder Punkt zeigt zugeklappt nur eine kurze
   Zusammenfassung, die Einstellungen stehen im aufgeklappten Punkt (planner.js). */
(function (root) {
  "use strict";

  /** Art eines Punkts: start | ziel | night | pause | pass (Start/Ziel sind nie Nacht) */
  function kind(p, i, n) {
    if (i === 0) return "start";
    if (i === n - 1) return "ziel";
    if (p.stop) return "night";
    return (p.stay || 0) > 0 ? "pause" : "pass";
  }

  /** Etappen [{n, from, to, first}]: from = Start bzw. Nacht-Punkt davor, to = Nacht-Punkt bzw. Ziel,
      first = erster Punkt, der unter der Kopfzeile steht. Ohne Nacht-Punkt keine Etappen (einfache Strecke). */
  function stages(pts) {
    if (pts.length < 2) return [];
    const out = [];
    let a = 0;
    for (let i = 1; i < pts.length; i++) {
      if (i === pts.length - 1 || pts[i].stop) {
        out.push({ n: out.length + 1, from: a, to: i, first: out.length ? a + 1 : 0 });
        a = i;
      }
    }
    return out.length > 1 ? out : [];
  }

  /** Etappe, unter der Punkt i steht (der Nacht-Punkt gehoert zur Etappe, die er beendet) */
  function stageOf(st, i) {
    return st.find((s) => i >= s.first && i <= s.to) || null;
  }

  /** km und Minuten einer Etappe aus den Abschnitten der letzten Planung ({km, min, to}) */
  function stageStats(s, legs) {
    const sel = (legs || []).filter((l) => l.to > s.from && l.to <= s.to);
    if (!sel.length) return null;
    return { km: Math.round(sel.reduce((a, l) => a + l.km, 0) * 10) / 10, min: sel.reduce((a, l) => a + l.min, 0) };
  }

  /** Kurze Angaben fuer die zugeklappte Zeile. o.fmt: Minuten -> Text, o.legOff: Abschnitt bis hier ohne Autobahn
      (nur wenn er vom Schalter oben abweicht) */
  function summary(p, i, n, o) {
    const out = [], k = kind(p, i, n);
    if (k === "night") {
      const nn = Number.isInteger(p.nights) ? p.nights : 1;
      out.push(`🛏 ${nn} ${nn === 1 ? "Nacht" : "Nächte"}`);
    }
    if (k === "pause") out.push(`⏱ ${o.fmt(p.stay)}`);
    if ((k === "start" || k === "night") && p.night_hours != null) out.push(p.night_hours === 0 ? "🌙 aus" : `🌙 ${p.night_hours} h`);
    if (o.legOff != null && i > 0) out.push(o.legOff ? "ohne Autobahn" : "mit Autobahn");
    return out;
  }

  const api = { kind, stages, stageOf, stageStats, summary };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.PunktListe = api;
})(typeof window !== "undefined" ? window : globalThis);
