// node --test tests/js/  –  Reisebudget (Ticket #96)
const test = require("node:test");
const assert = require("node:assert");
const B = require("../../app/static-rig/budget.js");

const near = (a, b) => Math.abs(a - b) < 1e-9;

test("parseCharge: Beträge an der Währung, Spannen, Dezimalkomma, CHF umgerechnet", () => {
  assert.deepStrictEqual(B.parseCharge("20 EUR"), { min: 20, max: 20 });
  assert.deepStrictEqual(B.parseCharge("15-25 €"), { min: 15, max: 25 });
  assert.deepStrictEqual(B.parseCharge("€ 12,50"), { min: 12.5, max: 12.5 });
  assert.deepStrictEqual(B.parseCharge("20"), { min: 20, max: 20 });
  assert.deepStrictEqual(B.parseCharge("gratis"), { min: 0, max: 0 });
  const c = B.parseCharge("CHF 30");
  assert.ok(near(c.min, 30 * B.CHF_EUR) && near(c.max, 30 * B.CHF_EUR));
});

test("parseCharge: Zuschläge je Person/Stunde/Strom/Kurtaxe zählen nicht, Personenzahl in Klammern auch nicht", () => {
  assert.deepStrictEqual(B.parseCharge("20 EUR/night; 5 EUR/person"), { min: 20, max: 20 });
  assert.deepStrictEqual(B.parseCharge("20 EUR (2 Personen)"), { min: 20, max: 20 });
  assert.deepStrictEqual(B.parseCharge("Wohnmobil 18 €, Strom 3 €/kWh"), { min: 18, max: 18 });
  assert.deepStrictEqual(B.parseCharge("15 EUR + 2 EUR Kurtaxe"), { min: 15, max: 15 });
  assert.strictEqual(B.parseCharge("1 EUR/hour"), null);
  assert.strictEqual(B.parseCharge("10 € pro Person"), null);
});

test("parseCharge: fremde Währung, Unsinn und Riesenbeträge -> null", () => {
  assert.strictEqual(B.parseCharge("£15"), null);
  assert.strictEqual(B.parseCharge("200 NOK"), null);
  assert.strictEqual(B.parseCharge("yes"), null);
  assert.strictEqual(B.parseCharge(""), null);
  assert.strictEqual(B.parseCharge("900 EUR"), null);
});

test("guessKind: nur das Ziel nach dem letzten Pfeil", () => {
  assert.strictEqual(B.guessKind("Etappe 6: Camping de l'Espiguette → Camping Terra Verdon, Castellane"), "camp_site");
  assert.strictEqual(B.guessKind("Etappe 2: Dutenhofener See → Domaine d'Aucroix, Baume-les-Dames"), "camp_site");
  assert.strictEqual(B.guessKind("Etappe 3: Camping X → Aire de camping-car, Sète"), "caravan_site");   // Stellplatz, trotz „camping“
  assert.strictEqual(B.guessKind("Etappe 4: Camping X → Wohnmobilstellplatz am See"), "caravan_site");
  assert.strictEqual(B.guessKind("Etappe 1: Camping X → Dutenhofener See, Wetzlar"), null);
});

test("nightPrice: eigener Preis > OSM charge > fee=no > Art > geraten > unbekannt", () => {
  assert.deepStrictEqual(B.nightPrice({ price: 22, charge: "30 EUR", kind: "camp_site" }), { min: 22, max: 22, src: "own", kind: "camp_site" });
  assert.deepStrictEqual(B.nightPrice({ charge: "20 EUR", kind: "caravan_site" }), { min: 20, max: 20, src: "osm", kind: "caravan_site", text: "20 EUR" });
  assert.deepStrictEqual(B.nightPrice({ fee: false, kind: "caravan_site" }), { min: 0, max: 0, src: "osm", kind: "caravan_site", text: "kostenlos" });
  assert.deepStrictEqual(B.nightPrice({ kind: "camp_site" }), { min: 30, max: 50, src: "kind", kind: "camp_site" });
  assert.deepStrictEqual(B.nightPrice({ name: "A → Camping B" }), { min: 30, max: 50, src: "guess", kind: "camp_site" });
  assert.deepStrictEqual(B.nightPrice({ name: "A → Dutenhofener See" }), { min: 12, max: 50, src: "unknown", kind: null });
});

test("nightPrice: eure gewählte Art schlägt OSM, „frei“ ist 0 €, eigene Standardpreise gelten", () => {
  assert.deepStrictEqual(B.nightPrice({ site: "camp_site", charge: "20 EUR", kind: "caravan_site" }), { min: 30, max: 50, src: "kind", kind: "camp_site" });
  assert.deepStrictEqual(B.nightPrice({ site: "free", charge: "20 EUR" }), { min: 0, max: 0, src: "kind", kind: "free" });
  assert.deepStrictEqual(B.nightPrice({ kind: "caravan_site" }, { caravan_site: [8, 15] }), { min: 8, max: 15, src: "kind", kind: "caravan_site" });
});

