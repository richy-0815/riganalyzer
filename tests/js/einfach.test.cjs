// Einfache Ansicht (0.59.0): Startansicht, neuerer Stand gewinnt, Plaetze am Etappenziel – reine Logik aus einfach.js.
const test = require("node:test");
const assert = require("node:assert");
const E = require("../../app/static-rig/einfach.js");

test("Startansicht: gemerkt gilt, sonst neue Nutzer einfach, bekannte alles", () => {
  assert.strictEqual(E.startMode({ mode: "einfach" }, true), "einfach");
  assert.strictEqual(E.startMode({ mode: "alles" }, false), "alles");
  assert.strictEqual(E.startMode(null, false), "einfach");
  assert.strictEqual(E.startMode(null, true), "alles");
  assert.strictEqual(E.startMode({ mode: "bunt" }, true), "alles");
});

test("neuerer Stand gewinnt, Kaputtes zaehlt nicht", () => {
  const a = { mode: "einfach", at: 2 }, b = { mode: "alles", at: 1 };
  assert.strictEqual(E.newer(a, b), a);
  assert.strictEqual(E.newer(b, a), a);
  assert.strictEqual(E.newer(null, b), b);
  assert.strictEqual(E.newer({ mode: "x", at: 9 }, b), b);
  assert.strictEqual(E.newer(null, null), null);
});

const camp = (name, km, o = {}) => ({ group: "camp", name, km, off: o.off || 100, near_stage: o.near, flags: { kind: o.kind || "caravan_site", fit: o.fit || "ok" }, label: o.label || "Stellplatz" });
const fit = (p) => p.flags.fit;
const station = (p) => p.label === "Entsorgung";

test("Plaetze am Etappenziel: je Etappe nur die am Ende, passende zuerst, zu grosse raus", () => {
  const stages = [
    { km: 300, pois: [camp("Anfang", 5, { near: undefined }), camp("Ende-unbekannt", 295, { near: 1, fit: "unknown" }),
      camp("Ende-ok", 298, { near: 1 }), camp("Ende-zu-gross", 299, { near: 1, fit: "no" }), camp("Entsorgung", 299, { near: 1, label: "Entsorgung" })] },
    { km: 200, pois: [camp("vom Vortag", 3, { near: 1 }), camp("Ziel-Camping", 196, { near: 2, kind: "camp_site" }), camp("Ziel-Stellplatz", 197, { near: 2, off: 900 })] },
  ];
  const r = E.stageCamps(stages, fit, station);
  assert.deepStrictEqual(r.map((s) => s.stage), [1, 2]);
  assert.deepStrictEqual(r[0].camps.map((p) => p.name), ["Ende-ok", "Ende-unbekannt"]);
  assert.deepStrictEqual(r[1].camps.map((p) => p.name), ["Ziel-Stellplatz", "Ziel-Camping"]);   // Stellplatz vor Camping
  assert.strictEqual(r[0].camps[0].fit, "ok");
});

test("ohne near_stage (einzelne Route): die letzten 10 km zaehlen, hoechstens drei", () => {
  const pois = [camp("weit weg", 50), ...[91, 92, 93, 94].map((k, i) => camp(`P${i}`, k, { off: 400 - i * 100 }))];
  const r = E.stageCamps([{ km: 100, pois }], fit, station);
  assert.deepStrictEqual(r[0].camps.map((p) => p.name), ["P3", "P2", "P1"]);
});

test("Einfuehrung hat drei Schritte: Fahrzeug, planen, Ergebnis", () => {
  assert.strictEqual(E.STEPS.length, 3);
  assert.match(E.STEPS[0].t, /Fahrzeug/);
  assert.match(E.STEPS[1].t, /planen/);
  assert.match(E.STEPS[2].t, /Ergebnis/);
});
