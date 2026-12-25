"use strict";
const test = require("node:test");
const assert = require("node:assert");
const T = require("../../app/static-rig/reisetitel.js");

const A = { lat: 52.67, lon: 13.28, name: "Hohen Neuendorf" };
const BERN = { lat: 46.95, lon: 7.44, name: "Bern", stop: true };
const VERDON = { lat: 43.75, lon: 6.33, name: "Verdon", stop: true };
const NIZZA = { lat: 43.7, lon: 7.26, name: "Nizza" };
const LOOP = [A, BERN, VERDON, { ...A }];
const AUTO = "Hohen Neuendorf – Hohen Neuendorf";
const CC = [{ cc: "FR", name: "Frankreich", stage: 3, enter_km: 10 }, { cc: "DE", name: "Deutschland", stage: 1, enter_km: 0 },
  { cc: "CH", name: "Schweiz", stage: 2, enter_km: 50 }];

test("Rundreise heißt nach dem fernsten Übernachtungsort", () => {
  assert.equal(T.title({ name: AUTO, pts: LOOP }), "Rundreise Verdon");
});
test("Übernachtungen gehen vor Wegpunkten, automatische Punkte zählen nie", () => {
  const far = { lat: 36, lon: -5, name: "Tarifa" };
  assert.equal(T.farthest([A, BERN, far, A]), "Bern");
  assert.equal(T.farthest([A, NIZZA, { ...far, auto: "x" }, A]), "Nizza");
});
test("eigener Tourname gewinnt, automatischer nicht", () => {
  assert.equal(T.title({ name: AUTO, own: "Südfrankreich 2027", pts: LOOP }), "Südfrankreich 2027");
  assert.equal(T.title({ name: AUTO, own: AUTO, pts: LOOP }), "Rundreise Verdon");
  assert.equal(T.title({ name: "Neu – Neu", own: AUTO, pts: LOOP }), "Rundreise Verdon");
});
test("A nach B bleibt, Rundreise nur bis 2 km Abstand", () => {
  assert.equal(T.title({ name: "Hohen Neuendorf – Verdon", pts: [A, BERN, VERDON] }), "Hohen Neuendorf – Verdon");
  assert.equal(T.isLoop([A, BERN, { ...A, lat: A.lat + 0.015 }]), true);
  assert.equal(T.isLoop([A, BERN, { ...A, lat: A.lat + 0.03 }]), false);
});
test("ohne Ortsnamen: Länder, sonst nur Rundreise", () => {
  const pts = [A, { lat: 44, lon: 6, name: "" }, A];
  assert.equal(T.title({ name: AUTO, pts, countries: CC }), "Rundreise Schweiz · Frankreich");
  assert.equal(T.title({ name: AUTO, pts }), "Rundreise");
});
test("hochgeladene GPX: Name aus der Datei bleibt, nur A – A wird ersetzt", () => {
  assert.equal(T.title({ name: "Verdon 2027", pts: null, countries: CC }), "Verdon 2027");
  assert.equal(T.title({ name: AUTO, pts: null, countries: CC }), "Rundreise Schweiz · Frankreich");
});
test("Länder in Fahrtreihenfolge, Startland nur bei Rundreisen weg", () => {
  assert.deepEqual(T.countries(CC, false), ["Deutschland", "Schweiz", "Frankreich"]);
  assert.deepEqual(T.countries(CC.slice(1, 2), true), ["Deutschland"]);
  assert.deepEqual(T.countries(undefined, true), []);
});
test("Dateiname", () => {
  assert.equal(T.fileName("Rundreise Verdon"), "Rundreise-Verdon");
  assert.equal(T.fileName("Rundreise Schweiz · Frankreich"), "Rundreise-Schweiz-Frankreich");
  assert.equal(T.fileName("Rundreise Orléans"), "Rundreise-Orléans");
  assert.equal(T.fileName("…"), "geplante-route");
});