test("tollSpan: feste Beträge fest, geschätzte ±20 %, CHF in Euro", () => {
  const t = { rows: [{ eur: 100, chf: 0, exact: false }, { eur: 12.8, chf: 0, exact: true }, { eur: 0, chf: 40, exact: true }], special: [{ eur: 15, chf: 0, exact: true }] };
  const s = B.tollSpan(t), fix = 12.8 + 40 * B.CHF_EUR + 15;
  assert.ok(near(s.min, 80 + fix) && near(s.max, 120 + fix));
  assert.deepStrictEqual(B.tollSpan(null), { min: 0, max: 0 });
});

test("build: Summe = Diesel + AdBlue + Maut + Nächte + eigene Posten; Ziel-Nächte zählen nicht", () => {
  const rows = [{ nights: 1, name: "A → Camping X" }, { nights: 3, name: "X → Y" }, { nights: 5, name: "Y → Ziel" }];
  const b = B.build({ rows, sites: [{}, { charge: "20 EUR", kind: "caravan_site" }], liters: 100, price: 1.8, adLiters: 10,
    toll: { rows: [{ eur: 50, chf: 0, exact: true }] }, items: [{ name: "Fähre", eur: 120 }, { name: "leer", eur: "" }], persons: 2, days: 5 });
  assert.deepStrictEqual(b.lines.map((x) => x.key), ["fuel", "adblue", "toll", "nights", "own0"]);
  const fuel = b.lines[0];
  assert.ok(near(fuel.min, 100 * 1.7) && near(fuel.max, 105 * 1.9));
  assert.ok(near(b.lines[1].min, 8) && near(b.lines[1].max, 15));
  assert.strictEqual(b.nightsTotal, 4);
  assert.deepStrictEqual([b.nights[1].min, b.nights[1].max, b.nights[1].src], [60, 60, "osm"]);   // 3 × 20 € laut OSM
  assert.deepStrictEqual([b.nights[0].min, b.nights[0].max], [30, 50]);
  assert.strictEqual(b.lines[3].label, "Übernachtungen (4 Nächte)");
  const sum = b.lines.reduce((a, x) => a + x.min, 0);
  assert.ok(near(b.total.min, sum) && near(b.total.min, 170 + 8 + 50 + 90 + 120));
  assert.ok(near(b.perDay.min, b.total.min / 5) && near(b.perPerson.max, b.total.max / 2));
});

test("build: ohne Literpreis kein Diesel, eine Person ohne „pro Person“, ohne Posten leer", () => {
  const b = B.build({ rows: [{ nights: 0, name: "A → B" }], liters: 80, price: 0, persons: 1 });
  assert.deepStrictEqual(b.lines, []);
  assert.strictEqual(b.perPerson, null);
  assert.strictEqual(B.headline(b), "");
});

test("fmt und headline", () => {
  assert.strictEqual(B.fmt({ min: 754.4, max: 974.2 }), "754–974 €");
  assert.strictEqual(B.fmt({ min: 20, max: 20.2 }), "20 €");
  assert.strictEqual(B.fmt({ min: 1234, max: 2345 }), "1.234–2.345 €");
  const b = B.build({ rows: [{ nights: 2, name: "A → Camping B" }, { nights: 0, name: "B → C" }], items: [], persons: 2, days: 3 });
  assert.strictEqual(B.headline(b), "Reisebudget 60–100 € · 20–33 € pro Tag · 30–50 € pro Person");
});

test("srcText nennt die Herkunft", () => {
  assert.strictEqual(B.srcText({ src: "osm", text: "20 EUR" }), "laut OSM (20 EUR)");
  assert.strictEqual(B.srcText({ src: "guess", kind: "camp_site" }), "Camping (aus dem Namen geschätzt)");
  assert.strictEqual(B.srcText({ src: "own" }), "eigener Preis");
  assert.strictEqual(B.srcText({ src: "unknown" }), "Art unbekannt");
});

test("clean: Grenzen wie der Server", () => {
  assert.deepStrictEqual(B.clean({ persons: 2.7, items: [{ name: "Fähre", eur: "85,5" }, { name: "x".repeat(80), eur: -3 }],
    rates: { caravan_site: [25, 10], camp_site: [1, 999], free: [5, 5] } }),
  { persons: 2, items: [{ name: "Fähre", eur: 85.5 }, { name: "x".repeat(60), eur: null }], rates: { caravan_site: [10, 25] } });
  assert.deepStrictEqual(B.clean(null), {});
  assert.deepStrictEqual(B.clean({ persons: 0 }), {});
});
