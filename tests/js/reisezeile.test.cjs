// node --test tests/js/  –  „Diese Reise“ im Planer: Füllstände und Schätzpreis je Reise (#114 Stufe 3)
const test = require("node:test");
const assert = require("node:assert");
const R = require("../../app/static-rig/reisezeile.js");

const veh = { tank: 90, start: 100, adstart: 100, price: 2.14, height: 2.9 };

test("clean: nur bekannte Felder in den Grenzen", () => {
  assert.deepStrictEqual(R.clean({ start: 60, adstart: "80", price: 1.99, height: 4, x: 1 }), { start: 60, adstart: 80, price: 1.99 });
  assert.deepStrictEqual(R.clean({ start: 120, adstart: -1, price: 0.2 }), {});
  assert.deepStrictEqual(R.clean({ start: null, adstart: "", price: true }), {});
  assert.deepStrictEqual(R.clean(null), {});
  assert.deepStrictEqual(R.clean("kaputt"), {});
});

test("values: Profil als Vorgabe, eigene Werte der Tour gewinnen", () => {
  assert.deepStrictEqual(R.values(veh, null), { start: 100, adstart: 100, price: 2.14 });
  assert.deepStrictEqual(R.values(veh, { start: 40, price: 9 }), { start: 40, adstart: 100, price: 2.14 });
});

test("diff: gespeichert wird nur, was von der Vorgabe abweicht", () => {
  assert.deepStrictEqual(R.diff({ start: 100, adstart: 50, price: 2.14 }, veh), { adstart: 50 });
  assert.deepStrictEqual(R.diff({ start: 100 }, veh), {});
});

test("parse: Komma oder Punkt, leer und außerhalb der Grenzen = null", () => {
  assert.strictEqual(R.parse("price", "2,09"), 2.09);
  assert.strictEqual(R.parse("start", " 75 "), 75);
  assert.strictEqual(R.parse("start", ""), null);
  assert.strictEqual(R.parse("start", "101"), null);
  assert.strictEqual(R.parse("price", "abc"), null);
  assert.strictEqual(R.parse("height", "3"), null);
});

test("summary: kurze Zeile, AdBlue nur mit AdBlue-Tank", () => {
  assert.strictEqual(R.summary({ start: 100, adstart: 80, price: 2.14 }), "Diesel 100 % · AdBlue 80 % · Schätzpreis 2,14 €/l");
  assert.strictEqual(R.summary({ start: 55, adstart: 80, price: 1.9 }, { adblue: false }), "Diesel 55 % · Schätzpreis 1,90 €/l");
  assert.strictEqual(R.summary({ start: 100, price: 0 }, { adblue: false }), "Diesel 100 % · Schätzpreis Standard");
});
