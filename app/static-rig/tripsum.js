/* Fahrplan-Zusammenfassung und spaete Ankuenfte (nur RigAnalyzer, Ticket #92 Stufe 1) – reine Funktionen fuer rig.js.
   Rechnet nichts neu: Liter aus dem Tankplan, Maut-Text aus Toll.trip(). Im Browser window.TripSum,
   in Node per require (tests/js/tripsum.test.cjs). */
(function (root) {
  const LATE_H = 16;   // Ankunft nach 16:00 – wie die rote Ampel im Fahrplan
  const int = (v) => Math.round(v).toLocaleString("de-DE");
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

  /** Kosten wie die Kachel „Diesel“: ["Diesel ≈ 312 €", "Maut ca. 85 €"]; ohne Literpreis kein Diesel-Eintrag. */
  function costParts(liters, price, tollTotal) {
    const out = [];
    if (price > 0 && liters > 0) out.push(`Diesel ≈ ${int(liters * price)} €`);
    if (tollTotal) out.push(`Maut ${tollTotal}`);
    return out;
  }

  /** Zeilen aus schedule() (rig.js): je Etappe ein Fahrtag; Standtage = Naechte − 1 an jedem Etappenziel ausser dem letzten. */
  function counts(rows) {
    const rest = rows.slice(0, -1).reduce((a, r) => a + Math.max((r.nights || 0) - 1, 0), 0);
    return { drive: rows.length, rest, km: rows.reduce((a, r) => a + (r.km || 0), 0) };
  }

  /** „3 Fahrtage · 2 Standtage · 1.234 km · Diesel ≈ 312 € · Maut ca. 85 €“ */
  function summary(rows, liters, price, tollTotal) {
    const c = counts(rows);
    return [plural(c.drive, "Fahrtag", "Fahrtage"), plural(c.rest, "Standtag", "Standtage"), `${int(c.km)} km`,
      ...costParts(liters, price, tollTotal)].join(" · ");
  }

  /** Etappen (1-basiert), die nach 16:00 ankommen. arr = Ankunft in Stunden ab Mitternacht. */
  function late(rows) {
    return rows.filter((r) => r.arr > LATE_H).map((r) => r.i + 1);
  }

  /** Warnsatz oder "" – „Etappe 2 und 4 kommen erst nach 16:00 an …“ */
  function lateText(rows) {
    const n = late(rows);
    if (!n.length) return "";
    const list = n.length === 1 ? `Etappe ${n[0]} kommt` : `Etappe ${n.slice(0, -1).join(", ")} und ${n[n.length - 1]} kommen`;
    return `${list} erst nach ${LATE_H}:00 an – Stell- und Campingplätze sind dann oft voll. `
      + "Früher losfahren, ein kleineres Tageslimit wählen oder eine Nacht dazwischen einplanen.";
  }

  const api = { LATE_H, costParts, counts, summary, late, lateText };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TripSum = api;
})(typeof window !== "undefined" ? window : globalThis);
