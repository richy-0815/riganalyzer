/* Wasser & Entsorgung (RigAnalyzer, seit 0.59.0, Ticket #57) – reine Funktionen, im Browser window.WaterPlan.
   Seit 0.75.0 (#114) nur noch die Stellen an der Strecke: wo es Frischwasser und Entsorgung gibt. Keine Fuellstands-
   Rechnung mehr – unterwegs kann man keinen Wert ablesen, also stimmte sie nie. Campingplaetze zaehlen nur am
   Etappenziel; ohne Angaben dort als „wahrscheinlich“. */
(function (root) {
  "use strict";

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

  /** Stellen an der Strecke, eine je Ort, nach km. stages: je Etappe {n, k0, km} (km der Gesamtroute).
      pois: Orte der Gruppe camp mit km (Gesamtroute), stage, near_stage. */
  function stations(pois, stages) {
    const out = [], seen = new Set();
    const last = stages.length ? stages[stages.length - 1] : null;
    for (const p of pois || []) {
      if (p.group !== "camp") continue;
      const row = stages.find((r) => r.n === (p.stage ?? (stages.length === 1 ? stages[0].n : null)))
        || stages.find((r) => p.km >= r.k0 && p.km <= r.k0 + r.km);
      if (!row) continue;
      // am Etappenziel: near_stage dieser Etappe; bei einer Einzelstrecke die letzten 10 km
      const atStage = p.near_stage === row.n || (stages.length === 1 && last && p.km >= last.k0 + last.km - 10);
      const s = serviceOf(p, atStage);
      if (!s) continue;
      const key = p.osm || `${p.lat},${p.lon},${p.km}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const f = p.flags || {};
      out.push({ ...s, atStage, km: p.km, stage: row.n, name: p.name || "", label: p.label || "", kind: f.kind || "",
        osm: p.osm || "", lat: p.lat, lon: p.lon, off: p.off,
        fee: f.fee ?? null, charge: f.charge || "", hours: f.hours || "", guests: p.water_kind === "guests" });
    }
    return out.sort((a, b) => a.km - b.km);
  }

  /** Kurzinfo zu einer Stelle: „kostenlos“ / „gegen Gebühr (2 EUR)“ · Öffnungszeiten · „Wasser nur für Gäste“ */
  function info(s) {
    const fee = s.fee === false ? "kostenlos" : s.fee === true ? `gegen Gebühr${s.charge ? ` (${s.charge})` : ""}` : "";
    return [fee, s.hours, s.guests ? "Wasser nur für Gäste" : ""].filter(Boolean).join(" · ");
  }

  const api = { serviceOf, stations, info };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.WaterPlan = api;
})(typeof window !== "undefined" ? window : globalThis);
