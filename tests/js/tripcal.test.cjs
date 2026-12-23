// node --test tests/js/  –  Fahrplan als Kalender-Datei (Ticket #92 Stufe 3)
const test = require("node:test");
const assert = require("node:assert");
const C = require("../../app/static-rig/tripcal.js");

const STAMP = "20261223T180000Z";
const stages = [
  { name: "Etappe 1: Egelsbach → Lyon", km: 612.4, drive: 6.5, pause: 1.25, stay: 0, day: 0, dep: 8.5, arr: 16.25, nights: 3 },
  { name: "Etappe 2: Lyon → Castellane", km: 330, drive: 4.2, pause: 0.75, stay: 1, day: 3, dep: 8.5, arr: 14.45, nights: 1 },
  { name: "Etappe 3: Castellane → Moustiers-Sainte-Marie, Lac de Sainte-Croix", km: 45, drive: 1, pause: 0, stay: 0, day: 4, dep: 8.5, arr: 9.5, nights: 0 },
];
const ics = (extra = {}) => C.build({ name: "Verdon 2027", date: "2027-06-01", stamp: STAMP, stages, ...extra });
// entfaltete Eigenschaften je Termin
function events(text) {
  const lines = text.replace(/\r\n /g, "").split("\r\n");
  const out = [];
  let cur = null;
  for (const l of lines) {
    if (l === "BEGIN:VEVENT") cur = {};
    else if (l === "END:VEVENT") { out.push(cur); cur = null; }
    else if (cur) { const k = l.indexOf(":"); cur[l.slice(0, k)] = l.slice(k + 1); }
  }
  return out;
}

test("build: ohne Startdatum oder Etappen keine Datei", () => {
  assert.strictEqual(C.build({ name: "x", date: "", stamp: STAMP, stages }), "");
  assert.strictEqual(C.build({ name: "x", date: "2027-06-01", stamp: STAMP, stages: [] }), "");
  assert.strictEqual(C.build(null), "");
});

