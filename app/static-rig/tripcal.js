/* Fahrplan als Kalender (nur RigAnalyzer, Ticket #92 Stufe 3) – reine Funktionen fuer rig.js.
   Baut aus den Zeilen von schedule() eine ICS-Datei (RFC 5545): je Fahrtag ein Termin Abfahrt -> Ankunft,
   Standtage als ganztaegiger Eintrag am Etappenziel. Zeiten als Ortszeit ohne Zeitzone („floating“) – so wie
   sie im Fahrplan stehen, der Kalender zeigt sie in der Zeit, in der man gerade ist.
   Im Browser window.TripCal, in Node per require (tests/js/tripcal.test.cjs). */
(function (root) {
  const pad = (n) => String(n).padStart(2, "0");

  /** Text fuer eine ICS-Eigenschaft: \ ; , und Zeilenumbrueche maskieren */
  const esc = (s) => String(s ?? "").replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r?\n/g, "\\n");

  /** Zeilen ueber 75 Byte (UTF-8) falten – nie mitten in einem Zeichen; Folgezeilen beginnen mit einem Leerzeichen */
  function fold(line) {
    const out = [];
    let cur = "", bytes = 0;
    for (const ch of line) {
      const cp = ch.codePointAt(0), b = cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
      if (bytes + b > (out.length ? 74 : 75)) { out.push(cur); cur = ""; bytes = 0; }
      cur += ch; bytes += b;
    }
    out.push(cur);
    return out.join("\r\n ");
  }

  /** ISO-Datum + Tage -> {y, m, d} (UTC-Rechnung, keine Sommerzeit-Spruenge) */
  function addDays(iso, days) {
    const t = new Date(Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10) + days));
    return { y: t.getUTCFullYear(), m: t.getUTCMonth() + 1, d: t.getUTCDate() };
  }
  const dateVal = (iso, days) => { const x = addDays(iso, days); return `${x.y}${pad(x.m)}${pad(x.d)}`; };
  /** Ortszeit-Stempel; h = Stunden ab Mitternacht des Tages, auch ueber 24 (Ankunft nach Mitternacht) */
  function timeVal(iso, day, h) {
    const min = Math.round(h * 60);
    return `${dateVal(iso, day + Math.floor(min / 1440))}T${pad(Math.floor((min % 1440) / 60))}${pad(min % 60)}00`;
  }
  /** UTC-Stempel fuer DTSTAMP */
  const stampOf = (d) => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");

  const hm = (h) => { const m = Math.round(h * 60); return `${Math.floor(m / 60)}:${pad(m % 60)} h`; };
  const clock = (h) => { const m = Math.round(h * 60); return `${pad(Math.floor(m / 60) % 24)}:${pad(m % 60)}`; };
  const km = (x) => Math.round(x).toLocaleString("de-DE");

  /** Etappenziel aus dem Namen: „Etappe 2: Berlin → Potsdam“ -> „Potsdam“ */
  function dest(name) {
    const s = String(name || "");
    const i = s.lastIndexOf("→");
    return (i >= 0 ? s.slice(i + 1) : s.replace(/^Etappe \d+:?\s*/, "")).trim();
  }
  /** Titel eines Fahrtags: der Etappenname, ohne eigenen „Etappe N“-Anfang davor gesetzt */
  function title(name, n) {
    const s = String(name || "").trim();
    return /^Etappe \d+/.test(s) ? s : s ? `Etappe ${n}: ${s}` : `Etappe ${n}`;
  }
  /** kurzer stabiler Hash (Reisename) – damit UIDs zweier Reisen am selben Tag nicht kollidieren */
  function hash(s) {
    let h = 5381;
    for (const ch of String(s)) h = ((h * 33) ^ ch.codePointAt(0)) >>> 0;
    return h.toString(16);
  }

  /** Beschreibung eines Fahrtags */
  function about(st, n, last) {
    const parts = [`${hm(st.drive)} Fahrt`];
    if (st.pause > 0) parts.push(`${Math.round(st.pause * 60)} min Pause`);
    if (st.stay > 0) parts.push(`${hm(st.stay)} Aufenthalte`);
    const nights = last ? "Ziel der Reise" : st.nights === 1 ? "1 Nacht am Etappenziel" : st.nights > 1 ? `${st.nights} Nächte am Etappenziel` : "weiter am selben Tag";
    return `Etappe ${n} · ${km(st.km)} km · ${parts.join(" + ")}\nab ${clock(st.dep)}, an ${clock(st.arr)} · ${nights}\nZeiten aus dem RigAnalyzer – mit Baustellen, Tankstopps und Gespann oft länger.`;
  }

  /** ICS-Text. trip = {name, date: "YYYY-MM-DD", stamp: "20261223T180000Z",
      stages: [{name, km, drive, pause, stay, day, dep, arr, nights}]} (day/dep/arr/nights wie schedule() in rig.js).
      Ohne gueltiges Startdatum: "". */
  function build(trip) {
    const date = trip && trip.date;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date || "") || !trip.stages || !trip.stages.length) return "";
    const id = `${date}-${hash(trip.name || "")}`;
    const L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//RigAnalyzer//Fahrplan//DE", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
      `X-WR-CALNAME:${esc(trip.name || "Reise")}`];
    const ev = (uid, props) => L.push("BEGIN:VEVENT", `UID:${uid}@riganalyzer`, `DTSTAMP:${trip.stamp}`, ...props, "END:VEVENT");
    trip.stages.forEach((st, i) => {
      const n = i + 1, last = i === trip.stages.length - 1, to = dest(st.name);
      ev(`${id}-${n}-fahrt`, [`DTSTART:${timeVal(date, st.day, st.dep)}`, `DTEND:${timeVal(date, st.day, st.arr)}`,
        `SUMMARY:${esc("🚐 " + title(st.name, n))}`, ...(to ? [`LOCATION:${esc(to)}`] : []), `DESCRIPTION:${esc(about(st, n, last))}`]);
      const rest = last ? 0 : (st.nights || 0) - 1;   // Ankunftstag + Standtage + Abfahrt am Tag day + nights
      if (rest > 0) {
        ev(`${id}-${n}-stand`, [`DTSTART;VALUE=DATE:${dateVal(date, st.day + 1)}`, `DTEND;VALUE=DATE:${dateVal(date, st.day + 1 + rest)}`,
          `SUMMARY:${esc(`⛺ ${rest === 1 ? "Standtag" : `${rest} Standtage`}${to ? " in " + to : ""}`)}`, ...(to ? [`LOCATION:${esc(to)}`] : []),
          "TRANSP:TRANSPARENT", `DESCRIPTION:${esc(`Nach Etappe ${n}, weiter mit Etappe ${n + 1}.`)}`]);
      }
    });
    L.push("END:VCALENDAR");
    return L.map(fold).join("\r\n") + "\r\n";
  }

  /** Dateiname: „fahrplan-provence-2027.ics“ */
  function fileName(name) {
    const s = String(name || "").toLowerCase().replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
      .normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60);
    return `fahrplan${s ? "-" + s : ""}.ics`;
  }

  const api = { build, fileName, fold, esc, dest, title, stampOf, timeVal, dateVal };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TripCal = api;
})(typeof window !== "undefined" ? window : globalThis);
