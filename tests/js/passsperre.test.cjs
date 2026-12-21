// node --test tests/js/  –  Pass-Wintersperren: Urteil zum Tag der Durchfahrt (#53)
const test = require("node:test");
const assert = require("node:assert");
const P = require("../../app/static-rig/passsperre.js");

const bonette = { id: "bonette", name: "Col de la Bonette", ele: 2715, open: ["05-20", "10-31"], margin: 21 };

test("dayText", () => {
  assert.strictEqual(P.dayText("2027-05-28"), "28. Mai");
  assert.strictEqual(P.dayText("10-31"), "31. Okt.");
});

test("ohne Datum: Hinweis, kein Urteil", () => {
  const v = P.verdict(bonette, null);
  assert.strictEqual(v.v, "unknown");
  assert.match(v.text, /meist offen 20\. Mai bis 31\. Okt\./);
});

test("Hochsommer offen, Winter gesperrt, Raender unsicher", () => {
  assert.strictEqual(P.verdict(bonette, "2027-07-15").v, "ok");
  assert.strictEqual(P.verdict(bonette, "2027-01-10").v, "no");
  assert.strictEqual(P.verdict(bonette, "2027-04-01").v, "no");      // > 21 Tage vor der ueblichen Oeffnung
  const early = P.verdict(bonette, "2027-05-28");                     // Verdon-Runde: knapp nach Oeffnung
  assert.strictEqual(early.v, "check");
  assert.match(early.text, /vielleicht noch gesperrt/);
  assert.strictEqual(P.verdict(bonette, "2027-05-05").v, "check");    // 15 Tage vorher: im Rand
  const late = P.verdict(bonette, "2027-10-25");
  assert.strictEqual(late.v, "check");
  assert.match(late.text, /vielleicht schon gesperrt/);
  assert.strictEqual(P.verdict(bonette, "2027-11-30").v, "no");
});

test("Rand aus den Daten, Vorgabe 21", () => {
  const p = { ...bonette, margin: 0 };
  assert.strictEqual(P.verdict(p, "2027-05-21").v, "ok");
  const q = { ...bonette }; delete q.margin;
  assert.strictEqual(P.verdict(q, "2027-05-28").v, "check");
});

test("OSM-Zeitsperre ueber den Jahreswechsel", () => {
  assert.strictEqual(P.seasonalVerdict("11-01..05-31", "2027-01-15").v, "no");
  assert.strictEqual(P.seasonalVerdict("11-01..05-31", "2027-05-31").v, "no");
  assert.strictEqual(P.seasonalVerdict("11-01..05-31", "2027-06-01").v, "ok");
  assert.strictEqual(P.seasonalVerdict("11-01..05-31", null).v, "unknown");
  assert.strictEqual(P.seasonalVerdict("12-01..03-31,04-01..04-15", "2027-04-10").v, "no");
  assert.match(P.seasonalVerdict("11-01..05-31", "2027-01-15").text, /laut Karte 1\. Nov\. bis 31\. Mai/);
});
