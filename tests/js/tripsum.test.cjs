// node --test tests/js/  –  Fahrplan-Zusammenfassung und späte Ankünfte (Ticket #92 Stufe 1)
const test = require("node:test");
const assert = require("node:assert");
const T = require("../../app/static-rig/tripsum.js");

const rows = [
  { i: 0, km: 512.4, nights: 1, arr: 15.2 },
  { i: 1, km: 430, nights: 3, arr: 16.5 },
  { i: 2, km: 291.6, nights: 0, arr: 14 },
];

test("counts: Fahrtage = Etappen, Standtage = Nächte − 1 außer am Ziel", () => {
  assert.deepStrictEqual(T.counts(rows), { drive: 3, rest: 2, km: 1234 });
  assert.deepStrictEqual(T.counts([{ i: 0, km: 100, nights: 5, arr: 12 }]), { drive: 1, rest: 0, km: 100 });
});

test("costParts wie die Kachel: Diesel nur mit Literpreis, Maut-Text unverändert", () => {
  assert.deepStrictEqual(T.costParts(120.4, 1.75, "ca. 85 €"), ["Diesel ≈ 211 €", "Maut ca. 85 €"]);
  assert.deepStrictEqual(T.costParts(120, 0, ""), []);
  assert.deepStrictEqual(T.costParts(120, 1.7, "ca. 30 € + 40 CHF"), ["Diesel ≈ 204 €", "Maut ca. 30 € + 40 CHF"]);
});

test("summary: eine Zeile, Einzahl/Mehrzahl, km mit Tausenderpunkt", () => {
  assert.strictEqual(T.summary(rows, 200, 1.8, "ca. 85 €"), "3 Fahrtage · 2 Standtage · 1.234 km · Diesel ≈ 360 € · Maut ca. 85 €");
  assert.strictEqual(T.summary([{ i: 0, km: 80, nights: 0, arr: 11 }], 0, 0, ""), "1 Fahrtag · 0 Standtage · 80 km");
  assert.strictEqual(T.summary([{ i: 0, km: 80, nights: 2, arr: 11 }, { i: 1, km: 20, nights: 0, arr: 12 }], 0, 0, ""),
    "2 Fahrtage · 1 Standtag · 100 km");
});

test("late/lateText: nur Ankünfte nach 16:00", () => {
  assert.deepStrictEqual(T.late(rows), [2]);
  assert.match(T.lateText(rows), /^Etappe 2 kommt erst nach 16:00 an/);
  const more = [{ i: 0, arr: 16.01 }, { i: 1, arr: 16 }, { i: 2, arr: 17 }, { i: 3, arr: 18 }];
  assert.match(T.lateText(more), /^Etappe 1, 3 und 4 kommen erst nach 16:00 an/);
  assert.strictEqual(T.lateText([{ i: 0, arr: 16 }]), "");
});
