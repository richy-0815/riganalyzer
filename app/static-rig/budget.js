/* Reisebudget (nur RigAnalyzer, Ticket #96) – reine Funktionen für rig.js.
   Rechnet nichts doppelt: Liter aus dem Tankplan, Maut aus Toll.trip(), Nächte aus dem Fahrplan. Ergebnis ist
   eine Spanne „von–bis“ je Posten, ohne Verpflegung. Im Browser window.Budget, in Node per require
   (tests/js/budget.test.cjs). */
(function (root) {
  // Standardpreise je Nacht (Womo + 2 Personen, Neben- bis Hauptsaison) – im Budget änderbar
  const RATES = { caravan_site: [12, 25], camp_site: [30, 50], free: [0, 0] };
  const UNKNOWN = [12, 50];          // Art unbekannt: von Stellplatz bis Camping
  const KINDS = { caravan_site: "Stellplatz", camp_site: "Camping", free: "frei stehen" };
  const ADBLUE = [0.8, 1.5];         // €/l: Zapfsäule bis Kanister
  const FUEL_CT = 0.10;              // ± €/l Preisunsicherheit (Tagespreis, Land, Tankstelle)
  const FUEL_CONS = 0.05;            // + Mehrverbrauch (Gegenwind, Berge, Umwege) nur nach oben
  const TOLL_SPREAD = 0.2;           // ± bei geschätzter Streckenmaut
  const CHF_EUR = 1.07;              // € je CHF (Stand 12/2026, gerundet)
  const MAX_NIGHT = 300;             // höhere Beträge in OSM sind eher Wochen-/Saisonpreise

  const round = (v) => Math.round(v);
  const span = (a, b) => ({ min: Math.min(a, b), max: Math.max(a, b) });
  const add = (a, b) => ({ min: a.min + b.min, max: a.max + b.max });
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : typeof v === "string" && v.trim() !== "" && Number.isFinite(+v.replace(",", ".")) ? +v.replace(",", ".") : null);

  /** „754–974 €“, gleiche Werte „20 €“ */
  function fmt(s) {
    const a = round(s.min), b = round(s.max), de = (v) => v.toLocaleString("de-DE");
    return a === b ? `${de(a)} €` : `${de(a)}–${de(b)} €`;
  }

  /* OSM charge: „20 EUR“, „15-25 €“, „€ 12,50“, „20 EUR/night; 5 EUR/person“, „CHF 30“, „20“. Es zählen nur Beträge
     direkt an einer Währung (oder eine nackte Zahl/Spanne). Teile je Person, Stunde, Woche, Strom, Dusche, Hund
     oder Kurtaxe zählen nicht (Standardpreis gilt für Womo + 2 Personen). Andere Währungen: null. */
  const PER = String.raw`(?:\/|\bpro\b|\bper\b|\bje\b|\beach\b|\ba\b)\s*`;
  const SKIP = new RegExp(`${PER}(?:person|pers\\.?|erwachsene?n?|adult|kind(?:er)?|child(?:ren)?|pax|stunde|std|hour|h|woche|week|monat|month|jahr|year|saison|season|hund|dog)\\b`
    + String.raw`|\bpp\b|\bp\.\s?p\.|kwh|strom|electric|shower|dusche|kurtaxe|tourist\s*tax|taxe`, "i");
  const OTHER = /£|gbp|nok|sek|dkk|pln|zł|czk|kč|huf|\bft\b|\bkr\.?\b|\bron\b|\blei\b|isk|\$|usd/i;
  const NUM = String.raw`(\d{1,4}(?:[.,]\d{1,2})?)`;
  const RANGE = `${NUM}(?:\\s*(?:-|–|bis|to)\\s*${NUM})?`;
  const CUR = String.raw`(€|eur(?:o|os)?\b|chf\b|sfr\.?|fr\.)`;
  const AFTER = new RegExp(`${RANGE}\\s*${CUR}`, "gi"), BEFORE = new RegExp(`${CUR}\\s*${RANGE}`, "gi");
  const BARE = new RegExp(`^\\s*${RANGE}\\s*$`);
  const val = (v) => +String(v).replace(",", ".");
  function parseCharge(text) {
    const t = String(text || "").trim();
    if (!t || t.length > 200) return null;
    if (/^(free|gratis|kostenlos|0)$/i.test(t)) return span(0, 0);
    const vals = [];
    const push = (cur, ...ns) => {
      const k = /chf|fr/i.test(cur || "") ? CHF_EUR : 1;
      for (const n of ns) if (n != null && val(n) * k <= MAX_NIGHT) vals.push(val(n) * k);
    };
    for (const part of t.split(/;|\||,(?!\d)|\+|\bund\b|\band\b/i)) {   // Dezimalkomma bleibt
      if (SKIP.test(part) || OTHER.test(part)) continue;
      for (const m of part.matchAll(AFTER)) push(m[3], m[1], m[2]);
      for (const m of part.matchAll(BEFORE)) push(m[1], m[2], m[3]);
      const b = part.match(BARE);
      if (b) push("", b[1], b[2]);
    }
    return vals.length ? span(Math.min(...vals), Math.max(...vals)) : null;
  }

  /** Art aus dem Namen raten („… → Camping Terra Verdon, Castellane“), nur das Ziel nach dem letzten „→“ */
  function guessKind(name) {
    const dest = String(name || "").split("→").pop();
    // Stellplatz zuerst: „Aire de camping-car“ ist ein Stellplatz, kein Campingplatz
    if (/stellplatz|reisemobil|wohnmobil|womo|camping[\s-]?car|\baire\b|area\s*(di\s*)?sosta|camper\s*stop|\bmotorhome\b|camperplaats|ruhplatz/i.test(dest)) return "caravan_site";
    if (/camping|campsite|camp site|domaine|\bcamp\b|\btcs\b|ferienpark|caravan park/i.test(dest)) return "camp_site";
    return null;
  }

  /** Preis je Nacht eines Etappenziels: eigener Preis > Art „frei“ > OSM charge/fee > Standard der Art > unbekannt.
      site = {kind?, site?, charge?, fee?, price?, name?}; site.site = von euch gewählte Art, site.kind = Art laut Karte. */
  function nightPrice(site, rates = RATES) {
    const s = site || {}, r = { ...RATES, ...(rates || {}) };
    const own = num(s.price);
    if (own !== null && own >= 0) return { ...span(own, own), src: "own", kind: s.site || s.kind || null };
    if (s.site === "free") return { ...span(0, 0), src: "kind", kind: "free" };
    const osm = parseCharge(s.charge);
    if (osm && !s.site) return { ...osm, src: "osm", kind: s.kind || null, text: String(s.charge) };
    if (s.fee === false && !s.site) return { ...span(0, 0), src: "osm", kind: s.kind || null, text: "kostenlos" };
    const kind = s.site || s.kind || guessKind(s.name);
    if (kind && r[kind]) return { ...span(r[kind][0], r[kind][1]), src: s.site ? "kind" : s.kind ? "kind" : "guess", kind };
    return { ...span(UNKNOWN[0], UNKNOWN[1]), src: "unknown", kind: null };
  }

  /** Maut als Spanne aus Toll.trip(): Vignetten/Pauschalen/Sondermaut mit Preis fest, geschätzte Streckenmaut ±20 % */
  function tollSpan(toll) {
    const all = toll ? (toll.rows || []).concat(toll.special || []) : [];
    return all.reduce((acc, x) => {
      const v = (x.eur || 0) + (x.chf || 0) * CHF_EUR;
      return add(acc, x.exact ? span(v, v) : span(v * (1 - TOLL_SPREAD), v * (1 + TOLL_SPREAD)));
    }, span(0, 0));
  }

  /** Gesamtrechnung.
      rows: Fahrplan-Zeilen [{nights, name}] (letzte = Ziel, deren Nächte zählen nicht),
      sites: je Etappenziel wie nightPrice, liters/price: Tankplan + Literpreis, adLiters: AdBlue-Verbrauch,
      toll: Toll.trip()-Ergebnis, items: eigene Posten [{name, eur}], persons, rates, days. */
  function build({ rows = [], sites = [], liters = 0, price = 0, adLiters = 0, toll = null, items = [], persons = 1, rates = null, days = 0 }) {
    const lines = [];
    if (liters > 0 && price > 0) {
      lines.push({ key: "fuel", label: "Diesel", ...span(liters * Math.max(price - FUEL_CT, 0), liters * (1 + FUEL_CONS) * (price + FUEL_CT)) });
    }
    if (adLiters > 0) lines.push({ key: "adblue", label: "AdBlue", ...span(adLiters * ADBLUE[0], adLiters * ADBLUE[1]) });
    const t = tollSpan(toll);
    if (t.max > 0) lines.push({ key: "toll", label: "Maut & Vignetten", ...t });
    const nights = rows.slice(0, -1).map((r, i) => {
      const st = sites[i] || {}, n = Math.max(r.nights || 0, 0), p = nightPrice({ ...st, name: st.name || r.name }, rates);   // Platzname zuerst
      return { i, name: r.name || "", nights: n, per: span(p.min, p.max), ...span(p.min * n, p.max * n), src: p.src, kind: p.kind, text: p.text || "" };
    });
    const nTotal = nights.reduce((a, x) => a + x.nights, 0);
    if (nTotal) {
      const s = nights.reduce((a, x) => add(a, x), span(0, 0));
      lines.push({ key: "nights", label: `Übernachtungen (${nTotal} ${nTotal === 1 ? "Nacht" : "Nächte"})`, ...s });
    }
    const own = (items || []).map((x) => ({ name: String(x.name || "").trim() || "eigener Posten", eur: num(x.eur) })).filter((x) => x.eur !== null && x.eur > 0);
    own.forEach((x, k) => lines.push({ key: `own${k}`, label: x.name, ...span(x.eur, x.eur), own: true }));
    const total = lines.reduce((a, x) => add(a, x), span(0, 0));
    const p = Math.max(1, Math.floor(num(persons) || 1));
    return { lines, nights, nightsTotal: nTotal, total,
      perDay: days > 0 ? span(total.min / days, total.max / days) : null,
      perPerson: p > 1 ? span(total.min / p, total.max / p) : null, persons: p, days };
  }

  /** Kopfzeile „Reisebudget 754–974 € · 54–70 € pro Tag · 377–487 € pro Person“ */
  function headline(b) {
    if (!b.lines.length) return "";
    return [`Reisebudget ${fmt(b.total)}`, b.perDay && `${fmt(b.perDay)} pro Tag`, b.perPerson && `${fmt(b.perPerson)} pro Person`].filter(Boolean).join(" · ");
  }

  /** Herkunft des Nachtpreises für die Liste */
  function srcText(x) {
    if (x.src === "own") return "eigener Preis";
    if (x.src === "osm") return `laut OSM${x.text ? ` (${x.text})` : ""}`;
    if (x.src === "guess") return `${KINDS[x.kind]} (aus dem Namen geschätzt)`;
    if (x.src === "kind") return KINDS[x.kind] || "";
    return "Art unbekannt";
  }

  /** Budget-Einstellungen säubern (Personen, eigene Posten, Standardpreise) – gleiche Grenzen wie der Server */
  function clean(b) {
    const o = b && typeof b === "object" ? b : {};
    const out = {};
    const p = num(o.persons);
    if (p !== null && p >= 1 && p <= 20) out.persons = Math.floor(p);
    if (Array.isArray(o.items)) {
      out.items = o.items.filter((x) => x && typeof x === "object").slice(0, 20)
        .map((x) => ({ name: String(x.name || "").slice(0, 60), eur: num(x.eur) !== null && num(x.eur) >= 0 && num(x.eur) <= 100000 ? num(x.eur) : null }));
    }
    if (o.rates && typeof o.rates === "object") {
      const r = {};
      for (const k of ["caravan_site", "camp_site"]) {
        const v = o.rates[k];
        if (Array.isArray(v) && v.length === 2 && v.every((x) => num(x) !== null && num(x) >= 0 && num(x) <= 500)) r[k] = [num(v[0]), num(v[1])].sort((a, c) => a - c);
      }
      if (Object.keys(r).length) out.rates = r;
    }
    return out;
  }

  const api = { RATES, UNKNOWN, KINDS, ADBLUE, FUEL_CT, FUEL_CONS, TOLL_SPREAD, CHF_EUR, fmt, parseCharge, guessKind, nightPrice, tollSpan, build, headline, srcText, clean };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Budget = api;
})(typeof window !== "undefined" ? window : globalThis);