test("build: Kalender-Rahmen mit CRLF, Name der Reise", () => {
  const t = ics();
  assert.ok(t.startsWith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//RigAnalyzer//Fahrplan//DE\r\n"));
  assert.ok(t.endsWith("END:VCALENDAR\r\n"));
  assert.ok(t.includes("X-WR-CALNAME:Verdon 2027\r\n"));
  assert.ok(!/[^\r]\n/.test(t), "nur CRLF");
});

test("build: je Fahrtag ein Termin Abfahrt -> Ankunft, Standtage ganztägig", () => {
  const ev = events(ics());
  assert.strictEqual(ev.length, 4);   // 3 Fahrtage + 1 Block Standtage in Lyon
  const [f1, s1, f2, f3] = ev;
  assert.strictEqual(f1.DTSTART, "20270601T083000");
  assert.strictEqual(f1.DTEND, "20270601T161500");
  assert.strictEqual(f1.SUMMARY, "🚐 Etappe 1: Egelsbach → Lyon");
  assert.strictEqual(f1.LOCATION, "Lyon");
  // 3 Nächte in Lyon: Ankunft 01.06., Standtage 02.+03.06., weiter am 04.06. (DTEND exklusiv)
  assert.strictEqual(s1["DTSTART;VALUE=DATE"], "20270602");
  assert.strictEqual(s1["DTEND;VALUE=DATE"], "20270604");
  assert.strictEqual(s1.SUMMARY, "⛺ 2 Standtage in Lyon");
  assert.strictEqual(s1.TRANSP, "TRANSPARENT");
  assert.strictEqual(f2.DTSTART, "20270604T083000");
  assert.strictEqual(f2.DTEND, "20270604T142700");
  assert.strictEqual(f3.DTSTART, "20270605T083000");
  assert.strictEqual(f3.LOCATION, "Moustiers-Sainte-Marie\\, Lac de Sainte-Croix");
});

test("build: Beschreibung mit Strecke, Fahrzeit, Pause, Aufenthalten und Nächten", () => {
  const [f1, , f2, f3] = events(ics());
  assert.ok(f1.DESCRIPTION.startsWith("Etappe 1 · 612 km · 6:30 h Fahrt + 75 min Pause\\nab 08:30\\, an 16:15 · 3 Nächte am Etappenziel"));
  assert.ok(f2.DESCRIPTION.includes("+ 1:00 h Aufenthalte"));
  assert.ok(f2.DESCRIPTION.includes("1 Nacht am Etappenziel"));
  assert.ok(f3.DESCRIPTION.includes("Ziel der Reise"));
});

test("build: Ankunft nach Mitternacht landet am nächsten Tag, Monatswechsel stimmt", () => {
  const [f] = events(C.build({ name: "x", date: "2027-06-30", stamp: STAMP, stages: [{ name: "Lang", km: 1100, drive: 14, pause: 2, stay: 0, day: 0, dep: 9, arr: 25.5, nights: 0 }] }));
  assert.strictEqual(f.DTSTART, "20270630T090000");
  assert.strictEqual(f.DTEND, "20270701T013000");
  assert.strictEqual(f.SUMMARY, "🚐 Etappe 1: Lang");
});

test("build: eindeutige, stabile UIDs je Reise; DTSTAMP gesetzt", () => {
  const a = events(ics()), b = events(ics()), c = events(ics({ name: "Andere Reise" }));
  const uids = a.map((e) => e.UID);
  assert.strictEqual(new Set(uids).size, uids.length);
  assert.deepStrictEqual(uids, b.map((e) => e.UID));
  assert.notDeepStrictEqual(uids, c.map((e) => e.UID));
  assert.ok(uids.every((u) => u.endsWith("@riganalyzer")));
  assert.ok(a.every((e) => e.DTSTAMP === STAMP));
});

test("build: keine Standtage bei 1 Nacht, 0 Nächten und am Ziel", () => {
  const ev = events(C.build({ name: "x", date: "2027-06-01", stamp: STAMP, stages: [
    { ...stages[0], nights: 1 }, { ...stages[1], day: 1, nights: 0 }, { ...stages[2], day: 1, nights: 5 }] }));
  assert.strictEqual(ev.length, 3);
  assert.ok(ev.every((e) => !("DTSTART;VALUE=DATE" in e)));
});

test("fold: höchstens 75 Byte je Zeile, Umlaute und Emoji nie zerteilt", () => {
  const long = "DESCRIPTION:" + "Grüße aus Moustiers 🚐 ".repeat(12);
  const f = C.fold(long);
  for (const l of f.split("\r\n")) assert.ok(Buffer.byteLength(l, "utf8") <= 75, l);
  assert.strictEqual(f.replace(/\r\n /g, ""), long);
  assert.strictEqual(C.fold("kurz"), "kurz");
});

test("esc: Komma, Semikolon, Backslash, Zeilenumbruch", () => {
  assert.strictEqual(C.esc("a,b;c\\d\ne"), "a\\,b\\;c\\\\d\\ne");
});

test("dest/title: Etappenziel aus dem Namen", () => {
  assert.strictEqual(C.dest("Etappe 2: Berlin → Potsdam"), "Potsdam");
  assert.strictEqual(C.dest("Etappe 3"), "");
  assert.strictEqual(C.dest("Camping Lyon"), "Camping Lyon");
  assert.strictEqual(C.title("Berlin → Potsdam", 2), "Etappe 2: Berlin → Potsdam");
  assert.strictEqual(C.title("Etappe 2", 2), "Etappe 2");
  assert.strictEqual(C.title("", 4), "Etappe 4");
});

test("fileName: Umlaute umschreiben, Sonderzeichen raus", () => {
  assert.strictEqual(C.fileName("Südfrankreich & Verdon 2027!"), "fahrplan-suedfrankreich-verdon-2027.ics");
  assert.strictEqual(C.fileName(""), "fahrplan.ics");
});

test("stampOf: UTC ohne Trennzeichen", () => {
  assert.strictEqual(C.stampOf(new Date(Date.UTC(2026, 11, 23, 17, 5, 9))), "20261223T170509Z");
});
