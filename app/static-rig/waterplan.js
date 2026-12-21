/* Wasser- und Entsorgungsplan (RigAnalyzer, seit 0.59.0, Ticket #57) – reine Funktionen, im Browser window.WaterPlan.
   Anders als Diesel haengt Wasser an der Zeit, nicht an den Kilometern: Frischwasser, Grauwasser und Toilettenkassette
   laufen je Person und Tag weiter – auch in den Naechten am Platz. Gerechnet wird in Stunden ab Reisebeginn.
   Wie beim Tankplan: kurz bevor ein Tank an seine Grenze kommt, die beste Stelle davor; Stellen, die Wasser UND
   Entsorgung koennen, haben Vorrang. Campingplaetze am Etappenziel ohne Angaben zaehlen als „wahrscheinlich“. */
(function (root) {
  "use strict";
  const GREY_SHARE = 0.9;     // so viel vom verbrauchten Frischwasser landet im Grauwassertank
  const FRESH_RESERVE = 0.1;  // Anteil des Frischwassertanks, der nicht unterschritten wird
  const DRIVE_SHARE = 1;      // en route: Zeit anteilig nach km zwischen Abfahrt und Ankunft
  const STAY_STEP = 12;       // am Etappenziel: waehrend des Aufenthalts alle 12 Stunden wieder moeglich

  /** Verbrauch je Stunde aus dem Fahrzeugprofil */
  function rates(v) {
    const n = Math.max(1, Number(v.persons) || 1);
    const fresh = n * (Number(v.wcons) || 0) / 24;
    return { fresh, grey: fresh * GREY_SHARE, cass: n * (Number(v.kcons) || 0) / 24 };
  }

  /** Wie lange reicht jeder Tank ab voll (Frisch) bzw. leer (Grau, Kassette), in Tagen – fuer die Kopfzeile */
  function autonomy(v) {
    const r = rates(v);
    const d = (cap, rate) => (rate > 0 ? cap / rate / 24 : Infinity);
    return { fresh: d(v.wtank * (1 - FRESH_RESERVE), r.fresh), grey: d(v.gtank, r.grey), cass: d(v.ktank, r.cass) };
  }

  /** Was kann ein Ort? {water, dump, probable, atStage} oder null.
      p: Ort der Gruppe camp; atStage: ihr uebernachtet dort in der Naehe (near_stage). */
  function serviceOf(p, atStage) {
    const f = p.flags || {};
    const kind = f.kind;
    const label = p.label || "";
    if (label === "Entsorgung") {
      return { dump: true, water: !!f.water || (!!p.water_kind && p.water_kind !== "tap" && (p.water_kind !== "guests" || atStage)), probable: false };
    }
    if (label === "Frischwasser" || label === "Trinkwasser") {
      // Trinkwasserhahn: meist ohne Schlauchanschluss -> zaehlt nicht; „nur fuer Gaeste“ nur, wenn ihr dort steht
      if (!p.water_kind || p.water_kind === "tap" || (p.water_kind === "guests" && !atStage)) return null;
      return { dump: false, water: true, probable: false };
    }
    if (kind === "caravan_site") {   // Stellplatz: Ver-/Entsorgung meist auch fuer Durchreisende (gegen Gebuehr)
      if (!f.dump && !f.water) return null;
      return { dump: !!f.dump, water: !!f.water, probable: false };
    }
    if (kind === "camp_site" && atStage) {   // Campingplatz nur, wenn ihr dort uebernachtet; ohne Angabe „wahrscheinlich“
      return { dump: true, water: true, probable: !(f.dump && f.water) };
    }
    return null;
  }

  /** Gelegenheiten auf der Zeitachse. rows: je Etappe {n, k0, km, tDep, tArr} (Stunden ab Reisebeginn, km der Gesamtroute).
      pois: Orte der Gruppe camp mit km (Gesamtroute), stage, near_stage. */
  function opportunities(pois, rows) {
    const out = [];
    const last = rows.length ? rows[rows.length - 1] : null;
    for (const p of pois || []) {
      if (p.group !== "camp") continue;
      const row = rows.find((r) => r.n === (p.stage ?? (rows.length === 1 ? rows[0].n : null)))
        || rows.find((r) => p.km >= r.k0 && p.km <= r.k0 + r.km);
      if (!row) continue;
      // am Etappenziel: near_stage dieser Etappe; bei einer Einzelstrecke die letzten 10 km
      const atStage = p.near_stage === row.n || (rows.length === 1 && last && p.km >= last.k0 + last.km - 10);
      const s = serviceOf(p, atStage);
      if (!s) continue;
      const frac = row.km > 0 ? Math.min(Math.max((p.km - row.k0) / row.km, 0), 1) : 1;
      const base = { ...s, atStage, km: p.km, stage: row.n, name: p.name || "", label: p.label || "", kind: (p.flags || {}).kind || "",
        osm: p.osm || "", lat: p.lat, lon: p.lon, off: p.off };
      if (!atStage) { out.push({ ...base, t: row.tDep + frac * DRIVE_SHARE * (row.tArr - row.tDep) }); continue; }
      // am Ziel: bei der Ankunft und waehrend der Naechte dort (bis zur naechsten Abfahrt) immer wieder
      const k = rows.indexOf(row);
      const until = k >= 0 && k + 1 < rows.length ? rows[k + 1].tDep : row.tArr;
      for (let t = row.tArr; t <= until + 1e-6; t += STAY_STEP) out.push({ ...base, t });
      if (until - row.tArr > 1e-6 && (until - row.tArr) % STAY_STEP > 1e-6) out.push({ ...base, t: until });   // kurz vor der Abfahrt
    }
    return out.sort((a, b) => a.t - b.t || a.km - b.km);
  }

  /** Plan. end: Reiseende in Stunden; v: Fahrzeugprofil; start: {fresh, grey, cass} in l (Vorgabe: voll/leer/leer).
      -> {stops, gaps, levels: [[t, fresh, grey, cass]], finish, autonomy} */
  function planWater({ end, opps, v, start }) {
    const r = rates(v);
    const capF = Number(v.wtank) || 0, capG = Number(v.gtank) || 0, capK = Number(v.ktank) || 0;
    const resF = capF * FRESH_RESERVE;
    let t = 0;
    let F = start && start.fresh != null ? start.fresh : capF * (v.wstart ?? 100) / 100;
    let G = start && start.grey != null ? start.grey : 0;
    let K = start && start.cass != null ? start.cass : 0;
    const levels = [[0, F, G, K]], stops = [], gaps = [];
    const at = (dt) => [F - dt * r.fresh, G + dt * r.grey, K + dt * r.cass];
    // Zeitpunkt, an dem der erste Tank seine Grenze erreicht, und welche Tanks bis dahin knapp werden
    const deadlines = () => ({
      fresh: r.fresh > 0 && capF > 0 ? t + Math.max(0, F - resF) / r.fresh : Infinity,
      grey: r.grey > 0 && capG > 0 ? t + Math.max(0, capG - G) / r.grey : Infinity,
      cass: r.cass > 0 && capK > 0 ? t + Math.max(0, capK - K) / r.cass : Infinity,
    });
    let guard = 0;
    while (guard++ < 300) {
      const dl = deadlines();
      const limit = Math.min(dl.fresh, dl.grey, dl.cass);
      if (limit >= end) break;
      const needWater = dl.fresh === limit, needDump = dl.grey === limit || dl.cass === limit;
      const serves = (o) => (needWater && o.water) || (needDump && o.dump);
      let cand = opps.filter((o) => o.t > t + 1e-6 && o.t <= limit && serves(o));
      const late = cand.filter((o) => o.t >= t + (limit - t) * 0.5);
      if (late.length) cand = late;
      // Vorrang: kann beides (spart einen Halt), sicher statt wahrscheinlich, dann so spaet wie moeglich
      const score = (o) => (o.water && o.dump ? 2 : 0) + (o.probable ? 0 : 1);
      let st = cand.reduce((b, o) => (!b || score(o) > score(b) || (score(o) === score(b) && o.t > b.t) ? o : b), null);
      if (!st) {
        const what = needWater && needDump ? "both" : needWater ? "water" : "dump";
        const next = opps.find((o) => o.t > limit && serves(o));
        gaps.push({ what, from: t, at: limit, until: next ? next.t : end, km: next ? next.km : null, stage: next ? next.stage : null });
        if (!next) break;
        st = next;
      }
      const [f1, g1, k1] = at(st.t - t);
      const before = { fresh: f1, grey: g1, cass: k1 };
      t = st.t;
      F = f1; G = g1; K = k1;
      levels.push([t, F, G, K]);
      if (st.water) F = capF;
      if (st.dump) { G = 0; K = 0; }
      levels.push([t, F, G, K]);
      stops.push({ ...st, before, after: { fresh: F, grey: G, cass: K } });
    }
    const [fe, ge, ke] = at(end - t);
    levels.push([end, fe, ge, ke]);
    return { stops, gaps, levels, finish: { fresh: fe, grey: ge, cass: ke }, autonomy: autonomy(v) };
  }

  /** „2,5 Tage“ / „1 Tag“ / „6 Std.“ */
  function daysText(d) {
    if (!Number.isFinite(d)) return "unbegrenzt";
    if (d < 1) return `${Math.max(1, Math.round(d * 24))} Std.`;
    const r = Math.round(d * 10) / 10;
    return `${String(r).replace(".", ",")} ${r === 1 ? "Tag" : "Tage"}`;
  }

  const api = { GREY_SHARE, FRESH_RESERVE, rates, autonomy, serviceOf, opportunities, planWater, daysText };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.WaterPlan = api;
})(typeof window !== "undefined" ? window : globalThis);
