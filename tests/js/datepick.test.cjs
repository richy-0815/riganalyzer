// node --test tests/js/  –  Datumswaehler (0.58.1): reine Datumsfunktionen
const test = require("node:test");
const assert = require("node:assert");
const D = require("../../app/static-rig/datepick.js");

test("parse prueft echte Tage", () => {
  assert.ok(D.parse("2027-05-29"));
  assert.strictEqual(D.parse("2027-02-30"), null);
  assert.strictEqual(D.parse(""), null);
  assert.strictEqual(D.parse("29.05.2027"), null);
});

test("label mit Wochentag", () => {
  assert.strictEqual(D.label("2027-05-29"), "Sa, 29.05.2027");
  assert.strictEqual(D.label("2026-11-24"), "Di, 24.11.2026");
  assert.strictEqual(D.label(""), "");
});

test("addDays ueber Monats- und Jahresgrenzen", () => {
  assert.strictEqual(D.addDays("2026-12-31", 1), "2027-01-01");
  assert.strictEqual(D.addDays("2027-03-01", -1), "2027-02-28");
  assert.strictEqual(D.addDays("2028-02-28", 1), "2028-02-29");
  assert.strictEqual(D.addDays("2027-05-29", -7), "2027-05-22");
});

test("addMonths behaelt den Tag, wo es geht", () => {
  assert.strictEqual(D.addMonths("2027-01-31", 1), "2027-02-28");
  assert.strictEqual(D.addMonths("2027-05-29", 12), "2028-05-29");
  assert.strictEqual(D.addMonths("2027-01-15", -1), "2026-12-15");
});

test("monthGrid: Montag zuerst, volle Wochen", () => {
  const w = D.monthGrid(2027, 4);   // Mai 2027: 1. ist ein Samstag
  assert.deepStrictEqual(w[0], [null, null, null, null, null, "2027-05-01", "2027-05-02"]);
  assert.ok(w.every((r) => r.length === 7));
  assert.strictEqual(w.flat().filter(Boolean).length, 31);
  assert.strictEqual(w.flat().filter(Boolean).pop(), "2027-05-31");
  const feb = D.monthGrid(2027, 1);   // Februar 2027 beginnt Montag, 4 Wochen
  assert.strictEqual(feb.length, 4);
  assert.strictEqual(feb[0][0], "2027-02-01");
});

test("todayIso", () => {
  assert.strictEqual(D.todayIso(new Date(2026, 10, 24)), "2026-11-24");
});

test("parseTime normiert und prueft", () => {
  assert.strictEqual(D.parseTime("8:5"), "08:05");
  assert.strictEqual(D.parseTime("08:30"), "08:30");
  assert.strictEqual(D.parseTime("08:30:00"), "08:30");
  assert.strictEqual(D.parseTime("24:00"), null);
  assert.strictEqual(D.parseTime("12:60"), null);
  assert.strictEqual(D.parseTime("8.30"), null);
  assert.strictEqual(D.parseTime(""), null);
});

test("startFocus: Wert, sonst near, sonst heute – nie vor min (Ende der Reise, 0.73.0)", () => {
  const today = "2026-12-23";
  assert.strictEqual(D.startFocus("2027-06-10", "2027-05-29", "2027-05-20", today), "2027-06-10");
  assert.strictEqual(D.startFocus("", "2027-05-29", "2027-05-20", today), "2027-05-29");
  assert.strictEqual(D.startFocus("", "", "2027-05-20", today), "2027-05-20");
  assert.strictEqual(D.startFocus("", "", "", today), today);
  assert.strictEqual(D.startFocus("2027-05-01", "", "2027-05-20", today), "2027-05-20");
  assert.strictEqual(D.startFocus("kaputt", "auch", "", today), today);
});
