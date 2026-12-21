// node --test tests/js/  –  Karte „Etappen“: Linie rechts der Fahrtrichtung versetzen
const test = require("node:test");
const assert = require("node:assert");
const { offsetLine } = require("../../app/static-rig/routeoffset.js");

const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-6, `${a} != ${b}`);

test("nach Osten (x+) fahren: rechts ist unten (y+)", () => {
  const o = offsetLine([{ x: 0, y: 0 }, { x: 10, y: 0 }], 3);
  near(o[0].x, 0); near(o[0].y, 3); near(o[1].x, 10); near(o[1].y, 3);
});

test("Hin- und Rückweg auf derselben Strecke liegen nebeneinander", () => {
  const hin = offsetLine([{ x: 0, y: 0 }, { x: 0, y: 10 }], 3);   // nach unten (Süden)
  const zur = offsetLine([{ x: 0, y: 10 }, { x: 0, y: 0 }], 3);   // zurück nach oben
  near(hin[0].x, -3); near(zur[0].x, 3);
  assert.ok(Math.abs(hin[0].x - zur[1].x) >= 6 - 1e-9);
});

test("rechtwinklige Kurve: Ecke hält Abstand zu beiden Kanten (Gehrung)", () => {
  const o = offsetLine([{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 10, y: 10 }], 2);
  near(o[1].x, 8); near(o[1].y, 2);
});

test("Wendepunkt (Kehre um 180°) schießt nicht hinaus, doppelte Punkte gehen", () => {
  const o = offsetLine([{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 10, y: 0 }, { x: 0, y: 0.01 }], 3);
  assert.strictEqual(o.length, 4);
  for (const p of o) assert.ok(Number.isFinite(p.x) && Number.isFinite(p.y) && Math.hypot(p.x - 5, p.y) < 15);
});

test("ohne Versatz oder mit einem Punkt: unverändert (Kopie)", () => {
  const p = [{ x: 1, y: 2 }];
  const o = offsetLine(p, 3);
  assert.deepStrictEqual(o, p); assert.notStrictEqual(o[0], p[0]);
  assert.deepStrictEqual(offsetLine([{ x: 0, y: 0 }, { x: 1, y: 1 }], 0), [{ x: 0, y: 0 }, { x: 1, y: 1 }]);
});
