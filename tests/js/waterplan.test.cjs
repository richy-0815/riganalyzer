// node --test tests/js/  –  Wasser & Entsorgung: Stellen an der Strecke (#57, seit 0.75.0 ohne Fuellstands-Rechnung, #114)
const test = require("node:test");
const assert = require("node:assert");
const W = require("../../app/static-rig/waterplan.js");


test("serviceOf: Stationen, Stellplaetze, Campingplatz nur am Ziel", () => {
  const S = W.serviceOf;
  assert.deepStrictEqual(S({ label: "Entsorgung", flags: {} }, false), { dump: true, water: false, probable: false });
  assert.deepStrictEqual(S({ label: "Entsorgung", flags: {}, water_kind: "public" }, false), { dump: true, water: true, probable: false });
  assert.strictEqual(S({ label: "Entsorgung", flags: {}, water_kind: "guests" }, false).water, false);
  assert.strictEqual(S({ label: "Entsorgung", flags: {}, water_kind: "guests" }, true).water, true);
  assert.deepStrictEqual(S({ label: "Frischwasser", water_kind: "public" }, false), { dump: false, water: true, probable: false });
  assert.strictEqual(S({ label: "Trinkwasser", water_kind: "tap" }, true), null);           // Hahn ohne Schlauch
  assert.strictEqual(S({ label: "Frischwasser", water_kind: "guests" }, false), null);      // nur fuer Gaeste
  assert.deepStrictEqual(S({ label: "Wohnmobil-Stellplatz", flags: { kind: "caravan_site", dump: true } }, false), { dump: true, water: false, probable: false });
  assert.strictEqual(S({ label: "Wohnmobil-Stellplatz", flags: { kind: "caravan_site" } }, false), null);
  assert.strictEqual(S({ label: "Campingplatz", flags: { kind: "camp_site" } }, false), null);
  assert.deepStrictEqual(S({ label: "Campingplatz", flags: { kind: "camp_site" } }, true), { dump: true, water: true, probable: true });
  assert.strictEqual(S({ label: "Campingplatz", flags: { kind: "camp_site", dump: true, water: true } }, true).probable, false);
});

// Reise: 3 Etappen je 300 km
const stages = [{ n: 1, k0: 0, km: 300 }, { n: 2, k0: 300, km: 300 }, { n: 3, k0: 600, km: 300 }];

test("stations: eine Stelle je Ort, nach km, Etappe und Etappenziel", () => {
  const pois = [
    { group: "camp", label: "Campingplatz", km: 598, stage: 2, near_stage: 2, flags: { kind: "camp_site" }, name: "CP Mitte", osm: "w1" },
    { group: "camp", label: "Entsorgung", km: 450, stage: 2, flags: {}, lat: 1, lon: 2, off: 200, osm: "n2" },
    { group: "camp", label: "Campingplatz", km: 100, stage: 1, flags: { kind: "camp_site" } },   // nicht am Ziel -> raus
    { group: "fuel", km: 10, stage: 1 },
    { group: "camp", label: "Entsorgung", km: 450, stage: 2, flags: {}, osm: "n2" },             // doppelt -> einmal
  ];
  const o = W.stations(pois, stages);
  assert.deepStrictEqual(o.map((x) => x.km), [450, 598]);
  assert.ok(o[0].dump && !o[0].water && !o[0].atStage && o[0].stage === 2 && o[0].off === 200);
  assert.ok(o[1].atStage && o[1].probable && o[1].name === "CP Mitte" && o[1].kind === "camp_site");
  // keine Zeiten und keine Fuellstaende mehr
  assert.strictEqual(o[0].t, undefined);
  assert.strictEqual(W.planWater, undefined);
});

test("stations: Etappe aus km, wenn sie fehlt; Einzelstrecke: letzte 10 km zaehlen als Ziel", () => {
  const a = W.stations([{ group: "camp", label: "Entsorgung", km: 650, flags: {} }], stages);
  assert.strictEqual(a[0].stage, 3);
  const b = W.stations([{ group: "camp", label: "Campingplatz", km: 195, flags: { kind: "camp_site" } }], [{ n: 1, k0: 0, km: 200 }]);
  assert.strictEqual(b.length, 1);
  assert.ok(b[0].atStage);
});

test("info: Kosten, Oeffnungszeiten, nur fuer Gaeste", () => {
  const st = (flags, extra) => W.stations([{ group: "camp", label: "Entsorgung", km: 5, flags, ...extra }], [{ n: 1, k0: 0, km: 300 }])[0];
  assert.strictEqual(W.info(st({ fee: false })), "kostenlos");
  assert.strictEqual(W.info(st({ fee: true, charge: "2 EUR" })), "gegen Gebühr (2 EUR)");
  assert.strictEqual(W.info(st({ fee: true, hours: "Mo-Fr 08:00-18:00" })), "gegen Gebühr · Mo-Fr 08:00-18:00");
  assert.strictEqual(W.info(st({}, { water_kind: "guests" })), "Wasser nur für Gäste");
  assert.strictEqual(W.info(st({})), "");
});
