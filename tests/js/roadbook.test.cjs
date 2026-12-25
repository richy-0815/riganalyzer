// Roadbook (#98): Kartenausschnitt, Platz am Etappenziel, Auswahl je Etappe, „Adressen kopieren“.
const test = require("node:test");
const assert = require("node:assert");
const R = require("../../app/static-rig/roadbook.js");

test("Kartenausschnitt: alle Punkte liegen im Bild, Kacheln decken es ganz ab", () => {
  for (const pts of [[[52.6, 13.3], [41.5, 2.5]], [[43.86, 6.5], [43.861, 6.501]], [[47, 7], [47, 9]], [[45, 7], [45, 7]]]) {
    const f = R.frame(pts, 700, 300);
    for (const [la, lo] of pts) {
      const [x, y] = f.xy(la, lo);
      assert.ok(x >= 25 && x <= 675 && y >= 25 && y <= 275, `${la},${lo} -> ${x},${y}`);
    }
    assert.ok(Number.isInteger(f.z) && f.z >= 2 && f.z <= 15);
    assert.ok(Math.min(...f.tiles.map((t) => t.left)) <= 0 && Math.min(...f.tiles.map((t) => t.top)) <= 0);
    assert.ok(Math.max(...f.tiles.map((t) => t.left + t.size)) >= 700 && Math.max(...f.tiles.map((t) => t.top + t.size)) >= 300);
    assert.ok(f.tiles.length <= 30, `${f.tiles.length} Kacheln – die Kartenserver schonen`);
    assert.ok(f.tiles.every((t) => t.x >= 0 && t.x < 2 ** f.z && t.y >= 0 && t.y < 2 ** f.z));
  }
});

test("Kartenausschnitt: Lage einer Kachel stimmt mit der Projektion überein", () => {
  const f = R.frame([[48, 8], [49, 10]], 700, 300), t = f.tiles[0], n = 2 ** f.z;
  const lon = t.x / n * 360 - 180, lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * t.y / n))) * 180 / Math.PI;
  const [x, y] = f.xy(lat, lon);
  assert.ok(Math.abs(x - t.left) < 0.01 && Math.abs(y - t.top) < 0.01);
});

test("Pfad: dichte Punkte fallen weg, Anfang und Ende bleiben", () => {
  const xy = (a, b) => [a, b];
  assert.strictEqual(R.path([[0, 0], [0.1, 0], [0.2, 0], [5, 0], [5.1, 0]], xy), "M0.0 0.0L5.0 0.0L5.1 0.0");
});

const END = { lat: 43.859, lon: 6.4984 };
const camp = (name, dLat, extra = {}) => ({ name, lat: END.lat + dLat, lon: END.lon, flags: {}, ...extra });

test("Platz am Ziel: gleicher Name in der Nähe oder praktisch dieselbe Stelle, sonst keiner", () => {
  const camps = [camp("Camping Provençal", 0.002), camp("Le Domaine d'Aucroix", 0.01)];
  assert.strictEqual(R.siteFor("Domaine d'Aucroix, Baume-les-Dames", END, camps).name, "Le Domaine d'Aucroix");
  assert.strictEqual(R.siteFor("Zuhause", END, camps), null, "keine fremde Telefonnummer");
  assert.strictEqual(R.siteFor("Camping", END, camps), null, "„Camping“ allein ist kein Name");
  assert.strictEqual(R.siteFor("Unser Platz", END, [camp("Camping X", 0.0003)]).name, "Camping X");
  assert.strictEqual(R.siteFor("Provencal", END, [camp("Camping Provençal", 0.05)]), null, "zu weit weg");
});

test("Anschrift: Tourismusamt vor Karte vor Suchtreffer", () => {
  assert.strictEqual(R.address({ fr: { a: "Route de Grasse 04120 Castellane" }, flags: { street: "x" } }, ""), "Route de Grasse 04120 Castellane");
  assert.strictEqual(R.address({ flags: { street: "Seestr. 1", postcode: "35578", city: "Wetzlar" } }, "Platz, Irgendwo"), "Seestr. 1, 35578 Wetzlar");
  assert.strictEqual(R.address(null, "Dutenhofener See, Wetzlar"), "Wetzlar");
  assert.strictEqual(R.address({ flags: { city: "Bern" } }, "TCS Camping"), "Bern");
  assert.strictEqual(R.address(null, "Berlin"), "");
});

