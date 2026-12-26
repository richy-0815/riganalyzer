/* Planungsmaske „Route planen“ (RigAnalyzer, seit 0.90.0): Kacheln, Schalter und Regler statt Auswahlfeldern.
   Die Felder #pl-prefer, #pl-nights und #pl-split bleiben als unsichtbarer Speicher – planner.js liest, speichert und
   laedt sie wie bisher; hier wird nur gespiegelt. Im Browser window.PlanForm, in Node per require. */
(function (root) {
  "use strict";
  const PREFER = { fast: "Schnellste", short: "Kürzeste", eco: "Spritsparend", balanced: "Ausgewogen" };

  const und = (a) => (a.length > 1 ? `${a.slice(0, -1).join(", ")} und ${a[a.length - 1]}` : a.join(""));

  /** Tageslimit in Worten (je Stunde 100 km, wie nightsBody in planner.js) */
  function limitText(h) {
    return h ? `höchstens ${h} h oder ${(h * 100).toLocaleString("de-DE", { useGrouping: "always" })} km` : "kein Tageslimit";
  }

  /** Wirkt „Etappen verteilen“? Nur mit Tageslimit oder eigenem Limit einer Etappe (own: Stunden, 0 = aus, null = Standard). */
  function splitActive(h, own) {
    return h > 0 || (own || []).some((v) => v > 0);
  }

  /** Zeile unter dem Planen-Knopf */
  function summary(s) {
    if (s.n < 2) return s.n ? "Es fehlt noch das Ziel." : "Setzt zuerst Start und Ziel.";
    const no = [];
    if (s.ab === "off") no.push("Autobahn");
    if (s.toll) no.push("Maut");
    if (s.ferry) no.push("Fähren");
    if (s.lez) no.push("Umweltzonen");
    no.push(...s.countries);
    return [`${s.n} Punkte`, PREFER[s.prefer], s.ab === "on" ? "mit Autobahn" : s.ab === "mixed" ? "Autobahn gemischt" : "",
      no.length ? `ohne ${und(no)}` : "", s.hours ? `höchstens ${s.hours} h am Tag` : "kein Tageslimit"].filter(Boolean).join(" · ");
  }

  const api = { limitText, splitActive, summary };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }
  root.PlanForm = api;

  const $ = (id) => document.getElementById(id);
  const form = $("plan-form");
  if (!form) return;
  const prefer = $("pl-prefer"), nights = $("pl-nights"), split = $("pl-split");
  const range = $("pf-hours"), onoff = $("pf-limit");
  let lastHours = 5, ctx = null, laender = null;

  function set(sel, value) {   // wie eine Auswahl von Hand: planner.js haengt am change-Ereignis
    if (sel.value === String(value)) return;
    sel.value = String(value);
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }
  form.addEventListener("change", (e) => {
    if (e.target.name === "pf-prefer") set(prefer, e.target.value);
    else if (e.target.name === "pf-split") set(split, e.target.value);
    else if (e.target === range) set(nights, range.value);
    else if (e.target === onoff) set(nights, onoff.checked ? lastHours : 0);
  });
  range.addEventListener("input", () => showHours(+range.value));
  form.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", () => {
    set(nights, Math.min(12, Math.max(2, +range.value + +b.dataset.step)));
  }));

  function showHours(h) {
    $("pf-hours-txt").textContent = limitText(h);
    range.setAttribute("aria-valuetext", limitText(h));
    range.style.setProperty("--p", `${((+range.value - 2) / 10) * 100}%`);
  }

  // Laender: Liste kommt erst beim ersten Aufklappen vom Server
  const landBtn = $("pf-land"), landBox = $("pf-laender");
  function drawLaender() {
    if (!laender) return;
    const off = new Set((ctx ? ctx.countries : []).map((c) => c.cc));
    landBox.querySelectorAll("[data-land]").forEach((b) => b.setAttribute("aria-pressed", String(off.has(b.dataset.land))));
  }
  async function loadLaender() {
    const hint = document.createElement("p");
    hint.className = "hint"; hint.textContent = "Länder werden geladen …";
    landBox.replaceChildren(hint);
    try {
      const r = await fetch("/api/plan/countries");
      if (!r.ok) throw new Error(String(r.status));
      laender = (await r.json()).countries;
      hint.textContent = "Antippen, was ihr meiden wollt. Liegt ein Punkt eurer Tour im Land, bleibt es erlaubt.";
      const list = document.createElement("div");
      list.className = "pf-land-list";
      list.append(...laender.map((c) => {
        const b = document.createElement("button");
        b.type = "button"; b.dataset.land = c.cc; b.textContent = c.name;
        b.setAttribute("aria-label", `${c.name} meiden`);
        b.addEventListener("click", () => root.planner.toggleCountry(c.cc, c.name));
        return b;
      }));
      landBox.append(list);
      drawLaender();
    } catch {
      laender = null;
      hint.textContent = "Die Länder ließen sich nicht laden. Klappt die Auswahl zu und wieder auf.";
    }
  }
  landBtn.addEventListener("click", () => {
    const open = landBox.hidden;
    landBox.hidden = !open;
    landBtn.setAttribute("aria-expanded", String(open));
    if (open && !laender) loadLaender();
  });
  $("pf-info").addEventListener("click", () => {
    const open = $("pf-help").hidden;
    $("pf-help").hidden = !open;
    $("pf-info").setAttribute("aria-expanded", String(open));
  });

  /** Anzeige an den Stand im Planer angleichen. c: {n, ab, toll, ferry, lez, lezWaits, countries: [{cc, name}], own} */
  api.sync = (c) => {
    if (c) ctx = c;
    if (!ctx) return;
    const h = +nights.value || 0;
    if (h) lastHours = h;
    range.value = String(lastHours);
    onoff.checked = h > 0;
    form.querySelectorAll("#pf-hours, [data-step]").forEach((el) => { el.disabled = !h; });
    form.querySelector('[data-step="-1"]').disabled = !h || h <= 2;
    form.querySelector('[data-step="1"]').disabled = !h || h >= 12;
    showHours(h);
    form.querySelectorAll('[name="pf-prefer"]').forEach((r) => { r.checked = r.value === prefer.value; });
    form.querySelectorAll('[name="pf-split"]').forEach((r) => { r.checked = r.value === split.value; });
    $("pf-split-set").disabled = !splitActive(h, ctx.own);
    const n = ctx.countries.length;
    landBtn.dataset.state = n ? "off" : "on";
    landBtn.querySelector(".ab-txt").textContent = n ? `${n} ohne` : "alle";
    drawLaender();
    $("pf-lez-hint").hidden = !ctx.lezWaits;
    $("pl-go-sum").textContent = summary({ ...ctx, countries: ctx.countries.map((x) => x.name), prefer: prefer.value, hours: h });
  };
  [prefer, nights, split].forEach((s) => s.addEventListener("change", () => api.sync()));
})(typeof window !== "undefined" ? window : globalThis);
