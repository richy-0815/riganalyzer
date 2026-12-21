/* Pass-Wintersperren (seit 0.58.0, #53): Urteil zum Tag der Durchfahrt.
   Paesse aus der Tabelle tragen den ueblichen Oeffnungszeitraum (open: ["MM-TT", "MM-TT"]) und einen Rand in Tagen –
   der Zeitraum schwankt je Jahr um Wochen, darum gibt es nur „vermutlich“. OSM-Zeitsperren („seasonal“) tragen
   die gesperrten Zeitraeume als „MM-TT..MM-TT,…“ und gelten genau. */
(function (root) {
  "use strict";
  const MON = ["Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sep.", "Okt.", "Nov.", "Dez."];
  const CUM = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];   // ohne Schalttag, reicht fuer Raender

  function doy(mmdd) {
    const [m, d] = String(mmdd).split("-").map(Number);
    return CUM[m - 1] + Math.min(d, 31);
  }
  /** "2027-05-28" oder "05-28" -> "28. Mai" */
  function dayText(s) {
    const p = String(s).split("-").map(Number);
    const [m, d] = p.length === 3 ? [p[1], p[2]] : p;
    return `${d}. ${MON[m - 1]}`;
  }
  const mmdd = (iso) => String(iso).slice(5, 10);
  /** liegt Tag t (1..365) im Bereich a..b, auch ueber den Jahreswechsel? */
  const inRange = (t, a, b) => (a <= b ? t >= a && t <= b : t >= a || t <= b);

  /** Pass aus der Tabelle: {v: "no"|"check"|"ok"|"unknown", text} */
  function verdict(p, when) {
    const [a, b] = (p.open || []).map(doy);
    const span = `meist offen ${dayText(p.open[0])} bis ${dayText(p.open[1])}`;
    if (!when) return { v: "unknown", text: `Wintersperre üblich, ${span} – 🗓️ Reisedatum setzen, dann prüfen wir den Tag` };
    const t = doy(mmdd(when)), m = p.margin ?? 21;
    if (t >= a + m && t <= b - m) return { v: "ok", text: `am ${dayText(when)} normalerweise offen (${span})` };
    if (t >= a - m && t < a + m) return { v: "check", text: `am ${dayText(when)} vielleicht noch gesperrt – Öffnung meist um den ${dayText(p.open[0])}, vorher Status prüfen` };
    if (t > b - m && t <= b + m) return { v: "check", text: `am ${dayText(when)} vielleicht schon gesperrt – Schließung meist um den ${dayText(p.open[1])}, vorher Status prüfen` };
    return { v: "no", text: `am ${dayText(when)} vermutlich gesperrt (Wintersperre, ${span})` };
  }

  /** "11-01..05-31,…" -> [["11-01","05-31"], …] */
  const ranges = (value) => String(value || "").split(",").filter(Boolean).map((r) => r.split(".."));

  /** OSM-Zeitsperre an einer Strasse: {v, text} */
  function seasonalVerdict(value, when) {
    const rs = ranges(value);
    const list = rs.map(([a, b]) => `${dayText(a)} bis ${dayText(b)}`).join(", ");
    if (!rs.length) return { v: "unknown", text: "zeitweise gesperrt" };
    if (!when) return { v: "unknown", text: `gesperrt ${list} – 🗓️ Reisedatum setzen, dann prüfen wir den Tag` };
    const t = doy(mmdd(when));
    const hit = rs.some(([a, b]) => inRange(t, doy(a), doy(b)));
    return hit ? { v: "no", text: `am ${dayText(when)} gesperrt (laut Karte ${list})` } : { v: "ok", text: `am ${dayText(when)} offen (gesperrt ${list})` };
  }

  const api = { verdict, seasonalVerdict, dayText, doy };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Passsperre = api;
})(typeof window !== "undefined" ? window : globalThis);
