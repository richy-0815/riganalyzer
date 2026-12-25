/* Laender-Regelcheck (#93): Faktenblatt je Land aus /api/countryrules – nur die Regeln, die zum Fahrzeug
   (ueber 3,5 t, Gespann, Haustier) und zum Reisedatum passen. Dazu der Kurzhinweis beim Grenzuebertritt
   im Fahrplan. Reine Rechnung ohne DOM, Tests in tests/js/laenderregeln.test.cjs. */
(function (root) {
  "use strict";
  const MON = ["Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sep.", "Okt.", "Nov.", "Dez."];
  const CUM = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];

  const doy = (mmdd) => { const [m, d] = String(mmdd).split("-").map(Number); return CUM[m - 1] + Math.min(d, 31); };
  /** "11-01" -> "1. Nov." */
  const dayText = (mmdd) => { const [m, d] = String(mmdd).split("-").map(Number); return `${d}. ${MON[m - 1]}`; };
  /** liegt "YYYY-MM-DD" im Bereich ["MM-TT", "MM-TT"], auch ueber den Jahreswechsel? */
  function inRange(date, r) {
    const t = doy(String(date).slice(5, 10)), a = doy(r[0]), b = doy(r[1]);
    return a <= b ? t >= a && t <= b : t >= a || t <= b;
  }
  const periodText = (r) => `${dayText(r[0])} bis ${dayText(r[1])}`;
  const PAGE = { f: "Fahrzeug", t: "Tanken", w: "Gut zu wissen", e: "Einreise" };   // Titel der ADAC-Unterseiten

  /** Quelle einer Regel: Kuerzel der ADAC-Laenderseite (f/t/w/e) oder Schluessel aus data.sources */
  function source(data, cc, key) {
    const c = data.countries[cc] || {};
    if (data.pages && data.pages[key] && c.adac) {
      return { name: `ADAC ${c.name}: ${PAGE[key] || data.pages[key]}`, url: data.adac_page.replace("{slug}", c.adac).replace("{page}", data.pages[key]), as_of: c.as_of };
    }
    return (data.sources || {})[key] || null;
  }

  /** passt die Regel zu Fahrzeug, Datum, Haustier? ctx = {heavy, trailer, date, pet}; cc fuer „nur im Ausland“ */
  function applies(r, ctx, cc) {
    if (r.heavy === true && !ctx.heavy) return false;
    if (r.heavy === false && ctx.heavy) return false;
    if (r.trailer && !ctx.trailer) return false;
    if (r.pet && !ctx.pet) return false;
    if (r.abroad && cc === "DE") return false;
    if (ctx.date && r.period && !inRange(ctx.date, r.period)) return false;
    if (ctx.date && r.relevant && !inRange(ctx.date, r.relevant)) return false;
    return true;
  }

  function rulesOf(data, cc) {
    const c = data.countries[cc];
    return c ? [...(c.rules || []), ...(data.all || [])] : [];
  }

  /** Faktenblatt eines Landes oder null (keine Daten). Gruppen in der Reihenfolge von data.kinds. */
  function sheet(data, cc, ctx) {
    const c = data && data.countries && data.countries[cc];
    if (!c) return null;
    const all = rulesOf(data, cc);
    const shown = all.filter((r) => applies(r, ctx, cc));
    const groups = Object.keys(data.kinds || {}).map((k) => ({
      k, label: data.kinds[k],
      items: shown.filter((r) => r.k === k).map((r) => ({
        t: r.t, period: r.period ? periodText(r.period) : null, src: source(data, cc, r.src) })),
    })).filter((g) => g.items.length);
    if (c.diesel || c.lpg) {
      const fuel = [];
      if (c.diesel) fuel.push({ t: `Diesel an der Zapfsäule: ${c.diesel}`, period: null, src: source(data, cc, "fdm_fuel") });
      const g = groups.find((x) => x.k === "sprit");
      if (g) g.items.unshift(...fuel);
      else if (fuel.length) groups.push({ k: "sprit", label: data.kinds.sprit, items: fuel });
    }
    // Haustier-Regeln, die nur wegen des fehlenden Hakens fehlen – damit die Oberflaeche darauf hinweisen kann
    const petHidden = ctx.pet ? 0 : all.filter((r) => r.pet && applies({ ...r, pet: false }, ctx, cc)).length;
    const srcs = [];
    for (const g of groups) for (const i of g.items) if (i.src && !srcs.some((s) => s.url === i.src.url)) srcs.push(i.src);
    return { cc, name: c.name, as_of: c.as_of, groups, count: groups.reduce((a, g) => a + g.items.length, 0), petHidden, sources: srcs };
  }

  /** Kurzhinweis fuer den Grenzuebertritt: alle passenden Regeln mit Kurztext (s), ohne Doppelte */
  function entryHint(data, cc, ctx) {
    const c = data && data.countries && data.countries[cc];
    if (!c) return "";
    const s = [];
    for (const r of rulesOf(data, cc)) if (r.s && applies(r, ctx, cc) && !s.includes(r.s)) s.push(r.s);
    return s.join(" · ");
  }

  /** Grenzuebertritte einer Reise: stages = [[{cc, enter_km?, km}], …] (Laender je Etappe).
      Reihenfolge je Etappe nach enter_km (fehlt der Wert – alte Ergebnisse –, bleibt die gelieferte Reihenfolge).
      Ergebnis [{stage: Index, cc}] fuer jedes Land, das auf der Reise neu dazukommt; das Startland zaehlt nicht. */
  function crossings(stages) {
    const out = [], seen = new Set();
    (stages || []).forEach((cs, i) => {
      const list = [...(cs || [])].filter((c) => c && c.cc && c.cc !== "?");
      if (list.every((c) => c.enter_km != null)) list.sort((a, b) => a.enter_km - b.enter_km);
      list.forEach((c, j) => {
        if (seen.has(c.cc)) return;
        seen.add(c.cc);
        if (i > 0 || j > 0) out.push({ stage: i, cc: c.cc });
      });
    });
    return out;
  }

  /** Pflege: Laender/Quellen ohne Quelle oder Stand bzw. aelter als `months` Monate (today "YYYY-MM-DD") */
  function stale(data, today, months = 12) {
    const [y, m] = String(today).split("-").map(Number);
    const old = (asOf) => { const [ay, am] = String(asOf || "").split("-").map(Number); return !ay || !am || (y - ay) * 12 + (m - am) > months; };
    const out = [];
    for (const [cc, c] of Object.entries(data.countries || {})) {
      if (old(c.as_of)) out.push(`${cc}: Stand ${c.as_of || "fehlt"}`);
      for (const r of c.rules || []) if (!r.src || !source(data, cc, r.src)) out.push(`${cc}: Regel ohne Quelle – ${String(r.t).slice(0, 40)}`);
    }
    for (const [k, s] of Object.entries(data.sources || {})) if (!s.url || !s.as_of) out.push(`Quelle ${k}: url/as_of fehlt`);
    return out;
  }

  /** Land bei km: runs = Laenderwechsel der Route [{cc, km}] (rig.py, #116), aufsteigend. null ohne Angabe. */
  function countryAt(runs, km) {
    if (!runs || !runs.length || km == null) return null;
    let cc = runs[0].cc;
    for (const r of runs) {
      if (r.km > km) break;
      cc = r.cc;
    }
    return cc;
  }

  /** Name des Diesels an der Zapfsaeule – nur wenn er anders heisst als „Diesel“ (sonst null). */
  function dieselName(data, cc) {
    const c = data && data.countries && data.countries[cc];
    const d = c && c.diesel;
    return d && d.trim().toLowerCase() !== "diesel" ? d : null;
  }

  const api = { sheet, entryHint, crossings, stale, applies, inRange, periodText, source, countryAt, dieselName };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LaenderRegeln = api;
})(typeof window !== "undefined" ? window : globalThis);
