// node --test tests/js/  –  Planungsmaske: Tageslimit, Verteilung und Zusammenfassung (0.90.0)
const test = require("node:test");
const assert = require("node:assert");
const F = require("../../app/static-rig/planform.js");

const base = { n: 3, ab: "on", toll: false, ferry: false, lez: false, countries: [], prefer: "std", hours: 5 };

test("limitText: je Stunde 100 km, 0 = kein Limit", () => {
  assert.strictEqual(F.limitText(5), "höchstens 5 h oder 500 km");
  assert.strictEqual(F.limitText(12), "höchstens 12 h oder 1.200 km");
  assert.strictEqual(F.limitText(0), "kein Tageslimit");
});

test("splitActive: ohne Tageslimit nur mit eigenem Limit einer Etappe", () => {
  assert.strictEqual(F.splitActive(5, [null]), true);
  assert.strictEqual(F.splitActive(0, [null, null]), false);
  assert.strictEqual(F.splitActive(0, [null, 4]), true);
  assert.strictEqual(F.splitActive(0, [0]), false);   // „aus“ ist kein Limit
});

test("summary: Standard kurz, Abweichungen in Worten", () => {
  assert.strictEqual(F.summary(base), "3 Punkte · mit Autobahn · höchstens 5 h am Tag");
  assert.strictEqual(F.summary({ ...base, ab: "off", toll: true, ferry: true, prefer: "short", hours: 0 }),
    "3 Punkte · Kürzeste · ohne Autobahn, Maut und Fähren · kein Tageslimit");
  assert.strictEqual(F.summary({ ...base, ab: "mixed", lez: true, countries: ["Schweiz"] }),
    "3 Punkte · Autobahn gemischt · ohne Umweltzonen und Schweiz · höchstens 5 h am Tag");
});

test("summary: weniger als zwei Punkte -> sagt, was fehlt", () => {
  assert.strictEqual(F.summary({ ...base, n: 0 }), "Setzt zuerst Start und Ziel.");
  assert.strictEqual(F.summary({ ...base, n: 1 }), "Es fehlt noch das Ziel.");
});
