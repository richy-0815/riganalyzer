// node --test tests/js/  –  Wasser- und Entsorgungsplan (#57)
const test = require("node:test");
const assert = require("node:assert");
const W = require("../../app/static-rig/waterplan.js");

const veh = (o) => Object.assign({ persons: 2, wtank: 100, wcons: 15, wstart: 100, gtank: 90, ktank: 19, kcons: 2.5 }, o);
const near = (a, b, eps = 0.01) => Math.abs(a - b) <= eps;

test("Verbrauch und Reichweite je Tank", () => {
  const r = W.rates(veh());
  assert.ok(near(r.fresh, 30 / 24) && near(r.grey, 27 / 24) && near(r.cass, 5 / 24));
  const a = W.autonomy(veh());
  assert.ok(near(a.fresh, 3.0) && near(a.grey, 90 / 27) && near(a.cass, 3.8));
  assert.strictEqual(W.autonomy(veh({ wcons: 0, kcons: 0 })).fresh, Infinity);
});

test("daysText", () => {
  assert.strictEqual(W.daysText(3), "3 Tage");
  assert.strictEqual(W.daysText(1), "1 Tag");
  assert.strictEqual(W.daysText(3.83), "3,8 Tage");
  assert.strictEqual(W.daysText(0.25), "6 Std.");
  assert.strictEqual(W.daysText(Infinity), "unbegrenzt");
});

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

// Reise: 3 Etappen, je Tag 1 Etappe ab 8:30, 2 Naechte an Etappe 1, dann 1, Ziel
const rows = [
  { n: 1, k0: 0, km: 300, tDep: 0, tArr: 5 },
  { n: 2, k0: 300, km: 300, tDep: 48, tArr: 53 },
  { n: 3, k0: 600, km: 300, tDep: 72, tArr: 77 },
];

test("opportunities: Zeit nach km, am Etappenziel zur Ankunft", () => {
  const pois = [
    { group: "camp", label: "Entsorgung", km: 450, stage: 2, flags: {}, lat: 1, lon: 2, off: 200 },
    { group: "camp", label: "Campingplatz", km: 598, stage: 2, near_stage: 2, flags: { kind: "camp_site" }, name: "CP Mitte" },
    { group: "camp", label: "Campingplatz", km: 100, stage: 1, flags: { kind: "camp_site" } },   // nicht am Ziel -> raus
    { group: "fuel", km: 10, stage: 1 },
  ];
  const o = W.opportunities(pois, rows);
  assert.ok(near(o[0].t, 48 + 2.5) && o[0].dump && !o[0].atStage);
  // am Ziel von Etappe 2: Ankunft 53 h, Abfahrt Etappe 3 um 72 h -> 53, 65 und kurz vor der Abfahrt 72
  const st = o.filter((x) => x.atStage);
  assert.deepStrictEqual(st.map((x) => x.t), [53, 65, 72]);
  assert.ok(st[0].probable && st[0].name === "CP Mitte");
});

test("Einzelstrecke: letzte 10 km zaehlen als Ziel", () => {
  const o = W.opportunities([{ group: "camp", label: "Campingplatz", km: 195, flags: { kind: "camp_site" } }],
    [{ n: 1, k0: 0, km: 200, tDep: 0, tArr: 4 }]);
  assert.strictEqual(o.length, 1);
  assert.ok(o[0].atStage && o[0].t === 4);
});

test("kurze Reise: kein Halt, Fuellstaende am Ziel", () => {
  const p = W.planWater({ end: 30, opps: [], v: veh() });
  assert.strictEqual(p.stops.length, 0);
  assert.strictEqual(p.gaps.length, 0);
  assert.ok(near(p.finish.fresh, 100 - 30 * 30 / 24) && near(p.finish.grey, 30 * 27 / 24) && near(p.finish.cass, 30 * 5 / 24));
});

test("lange Reise: Halt vor der Grenze, beides bevorzugt, spaet statt frueh", () => {
  // Frischwasser 90 l nutzbar -> 72 h; Grau 90 l -> 80 h; Kassette 19 l -> 91,2 h
  const opps = [
    { t: 20, km: 100, stage: 1, water: true, dump: true, probable: false },
    { t: 50, km: 300, stage: 2, water: true, dump: false, probable: false },
    { t: 60, km: 400, stage: 2, water: true, dump: true, probable: true },
    { t: 65, km: 450, stage: 2, water: true, dump: true, probable: false },
    { t: 70, km: 500, stage: 2, water: false, dump: true, probable: false },
  ];
  const p = W.planWater({ end: 120, opps, v: veh() });
  assert.strictEqual(p.stops.length, 1);
  assert.strictEqual(p.stops[0].t, 65);                // sicher + beides, im hinteren Teil des Fensters
  assert.ok(p.stops[0].after.fresh === 100 && p.stops[0].after.grey === 0 && p.stops[0].after.cass === 0);
  assert.ok(near(p.stops[0].before.fresh, 100 - 65 * 30 / 24));
  assert.strictEqual(p.gaps.length, 0);                // ab 65 h reicht alles bis 120 h
  // laenger unterwegs: nach 65 + 72 h ist das Wasser alle, danach kommt nur noch Entsorgung -> Luecke bis zum Ende
  const q = W.planWater({ end: 160, opps, v: veh() });
  assert.strictEqual(q.gaps.length, 1);
  assert.ok(q.gaps[0].what === "water" && near(q.gaps[0].at, 137) && q.gaps[0].until === 160 && q.gaps[0].km === null);
});

test("Luecke: keine Entsorgung in Reichweite -> Hinweis und naechste Stelle", () => {
  const opps = [{ t: 100, km: 800, stage: 3, water: false, dump: true, probable: false }];
  const p = W.planWater({ end: 110, opps, v: veh({ wtank: 500 }) });   // Wasser reicht, Grauwasser voll nach 80 h
  assert.strictEqual(p.gaps[0].what, "dump");
  assert.ok(near(p.gaps[0].at, 80) && p.gaps[0].km === 800);
  assert.strictEqual(p.stops.length, 1);
  assert.strictEqual(p.stops[0].t, 100);
});

test("mehrere Naechte am Platz: dort immer wieder versorgen statt Luecke", () => {
  // 1 Etappe, Ankunft nach 5 h, 5 Naechte, dann eine kurze Heimfahrt (Abfahrt 125 h)
  const rws = [{ n: 1, k0: 0, km: 300, tDep: 0, tArr: 5 }, { n: 2, k0: 300, km: 100, tDep: 125, tArr: 127 }];
  const pois = [{ group: "camp", label: "Campingplatz", km: 299, stage: 1, near_stage: 1, flags: { kind: "camp_site", dump: true, water: true } }];
  const p = W.planWater({ end: 127, opps: W.opportunities(pois, rws), v: veh() });
  assert.strictEqual(p.gaps.length, 0);
  assert.ok(p.stops.length >= 1 && p.stops.every((s) => s.atStage));
  assert.ok(p.finish.fresh > 10 && p.finish.grey < 90 && p.finish.cass < 19);
});

test("Startfuellstand und leere Kassette ohne Verbrauch", () => {
  const p = W.planWater({ end: 10, opps: [], v: veh({ wstart: 50, kcons: 0 }) });
  assert.ok(near(p.levels[0][1], 50) && p.finish.cass === 0);
});
