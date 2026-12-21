// Weicher Mausrad-/Touchpad-Zoom (RigAnalyzer 0.59.0): reine Rechenlogik aus smoothzoom.js.
const test = require("node:test");
const assert = require("node:assert");
const Z = require("../../app/static-rig/smoothzoom.js");

test("Tempo-Stufe wirkt: gleiche Drehung, schneller = mehr Zoom (auch bei kleinen Touchpad-Schritten)", () => {
  for (const d of [4, 30, 100]) {
    const n = Z.levels(d, "normal"), s = Z.levels(d, "schnell"), ss = Z.levels(d, "sehr_schnell");
    assert.ok(n > 0 && n < s && s < ss, `${d}: ${n} ${s} ${ss}`);
  }
});

test("kleine Schritte summieren sich genau – kein Aufrunden je Schub", () => {
  const viele = Array.from({ length: 40 }, () => Z.levels(4, "schnell")).reduce((a, b) => a + b, 0);
  assert.ok(Math.abs(viele - Z.levels(160, "schnell")) < 1e-9);
});

test("Richtung: hochdrehen zoomt rein, runter raus; ein Mausrad-Klick (100 px) ist bei „schnell“ eine Stufe", () => {
  assert.ok(Z.levels(Z.pixels({ deltaY: -100, deltaMode: 0 }), "schnell") === 1);
  assert.ok(Z.levels(Z.pixels({ deltaY: 100, deltaMode: 0 }), "schnell") === -1);
  assert.strictEqual(Z.levels(100, "normal"), 0.5);
  assert.strictEqual(Z.levels(100, "sehr_schnell"), 2);
});

test("Zeilen und Seiten (Firefox, manche Maeuse) werden zu Pixeln", () => {
  assert.strictEqual(Z.pixels({ deltaY: -3, deltaMode: 1 }), 48);
  assert.strictEqual(Z.pixels({ deltaY: 1, deltaMode: 2 }), -400);
  assert.strictEqual(Z.pixels({ deltaY: 0, deltaMode: 0 }), -0);
});

test("unbekannte Stufe = schnell", () => {
  assert.strictEqual(Z.levels(10, "turbo"), Z.levels(10, "schnell"));
});

test("Gleiten: naehert sich dem Ziel, ueberschiesst nie, kommt an", () => {
  let z = 6;
  const seen = [];
  for (let i = 0; i < 60 && z !== 8; i++) { z = Z.step(z, 8, 16); seen.push(z); }
  assert.strictEqual(z, 8);
  assert.ok(seen.every((v, i) => v <= 8 && (i === 0 || v >= seen[i - 1])));
  assert.ok(seen.length > 5, "nicht in einem Sprung");
  assert.ok(seen.length < 40, "aber zuegig (unter ~0,6 s)");
  assert.strictEqual(Z.step(8, 6, 16) < 8, true);
});

test("Gleiten haengt nicht an der Bildrate: 2 × 16 ms ≈ 1 × 32 ms", () => {
  const a = Z.step(Z.step(6, 8, 16), 8, 16), b = Z.step(6, 8, 32);
  assert.ok(Math.abs(a - b) < 0.01, `${a} vs ${b}`);
});
