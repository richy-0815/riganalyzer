// node --test tests/js/  –  Streckenband der RigAnalyzer-Hauptseite (griff.js): Punkte, Einrasten, Weiterblättern
const test = require("node:test");
const assert = require("node:assert");
const G = require("../../app/static-rig/griff.js");

const ISSUES = [
  { sev: "amber", kind: "width", km0: 300, lat: 1, lon: 2, title: "Knapp: 2,50 m", detail: "D 94" },
  { sev: "red", kind: "height", km0: 120, lat: 1, lon: 2, title: "Zu niedrig", detail: "A 1" },
  { sev: "info", kind: "tunnel", km0: 10, lat: 1, lon: 2, title: "Tunnel", detail: "" },
  { sev: "red", kind: "lez", km0: 20, lat: 1, lon: 2, title: "Umweltzone", detail: "" },
  { sev: "amber", kind: "steep", km0: 30, lat: 1, lon: 2, title: "Steil", detail: "" },
  { sev: "amber", kind: "width", km0: 40, lat: null, lon: null, title: "ohne Ort", detail: "" },
];
const STOPS = [{ km: 200, lat: 3, lon: 4, name: "Shell", liters: 71.6 }, { km: 400, lat: 3, lon: 4, name: "", liters: 50 }];

test("Punkte: nur Engstellen mit Ort und Tankstopps, nach km", () => {
  const p = G.points(ISSUES, STOPS);
  assert.deepStrictEqual(p.map((x) => [x.k, x.km]), [["no", 120], ["f", 200], ["w", 300], ["f", 400]]);
  assert.strictEqual(p[1].t, "Tankstopp 1: Shell");
  assert.strictEqual(p[1].d, "ca. 72 l tanken");
  assert.strictEqual(p[3].t, "Tankstopp 2: Tankstelle");
});

test("Einrasten nur in der Nähe, sonst -1", () => {
  const p = G.points(ISSUES, STOPS);
  assert.strictEqual(G.nearest(p, 205, 10), 1);
  assert.strictEqual(G.nearest(p, 250, 10), -1);
  assert.strictEqual(G.nearest([], 5, 10), -1);
});

test("Blättern: vom Punkt aus und von freier Stelle, an den Enden Schluss", () => {
  const p = [{ km: 5 }, { km: 5 }, { km: 9 }];
  assert.strictEqual(G.step(p, 0, 1), 0);
  assert.strictEqual(G.step(p, 5, 1, 0), 1);   // gleicher km: trotzdem weiter
  assert.strictEqual(G.step(p, 9, 1, 2), -1);
  assert.strictEqual(G.step(p, 9, -1, 2), 1);
  assert.strictEqual(G.step(p, 7, -1), 1);
  assert.strictEqual(G.step(p, 5, -1, 0), -1);
});
