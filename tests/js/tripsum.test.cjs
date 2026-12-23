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

// Ticket #92 Stufe 2: Reisezeitraum
const reise = [{ i: 0, day: 0, nights: 1 }, { i: 1, day: 1, nights: 3 }, { i: 2, day: 4, nights: 1 }, { i: 3, day: 5, nights: 0 }];

test("period: freie bzw. fehlende Tage zwischen Start und Ende", () => {
  assert.deepStrictEqual(T.period("2027-06-01", "2027-06-14", reise), { span: 13, used: 5, free: 8 });
  assert.deepStrictEqual(T.period("2027-06-01", "2027-06-04", reise), { span: 3, used: 5, free: -2 });
  assert.strictEqual(T.period("", "2027-06-14", reise), null);
  assert.strictEqual(T.period("2027-06-14", "2027-06-01", reise), null);
  assert.deepStrictEqual(T.period("2027-03-27", "2027-03-29", [{ i: 0, day: 0, nights: 0 }]), { span: 2, used: 0, free: 2 });   // Zeitumstellung egal
});

test("spread even: freie Tage reihum, wer am wenigsten hat zuerst", () => {
  assert.deepStrictEqual(T.spread(reise, 8, "even"), [5, 4, 4]);   // 1+3+1 + 8 = 13 Nächte
  assert.deepStrictEqual(T.spread(reise, 1, "even"), [2, 3, 1]);
  assert.deepStrictEqual(T.spread(reise, 0, "even"), [1, 3, 1]);
  assert.deepStrictEqual(T.spread([{ i: 0, day: 0, nights: 0 }], 5, "even"), []);   // nur Start -> Ziel: nichts zu verteilen
});

test("spread one: alle an ein Etappenziel, höchstens 30 Nächte", () => {
  assert.deepStrictEqual(T.spread(reise, 8, "one", 1), [1, 11, 1]);
  assert.deepStrictEqual(T.spread(reise, 40, "one", 0), [30, 3, 1]);
  assert.deepStrictEqual(T.spread(reise, 2, "one", 9), [1, 3, 3]);   // Index außerhalb -> letztes Etappenziel
});

test("spread cut: fehlende Tage bei den längsten Aufenthalten abziehen, nie unter 1", () => {
  assert.deepStrictEqual(T.spread(reise, -2, "cut"), [1, 1, 1]);
  assert.deepStrictEqual(T.spread(reise, -5, "cut"), [1, 1, 1]);
  assert.deepStrictEqual(T.spread(reise, -2, "even"), [1, 3, 1]);   // ohne „cut“ nichts wegnehmen
});

test("periodText", () => {
  assert.match(T.periodText({ span: 13, used: 5, free: 8 }), /13 Tage Reisezeit, davon 5 Tage .* 8 Tage sind noch frei/);
  assert.match(T.periodText({ span: 5, used: 5, free: 0 }), /passt genau/);
  assert.match(T.periodText({ span: 3, used: 5, free: -2 }), /^Es fehlen 2 Tage/);
  assert.strictEqual(T.periodText(null), "");
});
