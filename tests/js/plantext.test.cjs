// node --test tests/js/  –  Text-Helfer des Routenplaners (plantext.js)
const test = require("node:test");
const assert = require("node:assert");
const P = require("../../app/static/plantext.js");

test("Ticket #6: Zeitunterschied ab 60 min als Stunden", () => {
  assert.strictEqual(P.signedTime(654), "+10:54 h");
  assert.strictEqual(P.signedTime(60), "+1:00 h");
  assert.strictEqual(P.signedTime(-75), "−1:15 h");
});

test("Ticket #6: unter 60 min weiter in Minuten, 0 als ±", () => {
  assert.strictEqual(P.signedTime(25), "+25 min");
  assert.strictEqual(P.signedTime(-59), "−59 min");
  assert.strictEqual(P.signedTime(0), "± 0 min".replace(" ", ""));
});

const pt = (o = {}) => ({ lat: 50.57981, lon: 8.64562, name: "", stop: false, ...o });

test("Ticket #9: Umbenennen setzt name + custom, leer -> wieder Koordinate", () => {
  const p = P.rename(pt({ name: "bei Gießen", auto: true }), "  Wetzlar   Dom  ");
  assert.deepStrictEqual([p.name, p.custom, p.auto], ["Wetzlar Dom", true, undefined]);
  P.rename(p, "   ");
  assert.deepStrictEqual([p.name, p.custom], ["", undefined]);
  assert.strictEqual(P.label(p), "50.5798, 8.6456");
});

test("Ticket #9: höchstens 60 Zeichen, HTML bleibt Text", () => {
  assert.strictEqual(P.rename(pt(), "x".repeat(80)).name.length, 60);
  assert.strictEqual(P.rename(pt(), "<b>Hof</b>").name, "<b>Hof</b>");   // Anzeige escaped (planner.js esc)
});

test("Ticket #9: Verschieben behält eigenen Namen, verwirft Vorschlag und Suchtreffer", () => {
  assert.strictEqual(P.afterMove(pt({ name: "Mein Platz", custom: true })).name, "Mein Platz");
  const auto = P.afterMove(pt({ name: "bei Gießen", auto: true }));
  assert.deepStrictEqual([auto.name, auto.auto], ["", undefined]);
  assert.strictEqual(P.afterMove(pt({ name: "Wetzlar, Hessen" })).name, "");
});

test("Ticket #9: Vorschlag nie über eigenen oder vorhandenen Namen", () => {
  const p = pt();
  assert.strictEqual(P.applySuggestion(p, "Wetzlar"), true);
  assert.deepStrictEqual([p.name, p.auto], ["Wetzlar", true]);
  assert.strictEqual(P.applySuggestion(pt({ name: "Eigen", custom: true }), "Wetzlar"), false);
  assert.strictEqual(P.applySuggestion(pt({ name: "Treffer" }), "Wetzlar"), false);
  assert.strictEqual(P.applySuggestion(pt(), ""), false);
});

test("Ticket #9: Navi-Name – Suchtreffer bis zum Komma, eigene Namen ganz", () => {
  assert.strictEqual(P.stopName(pt({ name: "Wetzlar, Lahn-Dill-Kreis, Hessen" })), "Wetzlar");
  assert.strictEqual(P.stopName(pt({ name: "Wetzlar, Dom", custom: true })), "Wetzlar, Dom");
  assert.strictEqual(P.stopName(pt()), "");
});

test("Ticket #85: Variante ändert nur ihren Abschnitt, neue Punkte erben die Autobahn-Einstellung", () => {
  const A = { lat: 1, lon: 1, name: "Start" }, N = { lat: 2, lon: 2, name: "Nacht", stop: true, nights: 2 };
  const D = { lat: 3, lon: 3, name: "Durch", mode: "noway" }, Z = { lat: 4, lon: 4, name: "Ziel", mode: "noway" };
  const pts = [A, N, D, Z];
  const out = P.applyVariant(pts, { section: [1, 3], order: [{ lat: 9, lon: 9, heading: 90 }, { keep: 1 }, { lat: 8, lon: 8, heading: 0 }] }, "über A 2");
  assert.deepStrictEqual(out.map((p) => p.name), ["Start", "Nacht", "über A 2", "Durch", "über A 2", "Ziel"]);
  assert.strictEqual(out[0], A); assert.strictEqual(out[1], N); assert.strictEqual(out[3], D); assert.strictEqual(out[5], Z);
  assert.deepStrictEqual([out[2].mode, out[2].stop, out[2].heading, out[4].mode], ["noway", false, 90, "noway"]);
  assert.ok(!("via" in out[2]));
  assert.strictEqual(pts.length, 4);   // Eingabe bleibt unverändert
});

