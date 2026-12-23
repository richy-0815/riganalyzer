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

  /* Reisezeitraum (Ticket #92 Stufe 2): Start und Ende (ISO-Datum, Ende = Tag der Ankunft am Ziel bzw. zurück).
     rows[i].day = Tag der Abfahrt ab Start (0-basiert), rows[i].nights = Naechte am Etappenziel (letzte Zeile: Ziel). */
  const NIGHTS_MAX = 30;
  const dayNo = (iso) => (/^\d{4}-\d{2}-\d{2}$/.test(iso || "") ? Math.round(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)) / 864e5) : null);

  /** {span, used, free} in Tagen oder null (ohne Start/Ende oder Ende vor Start). free < 0: so viele Tage fehlen. */
  function period(start, end, rows) {
    const a = dayNo(start), b = dayNo(end);
    if (a === null || b === null || b < a || !rows.length) return null;
    const used = rows[rows.length - 1].day;   // Ankunft am Ziel an diesem Tag
    return { span: b - a, used, free: b - a - used };
  }

  /** Naechte je Etappenziel (ohne Ziel) nach dem Verteilen. how: "even" = freie Tage reihum auf alle Etappenziele,
      "one" = alle an Etappenziel `to` (Index), "cut" = fehlende Tage bei den laengsten Aufenthalten abziehen (nie unter 1). */
  function spread(rows, free, how, to = 0) {
    const n = rows.slice(0, -1).map((r) => Math.max(r.nights || 0, 0));
    if (!n.length || !free) return n;
    if (how === "cut") {
      for (let k = 0; k < -free; k++) {
        let best = -1;
        n.forEach((v, i) => { if (v > 1 && (best < 0 || v > n[best])) best = i; });
        if (best < 0) break;
        n[best]--;
      }
      return n;
    }
    if (free < 0) return n;
    if (how === "one") {
      const i = Math.min(Math.max(to | 0, 0), n.length - 1);
      n[i] = Math.min(n[i] + free, NIGHTS_MAX);
      return n;
    }
    for (let k = 0; k < free; k++) {   // reihum, wer am wenigsten hat zuerst
      let best = 0;
      n.forEach((v, i) => { if (v < n[best]) best = i; });
      if (n[best] >= NIGHTS_MAX) break;
      n[best]++;
    }
    return n;
  }

  /** Satz zum Reisezeitraum */
  function periodText(p) {
    if (!p) return "";
    const tage = (k) => plural(k, "Tag", "Tage");
    if (p.free > 0) return `${tage(p.span)} Reisezeit, davon ${tage(p.used)} bis zur Ankunft am Ziel – ${p.free === 1 ? "1 Tag ist" : `${p.free} Tage sind`} noch frei für Standtage.`;
    if (p.free === 0) return `${tage(p.span)} Reisezeit – passt genau.`;
    return `Es fehlen ${tage(-p.free)}: Die Reise braucht ${tage(p.used)}, bis zum Ende sind es nur ${tage(p.span)}. Weniger Standtage, ein größeres Tageslimit oder ein späteres Ende.`;
  }

  const api = { LATE_H, costParts, counts, summary, late, lateText, period, spread, periodText };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TripSum = api;
})(typeof window !== "undefined" ? window : globalThis);
