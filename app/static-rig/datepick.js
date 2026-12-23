/* Datums- und Uhrzeitwaehler (seit 0.58.1 / 0.58.2): Knopf mit Datum + Monatsblatt statt <input type="date">.
   Das native Feld zeigt je Browser andere Bedienung (Safari: Monat/Jahr-Walze, halb leere „TT.01.JJJJ“).
   Hier: ein Tipp auf den Tag, ‹ › Monat, « » Jahr, „Heute“, „Löschen“, Tastatur (Pfeile, Bild auf/ab, Esc).
   Werte immer ISO „JJJJ-MM-TT“ oder "" (kein Datum). */
(function (root) {
  "use strict";
  const MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
  const WD = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
  const WDL = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
  const pad = (n) => String(n).padStart(2, "0");
  const iso = (y, m, d) => `${y}-${pad(m + 1)}-${pad(d)}`;   // m 0-basiert

  function parse(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ""));
    if (!m) return null;
    const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    return d.getMonth() === Number(m[2]) - 1 ? d : null;   // 2027-02-30 gibt es nicht
  }
  const toIso = (d) => iso(d.getFullYear(), d.getMonth(), d.getDate());
  function addDays(s, n) {
    const d = parse(s);
    if (!d) return s;
    d.setDate(d.getDate() + n);
    return toIso(d);
  }
  /** Monat verschieben, Tag bleibt wo moeglich (31.01. + 1 Monat -> 28./29.02.) */
  function addMonths(s, n) {
    const d = parse(s);
    if (!d) return s;
    const day = d.getDate();
    const t = new Date(d.getFullYear(), d.getMonth() + n, 1);
    const last = new Date(t.getFullYear(), t.getMonth() + 1, 0).getDate();
    return iso(t.getFullYear(), t.getMonth(), Math.min(day, last));
  }
  /** Wochen eines Monats (Montag zuerst), Tage ausserhalb des Monats als null */
  function monthGrid(y, m) {
    const first = (new Date(y, m, 1).getDay() + 6) % 7;
    const days = new Date(y, m + 1, 0).getDate();
    const cells = Array(first).fill(null);
    for (let d = 1; d <= days; d++) cells.push(iso(y, m, d));
    while (cells.length % 7) cells.push(null);
    const weeks = [];
    for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
    return weeks;
  }
  /** "2027-05-29" -> "Sa, 29.05.2027" */
  function label(s) {
    const d = parse(s);
    return d ? `${WDL[d.getDay()]}, ${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()}` : "";
  }
  function todayIso(now) { return toIso(now || new Date()); }
  /** Welcher Tag beim Oeffnen den Fokus hat (und welchen Monat das Blatt zeigt): gewaehlter Wert, sonst `near`
      (z. B. voraussichtliches Ende einer Reise), sonst heute – nie vor `min`. Seit 0.73.0: Ende im Mai nicht ab Dezember klicken. */
  function startFocus(value, near, min, today) {
    const f = parse(value) ? value : parse(near) ? near : today;
    return parse(min) && f < min ? min : f;
  }

  /* ------------------------------------------------------------ DOM */
  let open = null;   // {pop, btn, close}

  function closeOpen(focusBtn) {
    if (!open) return;
    const o = open;
    open = null;
    o.pop.remove();
    document.removeEventListener("pointerdown", o.outside, true);
    window.removeEventListener("scroll", o.place, true);
    window.removeEventListener("resize", o.place);
    if (focusBtn) o.btn.focus();
  }

  /** Ersetzt el durch einen Datumsknopf. opts: {value, onChange(iso|""), placeholder, label, near, min}
      near: Tag, bei dem das Blatt ohne Wert aufgeht; min: fruehester waehlbarer Tag (davor gesperrt). */
  function attach(el, opts) {
    const o = Object.assign({ value: "", placeholder: "Datum wählen", label: "Datum" }, opts || {});
    let value = parse(o.value) ? o.value : "";
    const btn = makeButton(el, "dp-btn");
    const paint = () => {
      btn.innerHTML = `<span aria-hidden="true">📅</span> <span class="${value ? "" : "dp-empty"}">${value ? label(value) : o.placeholder}</span>`;
      btn.setAttribute("aria-label", `${o.label}: ${value ? label(value) : "kein Datum"} – ändern`);
    };
    paint();
    const set = (v) => { value = v; paint(); closeOpen(true); if (o.onChange) o.onChange(v); };
    btn.addEventListener("click", () => {
      if (open && open.btn === btn) { closeOpen(false); return; }
      closeOpen(false);
      showPopup(btn, value, set, o.label, parse(o.min) ? o.min : "", o.near);
    });
    return { get value() { return value; } };
  }

  function showPopup(btn, value, set, title, min, near) {
    const today = todayIso();
    let focus = startFocus(value, near, min, today);
    const pop = document.createElement("div");
    pop.className = "dp-pop";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", title);
    const render = () => {
      const d = parse(focus);
      const y = d.getFullYear(), m = d.getMonth();
      const rows = monthGrid(y, m).map((w) => `<tr>${w.map((c) => c
        ? `<td><button type="button" data-d="${c}" tabindex="${c === focus ? 0 : -1}" class="${[c === value ? "sel" : "", c === today ? "today" : ""].join(" ").trim()}"
            aria-label="${label(c)}"${c === value ? ' aria-pressed="true"' : ""}${min && c < min ? " disabled" : ""}>${Number(c.slice(8))}</button></td>`
        : "<td></td>").join("")}</tr>`).join("");
      pop.innerHTML = `<div class="dp-head">
          <button type="button" data-nav="-12" aria-label="ein Jahr zurück">«</button>
          <button type="button" data-nav="-1" aria-label="einen Monat zurück">‹</button>
          <b aria-live="polite">${MONTHS[m]} ${y}</b>
          <button type="button" data-nav="1" aria-label="einen Monat weiter">›</button>
          <button type="button" data-nav="12" aria-label="ein Jahr weiter">»</button></div>
        <table class="dp-grid"><thead><tr>${WD.map((w) => `<th scope="col">${w}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
        <div class="dp-foot">${min && today < min ? "" : '<button type="button" data-act="today">Heute</button>'}${value ? '<button type="button" data-act="clear">Löschen</button>' : ""}</div>`;
    };
    const focusDay = () => { const b = pop.querySelector(`button[data-d="${focus}"]`); if (b) b.focus(); };
    render();
    pop.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.d) set(b.dataset.d);
      else if (b.dataset.nav) { focus = addMonths(focus, Number(b.dataset.nav)); render(); pop.querySelector(`[data-nav="${b.dataset.nav}"]`).focus(); }
      else if (b.dataset.act === "today") set(today);
      else if (b.dataset.act === "clear") set("");
    });
    pop.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); closeOpen(true); return; }
      if (!e.target.dataset.d) return;
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
      const mon = { PageUp: -1, PageDown: 1 }[e.key];
      if (step == null && mon == null) return;
      e.preventDefault();
      focus = step != null ? addDays(focus, step) : addMonths(focus, mon * (e.shiftKey ? 12 : 1));
      if (min && focus < min) focus = min;   // gesperrte Tage nicht anspringen
      render(); focusDay();
    });
    mount(btn, pop);
    focusDay();
  }

  /** Blatt an <body> haengen, fest am Bildschirm unter/ueber dem Knopf platzieren, Aussenklick/Scroll beobachten.
      Nicht neben den Knopf: hebt sich die Kachel beim Ueberfahren an (transform, seit 0.66.0), bezieht sich
      position: fixed auf die Kachel statt auf den Bildschirm – das Blatt landete ausserhalb des Bildes (0.73.0). */
  function mount(btn, pop) {
    document.body.append(pop);
    // fest am Bildschirm: scrollende Karten/Docks schneiden das Blatt sonst ab; unter dem Knopf, sonst darueber
    const place = () => {
      if (!btn.isConnected) { closeOpen(false); return; }   // Kachel neu gezeichnet -> Blatt gehoert zu keinem Knopf mehr
      const r = btn.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight, vw = window.innerWidth, vh = window.innerHeight;
      const below = r.bottom + 6 + h <= vh - 8 || r.top - 6 - h < 8;
      pop.style.top = `${Math.max(8, below ? r.bottom + 6 : r.top - 6 - h)}px`;
      pop.style.left = `${Math.min(Math.max(8, r.left), Math.max(8, vw - w - 8))}px`;
    };
    place();
    const outside = (e) => { if (!pop.contains(e.target) && e.target !== btn && !btn.contains(e.target)) closeOpen(false); };
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    open = { pop, btn, outside, place };
  }

  /** Knopf an die Stelle von el (mit Anker-Span); id wandert mit */
  function makeButton(el, cls) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = cls;
    btn.setAttribute("aria-haspopup", "dialog");
    if (el.id) btn.id = el.id;
    const wrap = document.createElement("span");
    wrap.className = "dp-wrap";
    wrap.append(btn);
    el.replaceWith(wrap);
    return btn;
  }

  /* ------------------------------------------------------------ Uhrzeit (seit 0.58.2) */
  /** "8:5" / "08:05" / "08:05:00" -> "08:05", sonst null */
  function parseTime(s) {
    const m = /^(\d{1,2}):(\d{1,2})(?::\d{1,2})?$/.exec(String(s || "").trim());
    if (!m) return null;
    const h = Number(m[1]), mi = Number(m[2]);
    return h < 24 && mi < 60 ? `${pad(h)}:${pad(mi)}` : null;
  }
  const HOURS = Array.from({ length: 24 }, (_, h) => pad(h));
  const MINUTES = Array.from({ length: 12 }, (_, i) => pad(i * 5));

  /** Ersetzt el durch einen Uhrzeit-Knopf. opts: {value "HH:MM", onChange("HH:MM"), label} */
  function attachTime(el, opts) {
    const o = Object.assign({ value: "08:30", label: "Uhrzeit" }, opts || {});
    let value = parseTime(o.value) || "08:30";
    const btn = makeButton(el, "dp-btn tp-btn");
    const paint = () => {
      btn.innerHTML = `<span aria-hidden="true">🕗</span> <span>${value} Uhr</span>`;
      btn.setAttribute("aria-label", `${o.label}: ${value} Uhr – ändern`);
    };
    paint();
    const set = (v) => { value = v; paint(); closeOpen(true); if (o.onChange) o.onChange(v); };
    btn.addEventListener("click", () => {
      if (open && open.btn === btn) { closeOpen(false); return; }
      closeOpen(false);
      showTimePopup(btn, value, set, o.label);
    });
    return { get value() { return value; } };
  }

  function showTimePopup(btn, value, set, title) {
    let [h, m] = value.split(":");
    const pop = document.createElement("div");
    pop.className = "dp-pop tp-pop";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", title);
    const grid = (kind, list, cur) => `<div class="tp-grid" data-kind="${kind}" role="group" aria-label="${kind === "h" ? "Stunde" : "Minute"}">${
      list.map((v) => `<button type="button" data-${kind}="${v}" tabindex="${v === cur ? 0 : -1}"${v === cur ? ' class="sel" aria-pressed="true"' : ""}>${v}</button>`).join("")}</div>`;
    const render = () => {
      // Minuten nicht im 5er-Raster (z. B. 08:33): bleibt stehen, bis eine Minute gewaehlt wird
      pop.innerHTML = `<div class="tp-now"><b aria-live="polite">${h}:${m}</b> Uhr</div>
        <div class="tp-cap">Stunde</div>${grid("h", HOURS, h)}
        <div class="tp-cap">Minute</div>${grid("m", MINUTES, m)}
        <div class="dp-foot"><button type="button" data-act="ok">Übernehmen</button></div>`;
    };
    render();
    pop.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.h) { h = b.dataset.h; render(); pop.querySelector(`[data-m="${MINUTES.includes(m) ? m : "00"}"]`).focus(); }
      else if (b.dataset.m) { m = b.dataset.m; set(`${h}:${m}`); }
      else if (b.dataset.act === "ok") set(`${h}:${m}`);
    });
    pop.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); closeOpen(true); return; }
      const g = e.target.closest(".tp-grid");
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -6, ArrowDown: 6 }[e.key];
      if (!g || step == null) return;
      e.preventDefault();
      const bs = [...g.querySelectorAll("button")];
      const i = bs.indexOf(e.target);
      const n = bs[Math.min(Math.max(i + step, 0), bs.length - 1)];
      bs.forEach((b) => { b.tabIndex = b === n ? 0 : -1; });
      n.focus();
    });
    mount(btn, pop);
    (pop.querySelector(".tp-grid[data-kind=h] .sel") || pop.querySelector("[data-h]")).focus();
  }

  const api = { parse, addDays, addMonths, monthGrid, label, todayIso, startFocus, attach, parseTime, attachTime };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.DatePick = api;
})(typeof window !== "undefined" ? window : globalThis);