test("Ticket #85: Autobahn je Abschnitt umstellen", () => {
  const pts = [{ name: "S" }, { name: "N", stop: true }, { name: "D" }, { name: "Z" }];
  const out = P.applyVariant(pts, { section: [1, 3], mode: "noway" }, "Ohne Autobahn");
  assert.deepStrictEqual(out.map((p) => p.mode), [undefined, undefined, "noway", "noway"]);
});

test("0.69.0: ganze Reise – Teile von hinten nach vorn, Punkte der anderen Abschnitte bleiben", () => {
  const pts = [{ name: "S" }, { name: "N", stop: true }, { name: "Z" }];
  const apply = { parts: [{ section: [1, 2], order: [{ lat: 9, lon: 9, heading: 0 }] },
    { section: [0, 1], order: [{ lat: 7, lon: 7, heading: 0 }, { lat: 8, lon: 8, heading: 0 }] }] };
  const out = P.applyVariant(pts, apply, "Kürzeste Strecke");
  assert.deepStrictEqual(out.map((p) => p.name), ["S", "Kürzeste Strecke", "Kürzeste Strecke", "N", "Kürzeste Strecke", "Z"]);
  assert.deepStrictEqual(out.map((p) => p.lat), [undefined, 7, 8, undefined, 9, undefined]);
  assert.strictEqual(out[3].stop, true);
  const mixed = P.applyVariant(pts, { parts: [{ section: [1, 2], mode: "noway" }, { section: [0, 1], order: [{ lat: 7, lon: 7, heading: 0 }] }] }, "x");
  assert.deepStrictEqual(mixed.map((p) => [p.name, p.mode]), [["S", undefined], ["x", undefined], ["N", undefined], ["Z", "noway"]]);
});

test("0.70.0: mergeAuto – eigene Punkte bleiben dieselben Objekte, automatische kommen und gehen", () => {
  const S = { name: "S", camp: { id: 1 } }, Z = { name: "Z" }, alt = { name: "alt", auto: "short" };
  const out = P.mergeAuto([S, alt, Z], [{ name: "S" }, { name: "neu", auto: "eco" }, { name: "neu2", auto: "eco" }, { name: "Z" }]);
  assert.strictEqual(out[0], S); assert.strictEqual(out[3], Z);
  assert.deepStrictEqual(out.map((p) => p.name), ["S", "neu", "neu2", "Z"]);
  assert.deepStrictEqual(P.mergeAuto([S, alt, Z], [{ name: "S" }, { name: "Z" }]).map((p) => p.name), ["S", "Z"]);
  const pts = [S, Z];
  assert.strictEqual(P.mergeAuto(pts, [{ name: "S" }]), pts);   // passt nicht -> unveraendert
  assert.deepStrictEqual(P.PREFERS, ["std", "fast", "short", "eco", "balanced"]);
});

test("0.81.0 Umfahren: legAt findet das Teilstück der Planung über die Lage auf der Linie", () => {
  // Linie nach Osten auf 48° N: 0,01° Länge ≈ 0,744 km; Legs 10 km (bis Punkt 1) und 20 km (bis Punkt 3)
  const line = [];
  for (let i = 0; i <= 40; i++) line.push([48, 10 + i * 0.01]);
  const legs = [{ km: 10, min: 8, to: 1 }, { km: 20, min: 15, to: 3 }];
  assert.strictEqual(P.legAt(line, legs, 48.0005, 10.07), 1);   // ~5,2 km
  assert.strictEqual(P.legAt(line, legs, 48, 10.34), 3);        // ~25 km
  assert.strictEqual(P.legAt(line, legs, 48, 10.6), 3);         // hinter dem Ende: letztes Leg
  assert.strictEqual(P.legAt(line, [], 48, 10.07), null);
  assert.strictEqual(P.legAt([], legs, 48, 10.07), null);
});

test("countryDiff: Vergleich nach „Land meiden“", () => {
  assert.strictEqual(P.countryDiff({ names: ["Schweiz"], km: 261.2, min: 204 }), "ohne Schweiz: +261 km, +3:24 h");
  assert.strictEqual(P.countryDiff({ names: ["Schweiz"], km: 38, min: 25, toll: { eur: 12.4, chf: -40 } }), "ohne Schweiz: +38 km, +25 min, +12 € und −40 CHF Maut");
  assert.strictEqual(P.countryDiff({ names: ["Schweiz", "Österreich"], km: 0.2, min: 0, toll: { eur: 0, chf: 0 } }), "ohne Schweiz und Österreich: ±0 km, ±0 min, Maut gleich");
});
