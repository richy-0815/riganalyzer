// node --test tests/js/  –  Rückmeldung: Herkunftsseite aus ?von= (Proxy: Referrer-Policy no-referrer)
const test = require("node:test");
const assert = require("node:assert");
const F = require("../../app/static/feedback.js");
const O = "https://riganalyzer.petrick.top";

test("von= gewinnt, auch ohne Referrer", () => {
  assert.equal(F.fromPage("?von=%2Fkonto", "", O), "/konto");
  assert.equal(F.fromPage("?von=%2F%23planer", "", O), "/#planer");
});
test("ohne von= weiter der Referrer derselben Seite (lokal ohne Traefik)", () => {
  assert.equal(F.fromPage("", O + "/features.html", O), "/features.html");
  assert.equal(F.fromPage("", "https://evil.example/x", O), "");
});
test("nur eigene Pfade: keine fremden Adressen, kein //, nicht die Rückmeldeseite selbst", () => {
  for (const v of ["https%3A%2F%2Fevil.example%2F", "%2F%2Fevil.example", "javascript%3Aalert(1)", "konto", "%2Frueckmeldung"])
    assert.equal(F.fromPage("?von=" + v, "", O), "", v);
});
test("lang wird gekappt", () => {
  assert.equal(F.fromPage("?von=%2F" + "a".repeat(500), "", O).length, 200);
});

// Anhänge (0.57.0, #51): Vorprüfung im Browser – der Server prüft noch einmal nach Inhalt
const file = (name, type, size) => ({ name, type, size });

test("addFiles: Bilder und Textdateien, Grenzen", () => {
  let r = F.addFiles([], [file("a.png", "image/png", 1000), file("log.TXT", "", 500), file("b.webp", "image/webp", 10)]);
  assert.equal(r.list.length, 3);
  assert.equal(r.error, "");
  r = F.addFiles(r.list, [file("c.png", "image/png", 10)]);
  assert.equal(r.list.length, 3);
  assert.match(r.error, /Höchstens 3/);
  r = F.addFiles([], [file("x.pdf", "application/pdf", 10), file("ok.jpg", "image/jpeg", 10)]);
  assert.deepEqual(r.list.map((f) => f.name), ["ok.jpg"]);
  assert.match(r.error, /nur Bilder/);
  assert.match(F.addFiles([], [file("gross.png", "image/png", 5 * 1024 * 1024 + 1)]).error, /zu groß/);
  assert.match(F.addFiles([], [file("gross.log", "text/plain", 200 * 1024 + 1)]).error, /200 KB/);
  assert.match(F.addFiles([], [file("bild.heic", "image/heic", 10)]).error, /nur Bilder/);
});