test("Adressen kopieren: eine Zeile je Ziel, fehlende Angaben hinterlassen keine Lücken", () => {
  const list = [{ n: 1, date: "Sa 05.06.2027", name: "Camping A", address: "Castellane", phone: "+33 1", lat: 43.859, lon: 6.4984 },
    { n: 2, date: "", name: "Berlin", address: "", phone: "", lat: 52.6, lon: 13.3 }];
  assert.strictEqual(R.addressText("Reise", list),
    "Reise\n1. Sa 05.06.2027: Camping A · Castellane · Tel. +33 1 · 43.85900, 6.49840\n2. Berlin · 52.60000, 13.30000");
  assert.strictEqual(R.addressText("", list.slice(1)), "Berlin · 52.60000, 13.30000");
});

test("Engstellen: Rot fehlt nie, gekürzte gelbe werden gezählt", () => {
  const red = Array.from({ length: 20 }, (_, i) => ({ sev: "red", kind: "height", dim: true, km0: 100 - i }));
  const amber = Array.from({ length: 30 }, (_, i) => ({ sev: "amber", kind: i < 3 ? "width" : "singlelane", dim: i < 3, km0: i }));
  const rest = [{ sev: "red", kind: "lez", km0: 1 }, { sev: "amber", kind: "steep", km0: 1 }, { sev: "info", kind: "tunnel", km0: 1 }];
  const full = R.pickIssues([...red, ...amber, ...rest], true), short = R.pickIssues([...red, ...amber, ...rest], false);
  assert.strictEqual(full.list.filter((i) => i.sev === "red").length, 20);
  assert.strictEqual(full.list.length, 20 + R.MAX_AMBER);
  assert.strictEqual(full.more, 30 - R.MAX_AMBER);
  assert.strictEqual(short.list.length, 23);
  assert.strictEqual(short.more, 27);
  assert.deepStrictEqual(full.list.map((i) => i.km0), full.list.map((i) => i.km0).sort((a, b) => a - b));
});

test("Steile Abschnitte: die steilsten zuerst ausgewählt, in Fahrtrichtung gezeigt", () => {
  const st = [9, 14, 8, 10, 20].map((max, i) => ({ max, km0: i }));
  assert.deepStrictEqual(R.pickSteep(st, true), { list: [st[0], st[1], st[3], st[4]], more: 0 });
  assert.deepStrictEqual(R.pickSteep(st, false), { list: [st[1], st[4]], more: 0 });
});

test("Wasser: über die Etappe verteilt, dieselbe Stelle einmal, Campingplätze nur am eigenen Ziel", () => {
  const s = (km, x = {}) => ({ km, lat: 45 + km / 100, lon: 7, dump: true, water: true, osm: `node/${km}`, name: "", ...x });
  const list = [s(10), s(10.1, { name: "Station A" }), s(100), s(205), s(299, { probable: true }), s(300, { probable: true, osm: "way/9" })];
  const w = R.pickWater(list, true, 300, "way/9");
  assert.deepStrictEqual(w.list.map((x) => x.km), [10.1, 100, 205, 300]);
  assert.strictEqual(w.more, 0);
  assert.strictEqual(R.pickWater(list, false, 300, "way/9").list.length, 2);
  assert.deepStrictEqual(R.pickWater(undefined, true, 100), { list: [], more: 0 });
});

test("nächster Ort nur in der Nähe", () => {
  const places = [{ name: "A", lat: 45, lon: 7 }, { name: "B", lat: 45.05, lon: 7 }];
  assert.strictEqual(R.nearPlace({ lat: 45.04, lon: 7 }, places), "B");
  assert.strictEqual(R.nearPlace({ lat: 46, lon: 7 }, places), "");
  assert.strictEqual(R.nearPlace({}, places), "");
});

test("Sätze bekommen genau einen Punkt", () => {
  assert.strictEqual(R.sentences(["Diesel an der Zapfsäule: Gazole", "Erlaubt.", "Winter (1. Nov. bis 31. März)"]), "Diesel an der Zapfsäule: Gazole. Erlaubt. Winter (1. Nov. bis 31. März)");
});

test("Öffnungszeiten auf Deutsch", () => {
  assert.strictEqual(R.hoursDe("Tu,We,Th 09:00-17:00; PH off"), "Di, Mi, Do 09:00–17:00; Feiertag zu");
  assert.strictEqual(R.hoursDe("24/7"), "24/7");
  assert.strictEqual(R.hoursDe(null), "");
});
