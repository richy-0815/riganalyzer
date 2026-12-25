// node --test tests/js/  –  Laender-Regelcheck (#93): Faktenblatt je Land, Filter nach Fahrzeug/Datum, Grenzhinweis
const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");
const L = require("../../app/static-rig/laenderregeln.js");
const DATA = require(path.join(__dirname, "../../app/countryrules.json"));

const womo35 = { heavy: false, trailer: false, date: null, pet: false };
const womo42 = { heavy: true, trailer: false, date: null, pet: false };
const texts = (sh) => sh.groups.flatMap((g) => g.items.map((i) => i.t)).join("\n");

test("Route DE → AT → IT: drei Faktenblätter mit Quelle und Stand", () => {
  for (const cc of ["DE", "AT", "IT"]) {
    const sh = L.sheet(DATA, cc, womo35);
    assert.ok(sh, cc);
    assert.ok(sh.count > 3, `${cc}: zu wenige Regeln`);
    assert.match(sh.as_of, /^\d{4}-\d{2}$/);
    assert.ok(sh.sources.length >= 1 && sh.sources.every((s) => /^https:\/\//.test(s.url)), `${cc}: Quelle`);
    for (const g of sh.groups) for (const i of g.items) assert.ok(i.src && i.src.url, `${cc}: Regel ohne Quelle: ${i.t}`);
  }
});

test("unbekanntes Land: null", () => {
  assert.strictEqual(L.sheet(DATA, "XX", womo35), null);
  assert.strictEqual(L.entryHint(DATA, "XX", womo35), "");
});

test("Womo 4,2 t sieht Regeln über 3,5 t, Womo 3,5 t nicht", () => {
  assert.match(texts(L.sheet(DATA, "FR", womo42)), /Angles morts/);
  assert.doesNotMatch(texts(L.sheet(DATA, "FR", womo35)), /Angles morts/);
  assert.match(texts(L.sheet(DATA, "CH", womo42)), /Feuerlöscher mit 6 kg/);
  assert.doesNotMatch(texts(L.sheet(DATA, "CH", womo35)), /Feuerlöscher/);
  // „nur bis 3,5 t“-Regeln (heavy: false) verschwinden über 3,5 t
  const jan = { date: "2027-01-10", trailer: false, pet: false };
  assert.match(texts(L.sheet(DATA, "SE", { ...jan, heavy: false })), /Bis 3,5 t/);
  assert.doesNotMatch(texts(L.sheet(DATA, "SE", { ...jan, heavy: true })), /Bis 3,5 t/);
  assert.match(texts(L.sheet(DATA, "SE", { ...jan, heavy: true })), /Über 3,5 t/);
});

test("Reise im Januar zeigt Winterpflichten, im Juli nicht", () => {
  const jan = L.sheet(DATA, "AT", { ...womo35, date: "2027-01-15" });
  const jul = L.sheet(DATA, "AT", { ...womo35, date: "2027-07-15" });
  assert.ok(jan.groups.some((g) => g.k === "winter"));
  assert.ok(!jul.groups.some((g) => g.k === "winter"));
  // ohne Datum: Winterregel mit Zeitraum sichtbar
  const any = L.sheet(DATA, "AT", womo35).groups.find((g) => g.k === "winter");
  assert.ok(any && any.items.some((i) => i.period === "1. Nov. bis 15. Apr."));
  // „relevant“ (situativ, ohne gesetzlichen Zeitraum) im Juli ebenfalls weg
  assert.ok(!L.sheet(DATA, "DE", { ...womo35, date: "2027-07-15" }).groups.some((g) => g.k === "winter"));
  assert.ok(L.sheet(DATA, "DE", { ...womo35, date: "2027-01-15" }).groups.some((g) => g.k === "winter"));
  // Licht in Kroatien nur im Winterhalbjahr
  assert.ok(L.sheet(DATA, "HR", { ...womo35, date: "2027-12-01" }).groups.some((g) => g.k === "licht"));
  assert.ok(!L.sheet(DATA, "HR", { ...womo35, date: "2027-06-01" }).groups.some((g) => g.k === "licht"));
});

test("Zeitraum über den Jahreswechsel", () => {
  assert.ok(L.inRange("2027-01-05", ["11-01", "04-15"]));
  assert.ok(L.inRange("2027-11-01", ["11-01", "04-15"]));
  assert.ok(!L.inRange("2027-04-16", ["11-01", "04-15"]));
  assert.ok(L.inRange("2027-06-01", ["05-01", "09-30"]));
});

test("Gespann- und Haustier-Regeln nur mit Haken", () => {
  assert.doesNotMatch(texts(L.sheet(DATA, "LU", womo35)), /50 m Abstand/);
  assert.match(texts(L.sheet(DATA, "LU", { ...womo35, trailer: true })), /50 m Abstand/);
  const no = L.sheet(DATA, "NO", womo35);
  assert.doesNotMatch(texts(no), /Bandwurm/);
  assert.ok(no.petHidden >= 2);   // EU-Grundregel + Bandwurm
  const pet = L.sheet(DATA, "NO", { ...womo35, pet: true });
  assert.match(texts(pet), /Bandwurm/);
  assert.match(texts(pet), /Heimtierausweis/);
  assert.strictEqual(pet.petHidden, 0);
});

test("Diesel-Name im Abschnitt Tanken, Pannenhilfe ADAC nur im Ausland", () => {
  const fr = L.sheet(DATA, "FR", womo35);
  const sprit = fr.groups.find((g) => g.k === "sprit");
  assert.match(sprit.items[0].t, /Gazole/);
  assert.match(sprit.items[0].src.url, /fdm\.dk/);
  assert.match(texts(fr), /\+49 89 22 22 22/);
  assert.doesNotMatch(texts(L.sheet(DATA, "DE", womo35)), /\+49 89 22 22 22/);
});

test("Dashcam in jedem Land, eigener Abschnitt nach Unterwegs", () => {
  for (const cc of Object.keys(DATA.countries)) {
    const sh = L.sheet(DATA, cc, womo35);
    const ks = sh.groups.map((g) => g.k);
    const dash = sh.groups.find((g) => g.k === "dashcam");
    assert.ok(dash && dash.items.length === 1, cc);
    assert.ok(dash.items[0].src && dash.items[0].src.url, cc);
    if (ks.includes("verkehr")) assert.ok(ks.indexOf("verkehr") < ks.indexOf("dashcam"), cc);
  }
  assert.match(texts(L.sheet(DATA, "AT", womo35)), /Datenschutzbehörde/);
  assert.match(L.entryHint(DATA, "AT", womo35), /Dashcam nur mit Genehmigung/);
  assert.match(texts(L.sheet(DATA, "SE", womo35)), /Warnweste: keine genaue Regelung/);
});

test("Hinweis beim Grenzübertritt: Kurztexte passend zum Fahrzeug", () => {
  const h35 = L.entryHint(DATA, "FR", { ...womo35, date: "2027-07-01" });
  assert.match(h35, /Warnweste/);
  assert.doesNotMatch(h35, /Toter-Winkel/);
  assert.doesNotMatch(h35, /Winterpflicht/);
  assert.match(L.entryHint(DATA, "FR", { ...womo42, date: "2027-01-10" }), /Toter-Winkel-Aufkleber.*Winterpflicht|Winterpflicht.*Toter-Winkel/);
  assert.match(L.entryHint(DATA, "IT", womo35), /Licht außerorts/);
});

test("Grenzübertritte einer Reise in Routenreihenfolge", () => {
  const stages = [
    [{ cc: "DE", km: 300, enter_km: 0 }, { cc: "AT", km: 80, enter_km: 300 }],
    [{ cc: "IT", km: 150, enter_km: 120 }, { cc: "AT", km: 120, enter_km: 0 }],
    [{ cc: "IT", km: 200, enter_km: 0 }],
  ];
  assert.deepStrictEqual(L.crossings(stages), [{ stage: 0, cc: "AT" }, { stage: 1, cc: "IT" }]);
  // alte Ergebnisse ohne enter_km: neue Laender je Etappe, Startland zaehlt nicht
  assert.deepStrictEqual(L.crossings([[{ cc: "DE", km: 1 }], [{ cc: "FR", km: 9 }, { cc: "DE", km: 3 }]]), [{ stage: 1, cc: "FR" }]);
  assert.deepStrictEqual(L.crossings([]), []);
});

test("Pflege: Daten vollständig und nicht älter als 12 Monate", () => {
  assert.deepStrictEqual(L.stale(DATA, "2026-12-23"), []);
  const old = { ...DATA, countries: { ...DATA.countries, DE: { ...DATA.countries.DE, as_of: "2025-06" } } };
  assert.match(L.stale(old, "2026-12-23").join(), /DE: Stand 2025-06/);
  const noSrc = { ...DATA, countries: { XX: { name: "X", as_of: "2026-12", rules: [{ k: "pflicht", t: "ohne" }] } } };
  assert.match(L.stale(noSrc, "2026-12-23").join(), /ohne Quelle/);
});

test("Tankplan (#116): Land je km aus den Länderwechseln, Diesel-Name nur wo er anders heißt", () => {
  const runs = [{ cc: "DE", km: 0 }, { cc: "FR", km: 120.5 }, { cc: "ES", km: 800 }];
  assert.strictEqual(L.countryAt(runs, 0), "DE");
  assert.strictEqual(L.countryAt(runs, 120.4), "DE");
  assert.strictEqual(L.countryAt(runs, 120.5), "FR");
  assert.strictEqual(L.countryAt(runs, 950), "ES");
  assert.strictEqual(L.countryAt(null, 10), null);
  assert.strictEqual(L.countryAt([], 10), null);
  assert.strictEqual(L.dieselName(DATA, "FR"), "Gazole");
  assert.strictEqual(L.dieselName(DATA, "CZ"), "Nafta");
  assert.strictEqual(L.dieselName(DATA, "DE"), null);
  assert.strictEqual(L.dieselName(DATA, "AT"), null);
  assert.strictEqual(L.dieselName(DATA, "XX"), null);
});
