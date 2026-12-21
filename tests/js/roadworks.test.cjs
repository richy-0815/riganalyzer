// node --test tests/js/  –  Autobahn-Baustellen: Urteil gegen Fahrzeugbreite und Reisedatum (#59)
const test = require("node:test");
const assert = require("node:assert");
const R = require("../../app/static-rig/roadworks.js");

const veh = { width: 2.33 };
const rw = (o) => Object.assign({ width: 6, lanes: 2, split: false, speed: 80, from: "2026-10-12", to: "2026-12-19",
  future: false, short: false, length: "2.61 km", dir: "Passau -> Linz" }, o);

test("activeOn: mit Datum Zeitraum, ohne Datum nur aktuelle", () => {
  assert.ok(R.activeOn(rw(), "2026-11-30"));
  assert.ok(!R.activeOn(rw(), "2026-12-20"));
  assert.ok(!R.activeOn(rw(), "2026-10-01"));
  assert.ok(R.activeOn(rw(), null));
  assert.ok(!R.activeOn(rw({ future: true }), null));
  assert.ok(R.activeOn(rw({ from: null, to: null }), "2030-01-01"));
});

test("aufgeteilte Streifen: linke Spur 2,00–2,20 m – nur fuer breite Fahrzeuge", () => {
  const v = R.verdict(rw({ split: true, lanes: 4, width: 7.5 }), veh, "2026-11-30");
  assert.strictEqual(v.sev, "amber");
  assert.strictEqual(v.title, "Baustelle: Fahrstreifen aufgeteilt");
  assert.match(v.text, /bis 2,00–2,20 m Breite – rechts bleiben \(wahrscheinlich, Schilder beachten\)/);
  assert.match(v.text, /max\. 80 km\/h · 2,61 km · bis 19\.12\. · Richtung Linz/);
  assert.strictEqual(R.verdict(rw({ split: true, width: 7.5 }), { width: 1.9 }, "2026-11-30"), null);   // Pkw-breit
});

test("verengte Streifen ohne Ueberleitung: Breite je Streifen unter 3,25 m", () => {
  const v = R.verdict(rw({ width: 6 }), veh, null);   // 2 Streifen auf 6 m
  assert.strictEqual(v.sev, "amber");
  assert.strictEqual(v.title, "Baustelle: Fahrstreifen verengt");
  assert.strictEqual(R.leftLimit(rw({ width: 5.85 })), "narrow");
  assert.strictEqual(R.leftLimit(rw({ width: 6.5 })), null);              // 2 × 3,25 m: normal breit
  assert.strictEqual(R.leftLimit(rw({ lanes: 3, width: 9 })), "narrow");
  assert.strictEqual(R.leftLimit(rw({ lanes: 3, width: 10.5 })), null);
  assert.strictEqual(R.leftLimit(rw({ lanes: 1, width: 3 })), null);      // einspurig: kein linker Streifen
  assert.strictEqual(R.leftLimit(rw({ split: true, width: 8 })), "split");
});

test("Fahrzeug 2,00–2,20 m: nur Hinweis „kann passen“, bis 2,00 m: nichts", () => {
  const v = R.verdict(rw({ width: 6 }), { width: 2.1 }, null);
  assert.strictEqual(v.sev, "info");
  assert.match(v.text, /euer Fahrzeug 2,1 m kann passen, Schild beachten/);
  assert.strictEqual(R.verdict(rw({ width: 6 }), { width: 2.2 }, null).sev, "info");
  assert.strictEqual(R.verdict(rw({ width: 6 }), { width: 2.0 }, null), null);
});

test("enge Baustelle: Breite gegen Fahrzeug + Spiegel", () => {
  const v = R.verdict(rw({ lanes: 1, width: 2.75 }), veh, null);
  assert.strictEqual(v.sev, "amber");
  assert.strictEqual(v.title, "Enge Baustelle: 2,75 m");
  assert.strictEqual(R.verdict(rw({ lanes: 1, width: 2.75 }), { width: 2.0 }, null).sev, "info");   // schmal genug: nur einspurig
});

test("einspurig mit Platz: Hinweis; breit genug und nicht aufgeteilt: nichts", () => {
  assert.strictEqual(R.verdict(rw({ lanes: 1, width: 3.25 }), veh, null).sev, "info");
  assert.strictEqual(R.verdict(rw({ lanes: 1, width: 3.75 }), veh, null), null);
  assert.strictEqual(R.verdict(rw({ width: 6.5 }), veh, null), null);
  assert.strictEqual(R.verdict(rw({ width: null }), veh, null), null);
  assert.strictEqual(R.verdict(rw({ split: true }), veh, "2027-03-01"), null);   // nicht am Reisetag
});

test("kurzfristige Baustelle: „am“ statt „bis“", () => {
  const v = R.verdict(rw({ split: true, short: true, from: "2026-11-25", to: "2026-11-25" }), veh, "2026-11-25");
  assert.match(v.text, /am 25\.11\./);
});

test("samplePoints: hoechstens max, Anfang und Ende dabei", () => {
  const segs = [{ c: Array.from({ length: 5000 }, (_, i) => [48 + i / 1e4, 11]) }, { c: [[49, 12]] }];
  const p = R.samplePoints(segs, 100);
  assert.strictEqual(p.length, 100);
  assert.deepStrictEqual(p[0], [48, 11]);
  assert.deepStrictEqual(p[99], [49, 12]);
  assert.strictEqual(R.samplePoints([{ c: [[1, 2], [3, 4]] }]).length, 2);
});
