// node --test tests/js/  –  Tourenkatalog (Ticket #97)
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const T = require("../../app/static-rig/touren.js");
const P = require("../../app/static/plantext.js");

const app = path.join(__dirname, "../../app");
const tour = { region: "Italien", arten: ["berge", "wein"], saison: [6, 9], tage: 5, km: 250, gespann: "bedingt",
  etappen: [{ naechte: 2 }, { naechte: 2 }, { naechte: 0 }], special: [],
  laender: [{ cc: "AT", km: 50, motorway_km: 20, toll_km: 0, days: 2 }, { cc: "IT", km: 200, motorway_km: 100, toll_km: 100, days: 2 }] };

test("Standard-Womo ist das Standardprofil der App", () => {
  const src = fs.readFileSync(path.join(app, "static-rig/rig.js"), "utf8");
  const d = src.slice(src.indexOf("const DEFAULTS = {"));
  for (const k of ["height", "width", "length", "weight", "zgg", "cons", "price", "adcons"]) {
    assert.strictEqual(+d.match(new RegExp(`\\b${k}: ([\\d.]+)`))[1], T.WOMO[k], k);
  }
});

test("budget: Diesel, Maut und Nächte wie im Fahrplan", () => {
  const b = T.budget(tour, { objekte: [] });
  assert.deepStrictEqual(b.lines.map((x) => x.key), ["fuel", "adblue", "toll", "nights"]);
  assert.strictEqual(b.nightsTotal, 4);
  const maut = b.lines.find((x) => x.key === "toll");
  assert.ok(Math.abs(maut.min - (12.8 + 12.5 * 0.8)) < 1e-6, String(maut.min));   // Vignette genau, Streckenmaut ±20 %
  assert.strictEqual(T.budget({ ...tour, etappen: undefined }), null);
});

test("passt: jeder Filter für sich, leer = egal", () => {
  assert.ok(T.passt(tour, {}, 300));
  assert.ok(T.passt(tour, { region: "Italien", art: "wein", tage: "5", km: "300", budget: "300", monat: "6" }, 300));
  for (const f of [{ region: "Schweiz" }, { art: "strand" }, { tage: "4" }, { km: "200" }, { budget: "200" }, { monat: "5" }, { monat: "10" }, { gespann: "1" }]) {
    assert.ok(!T.passt(tour, f, 300), JSON.stringify(f));
  }
  assert.ok(T.passt({ ...tour, gespann: "ja" }, { gespann: "1" }, 300));
  // ohne Kennzahlen: nie als „bis 5 Tage“ oder „passt fürs Gespann“ anbieten
  assert.ok(!T.passt({ ...tour, tage: undefined }, { tage: "5" }, null) && !T.passt({ ...tour, gespann: undefined }, { gespann: "1" }, null));
});

test("mitgelieferte Touren: jedes Budget plausibel, Filterstufen teilen den Katalog", () => {
  const stand = JSON.parse(fs.readFileSync(path.join(app, "touren_stand.json"), "utf8"));
  const sonder = JSON.parse(fs.readFileSync(path.join(app, "sondermaut.json"), "utf8"));
  const mitten = Object.entries(stand).map(([slug, k]) => {
    const b = T.budget(k, sonder);
    assert.ok(b.total.min > 50 && b.total.max < 1500, `${slug} ${JSON.stringify(b.total)}`);
    return T.mitte(b);
  });
  for (const g of [300, 400, 500]) {
    const n = mitten.filter((m) => m <= g).length;
    assert.ok(n > 0 && n < mitten.length, `bis ${g} €: ${n} von ${mitten.length}`);
  }
});

test("withApproach: weite Anfahrt wird eigene Etappe, nahe nicht", () => {
  const pts = [{ lat: 45.89, lon: 11.04, name: "Rovereto", stop: false }, { lat: 45.6, lon: 10.5, name: "Salò", stop: true, nights: 1 }];
  const berlin = { lat: 52.5, lon: 13.4, name: "Berlin" };
  const weit = P.withApproach(pts, berlin);
  assert.deepStrictEqual(weit.map((p) => [p.name, !!p.stop]), [["Berlin", false], ["Rovereto", true], ["Salò", true]]);
  assert.strictEqual(weit[1].nights, 1);
  assert.strictEqual(pts[0].stop, false);   // Vorlage bleibt unverändert
  assert.strictEqual(P.withApproach(pts, { lat: 46.07, lon: 11.12, name: "Trient" })[1].stop, false);
  assert.deepStrictEqual(P.withApproach(pts, { lat: 45.891, lon: 11.041, name: "Rovereto Süd" }).map((p) => p.name), ["Rovereto Süd", "Salò"]);
  assert.strictEqual(P.withApproach(Array(25).fill(pts[0]), berlin).length, 25);
});
