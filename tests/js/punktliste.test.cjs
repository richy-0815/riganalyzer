// node --test tests/js/  –  Punktliste im Planer: Etappen und Zusammenfassung je Punkt (#115)
const test = require("node:test");
const assert = require("node:assert");
const P = require("../../app/static-rig/punktliste.js");

const fmt = (m) => `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")} h`;
const pts = [{ name: "A" }, { name: "B" }, { name: "C", stop: true }, { name: "D", stay: 90 }, { name: "E", stop: true, nights: 2 }, { name: "F" }];

test("kind: Start, Ziel, Nacht, Pause, Durchfahren", () => {
  assert.deepStrictEqual(pts.map((p, i) => P.kind(p, i, pts.length)), ["start", "pass", "night", "pause", "night", "ziel"]);
  assert.strictEqual(P.kind({ stop: true }, 0, 3), "start");   // Start/Ziel sind nie Nacht
});

test("stages: Grenzen an Nacht-Punkten, erste Etappe mit Start, ohne Nacht keine Etappen", () => {
  assert.deepStrictEqual(P.stages(pts), [
    { n: 1, from: 0, to: 2, first: 0 }, { n: 2, from: 2, to: 4, first: 3 }, { n: 3, from: 4, to: 5, first: 5 }]);
  assert.deepStrictEqual(P.stages([{}, {}, {}]), []);
  assert.deepStrictEqual(P.stages([{}]), []);
  assert.strictEqual(P.stageOf(P.stages(pts), 0).n, 1);
  assert.strictEqual(P.stageOf(P.stages(pts), 2).n, 1);   // Nacht-Punkt beendet Etappe 1
  assert.strictEqual(P.stageOf(P.stages(pts), 3).n, 2);
  assert.strictEqual(P.stageOf([], 1), null);
});

test("stageStats: Summe der Abschnitte bis zum Etappenende", () => {
  const legs = [{ km: 100, min: 60, to: 2 }, { km: 50.5, min: 40, to: 3 }, { km: 20, min: 15, to: 4 }, { km: 10, min: 10, to: 5 }];
  const st = P.stages(pts);
  assert.deepStrictEqual(P.stageStats(st[0], legs), { km: 100, min: 60 });
  assert.deepStrictEqual(P.stageStats(st[1], legs), { km: 70.5, min: 55 });
  assert.strictEqual(P.stageStats(st[0], null), null);
  assert.strictEqual(P.stageStats(st[0], []), null);
});

test("summary: kurze Angaben fuer die zugeklappte Zeile", () => {
  const n = pts.length;
  assert.deepStrictEqual(P.summary(pts[0], 0, n, { fmt }), []);
  assert.deepStrictEqual(P.summary({ night_hours: 6 }, 0, n, { fmt }), ["🌙 6 h"]);
  assert.deepStrictEqual(P.summary({ night_hours: 0 }, 0, n, { fmt }), ["🌙 aus"]);
  assert.deepStrictEqual(P.summary(pts[2], 2, n, { fmt }), ["🛏 1 Nacht"]);
  assert.deepStrictEqual(P.summary({ ...pts[4], night_hours: 5 }, 4, n, { fmt }), ["🛏 2 Nächte", "🌙 5 h"]);
  assert.deepStrictEqual(P.summary(pts[3], 3, n, { fmt }), ["⏱ 1:30 h"]);
  assert.deepStrictEqual(P.summary(pts[1], 1, n, { fmt }), []);
  assert.deepStrictEqual(P.summary(pts[1], 1, n, { fmt, legOff: true }), ["ohne Autobahn"]);
  assert.deepStrictEqual(P.summary(pts[5], 5, n, { fmt }), []);
});
