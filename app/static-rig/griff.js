/* Griffige Kacheln der RigAnalyzer-Hauptseite (seit 0.66.0, #86):
   - Streckenband im Ergebnis: ganze Tour in Etappenfarben mit Engstellen und Tankstopps; ziehen rastet ein,
     loslassen springt auf der Karte dorthin.
   - Kopfzeile einer Kachel klappt auf/zu; an ihr lässt sich die Kachel verschieben (Handy: kurz halten).
   Speichern und Standard-Anordnung bleiben in /static/dock.js (Dock.save/Dock.layout).
   Reine Funktionen auch für node --test; im Browser nach rig.js geladen. */
(function () {
  /** Engstellen (rot/gelb, ohne Umweltzonen und Steigungen) + Tankstopps nach km: [{k: "no"|"w"|"f", km, lat, lon, t, d}] */
  function points(issues, stops) {
    const out = issues.filter((i) => (i.sev === "red" || i.sev === "amber") && i.kind !== "lez" && i.kind !== "steep" && i.lat != null)
      .map((i) => ({ k: i.sev === "red" ? "no" : "w", km: i.km0, lat: i.lat, lon: i.lon, t: i.title, d: i.detail }));
    stops.forEach((s, n) => out.push({ k: "f", km: s.km, lat: s.lat, lon: s.lon, t: `Tankstopp ${n + 1}: ${s.name || "Tankstelle"}`,
      d: `ca. ${Math.round(s.liters)} l tanken` }));
    return out.sort((a, b) => a.km - b.km);
  }
  /** Nächster Punkt höchstens tol km entfernt, sonst -1 */
  function nearest(pts, km, tol) {
    let best = -1, d = tol;
    pts.forEach((p, i) => { const x = Math.abs(p.km - km); if (x <= d) { d = x; best = i; } });
    return best;
  }
  /** Punkt vor (dir -1) oder hinter (dir 1) km, -1 = keiner; cur = eingerasteter Punkt (auch bei gleichem km weiter) */
  function step(pts, km, dir, cur = -1) {
    if (cur >= 0) return cur + dir < pts.length ? cur + dir : -1;
    if (dir > 0) return pts.findIndex((p) => p.km > km);
    for (let i = pts.length - 1; i >= 0; i--) if (pts[i].km < km) return i;
    return -1;
  }
  const api = { points, nearest, step };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }

  /* ---------------------------------------------------------------- Seite */
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  const narrow = window.matchMedia("(max-width: 900px)");
  const BAND_ZOOM = 13;   // Band zeigt die Gegend; ganz nah heran geht es über die Listen (Einstellung „⚙ Karte“)
  const EASE = "cubic-bezier(.2,.8,.2,1)";
  const dockL = $("dock-left"), dockR = $("dock-right");
  const HEAD = ".dock-item > .card > :is(h2, h3, summary)";

  /* ---- Streckenband */
  const band = $("band"), thumb = band.querySelector(".thumb"), info = $("band-info"), fitBtn = $("map-fit");
  let pts = [], base = null, total = 0, km = 0, sel = -1, key = "", stage = 0;
  const llKey = (p) => `${p.lat},${p.lon}`;
  function markRows() {
    const k = sel >= 0 ? llKey(pts[sel]) : null;
    document.querySelectorAll("#verdict [data-ll], #fuelplan [data-ll]").forEach((el) => el.classList.toggle("sel", el.dataset.ll === k));
  }
  function stageAt(k) {
    const b = (base && base.stageBounds) || [];
    return b.find((x) => k <= x[1]) || b[b.length - 1] || null;
  }
  function show(k, i = -1) {
    km = Math.max(0, Math.min(total, k));
    sel = i;
    thumb.style.left = `${total ? km / total * 100 : 0}%`;
    band.querySelectorAll(".pt").forEach((el, n) => el.classList.toggle("sel", n === sel));
    const p = pts[sel], st = stageAt(km), s = st && trip ? trip.stages.find((x) => x.stage.n === st[2]) : null;
    info.innerHTML = p ? `<b>km ${fmt(p.km, 1)} · ${esc(p.t)}</b><small>${esc(p.d)}</small>`
      : `<b>km ${fmt(km, 0)}${st ? ` · Etappe ${st[2]}` : ""}</b><small>${esc(s ? shortStage(s.stage.name || "") : $("r-name").textContent)}</small>`;
    band.setAttribute("aria-valuenow", String(Math.round(km)));
    band.setAttribute("aria-valuetext", info.textContent);
    markRows();
  }
  function follow() {   // Punkt auf der Karte mitnehmen, Ausschnitt nur schieben, wenn er sonst draussen laege
    const p = pts[sel], ll = p ? [p.lat, p.lon] : llAtKm(base, km);
    moveCursor(ll);
    if (!map.getBounds().contains(ll)) map.panTo(ll);
    return ll;
  }
  function fly() {
    const ll = follow(), z = sel >= 0 ? Math.min(Prefs.zoom().jump, BAND_ZOOM) : Math.max(map.getZoom(), 9);
    if (calm.matches) map.setView(ll, z, { animate: false }); else map.flyTo(ll, z, { duration: 0.9 });
    fitBtn.hidden = false;
    if (narrow.matches) {
      const r = $("map").getBoundingClientRect();
      if (r.bottom < 140 || r.top > window.innerHeight - 140) $("map").scrollIntoView({ behavior: calm.matches ? "auto" : "smooth", block: "start" });
    }
  }
  function go(dir) {
    const i = step(pts, km, dir, sel);
    if (i >= 0) { show(pts[i].km, i); fly(); }
  }
  let scrub = false;
  function fromX(e) {
    const r = band.getBoundingClientRect(), k = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * total;
    const i = nearest(pts, k, total * 11 / r.width);
    show(i >= 0 ? pts[i].km : k, i); follow();
  }
  band.addEventListener("pointerdown", (e) => {
    if (e.button || !base) return;
    scrub = true; band.classList.add("go"); band.setPointerCapture(e.pointerId); fromX(e);
  });
  band.addEventListener("pointermove", (e) => { if (scrub) fromX(e); });
  band.addEventListener("pointerup", () => { if (scrub) { scrub = false; band.classList.remove("go"); fly(); } });
  band.addEventListener("pointercancel", () => { scrub = false; band.classList.remove("go"); });
  band.addEventListener("keydown", (e) => {
    const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key];
    if (d) { e.preventDefault(); go(d); }
  });
  $("band-prev").addEventListener("click", () => go(-1));
  $("band-next").addEventListener("click", () => go(1));
  fitBtn.addEventListener("click", () => {
    fitBtn.hidden = true;
    map.stop(); map.fitBounds(L.latLngBounds(route.segments.flatMap((s) => s.c)), { padding: [24, 24], animate: !calm.matches });
  });
  // Zeile in Fazit/Tankplan angetippt: Band springt mit (die Karte macht rig.js)
  document.addEventListener("click", (e) => {
    const el = e.target.closest?.("#verdict [data-ll], #fuelplan [data-ll]");
    if (!el) return;
    const i = pts.findIndex((p) => llKey(p) === el.dataset.ll);
    if (i >= 0) { show(pts[i].km, i); fitBtn.hidden = false; }
  });

  /** nach jedem renderAll: Band, Kurzinfos der zugeklappten Kacheln */
  function render(issues, plan) {
    base = trip ? combined : route;
    total = base.stats.km;
    const tp = trip ? tripPlan : plan;
    pts = points(base === route ? issues : evaluate(base), tp.diesel.stops);
    const bounds = trip ? base.stageBounds : [[0, total, 0]];
    band.querySelector(".segs").innerHTML = bounds.map(([a, b, n]) => `<i class="${stageIdx === 0 || stageIdx === n ? "on" : ""}" style="flex:${Math.max(b - a, 0.1)};background:${
      n ? STAGE_COLORS[(n - 1) % STAGE_COLORS.length] : "var(--accent)"}">${n ? `E${n}` : ""}</i>`).join("");
    band.querySelector(".pts").innerHTML = pts.map((p) => `<span class="pt ${p.k}" style="left:${p.km / total * 100}%"></span>`).join("");
    band.setAttribute("aria-valuemax", String(Math.round(total)));
    const no = pts.some((p) => p.k === "no"), w = pts.some((p) => p.k === "w");
    $("band-leg").innerHTML = (no ? '<span><i class="no"></i>passt nicht</span>' : "") + (w ? '<span><i class="w"></i>eng oder zu prüfen</span>' : "")
      + (pts.some((p) => p.k === "f") ? '<span><i class="f"></i>Tankstopp</span>' : "");
    const k = `${base.name}|${total}`, old = sel >= 0 && k === key ? sel : -1;
    if (k !== key) { km = 0; fitBtn.hidden = true; }
    key = k;
    // gleiche Tour neu gerechnet (Preise, Baustellen): eingerasteten Punkt wiederfinden
    const i = old >= 0 ? nearest(pts, km, 0.05) : -1;
    if (stageIdx !== stage) {   // andere Etappe gewählt: Zeiger an ihren Anfang
      stage = stageIdx;
      const b = trip && base.stageBounds.find((x) => x[2] === stage);
      show(b ? b[0] + 0.01 : 0);
    } else show(km, i);

    const d = plan.diesel.stops.length, sum = (id, text) => $(id).style.setProperty("--sum", JSON.stringify(text));
    sum("result-card", `${fmt(route.stats.km, 0)} km · ${hm(travelHours(route))}`);
    sum("fuel-card", `${d === 1 ? "1 Stopp" : `${d} Stopps`} · ${fmt(plan.liters, 0)} l`);
    const asc = route.rig && route.rig.ascent;
    sum("profile-card", asc != null ? `${fmt(asc)} hm bergauf` : "");
    sum("rules-card", tollFor(route).total || "");
    sum("trip", trip ? `${trip.stages.length} Etappen` : "");
  }

  /* ---- Auf- und zuklappen. Planer, Fahrzeug, Datenqualität (details) und Höhenprofil haben ihren eigenen Zustand,
     alle anderen Kacheln den aus dock.js (.collapsed). */
  const cardOf = (item) => item.lastElementChild;
  const running = new WeakMap();
  function slide(card, change, after) {
    const old = running.get(card); if (old) old.cancel();
    const h0 = card.offsetHeight;
    change();
    if (calm.matches) { after?.(); return; }
    const closing = !!after;
    const h1 = closing ? headHeight(card) : card.offsetHeight;
    card.style.overflow = "hidden";
    const a = card.animate([{ height: `${h0}px` }, { height: `${h1}px` }], { duration: 260, easing: EASE });
    running.set(card, a);
    const done = () => { if (running.get(card) !== a) return; running.delete(card); card.style.overflow = ""; after?.(); };
    a.onfinish = done; a.oncancel = done;
  }
  function headHeight(card) {
    const h = card.querySelector(":scope > :is(h2, h3, summary)");
    return h ? h.offsetHeight + card.offsetHeight - card.clientHeight : 48;
  }
  // Testumgebung: der gelbe Balken klebt schon oben – die Kopfzeilen haften darunter
  const strip = document.querySelector(".qa-band");
  if (strip) new ResizeObserver(() => document.documentElement.style.setProperty("--k-top", `${strip.offsetHeight}px`)).observe(strip);
  /** Kopfzeile haftet oben (kacheln.css): erst zum Kachel-Anfang scrollen – sie bleibt dabei optisch stehen, und nach dem
   *  Zuklappen ist die Kachel noch im Bild statt weit darueber (#122). */
  function unstick(item) {
    const card = cardOf(item), h = card.querySelector(":scope > :is(h2, h3, summary)");
    if (!h) return;
    const d = card.getBoundingClientRect().top + card.clientTop - h.getBoundingClientRect().top;
    if (d > -2) return;
    (dockR.contains(item) && !narrow.matches ? dockR : window).scrollBy({ top: d, behavior: "instant" });
  }
  const measured = () => requestAnimationFrame(() => { map.invalidateSize(); window.dispatchEvent(new Event("resize")); });
  function toggle(item) {
    const card = cardOf(item);
    if (item.classList.contains("collapsed")) {
      slide(card, () => { item.classList.remove("collapsed"); if (card.tagName === "DETAILS") card.open = true; });
      Dock.save(); measured(); return;
    }
    if (card.tagName === "DETAILS") {
      if (card.open) slide(card, () => {}, () => { card.open = false; });
      else slide(card, () => { card.open = true; });
      return;
    }
    slide(card, () => {}, () => { item.classList.add("collapsed"); Dock.save(); measured(); });
  }
  let blockClick = -Infinity;   // Zeitpunkt des letzten Ziehens (0 hieße: Klicks kurz nach dem Laden gehen verloren)
  document.addEventListener("click", (e) => {
    const h = e.target.closest?.(HEAD);
    if (!h) return;
    if (performance.now() - blockClick < 350) { e.preventDefault(); e.stopPropagation(); return; }   // war ein Ziehen
    const item = h.closest(".dock-item"), own = e.target.closest("a, input, select, button");
    if (!own || own.matches(".fold")) unstick(item);
    if (own && h.contains(own) && !item.classList.contains("collapsed")) return;   // Höhenprofil: eigener Knopf
    if (cardOf(item).id === "profile-card" && !item.classList.contains("collapsed")) { h.querySelector(".fold").click(); return; }
    e.preventDefault(); e.stopPropagation();
    toggle(item);
  }, true);

  /* ---- Verschieben: Kachel hebt ab, die anderen rücken zur Seite */
  function flip(change, skip) {
    const els = [...document.querySelectorAll(".dock > *")].filter((x) => x !== skip), was = new Map(els.map((x) => [x, x.getBoundingClientRect()]));
    change();
    if (calm.matches) return;
    els.forEach((x) => {
      const a = was.get(x), b = x.getBoundingClientRect(), dx = a.left - b.left, dy = a.top - b.top;
      if (a.height && b.height && Math.abs(dx) + Math.abs(dy) > 1)
        x.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], { duration: 240, easing: EASE });
    });
  }
  let dr = null;
  function lift() {
    unstick(dr.item);
    const it = dr.item, r = it.getBoundingClientRect(), ph = document.createElement("div");
    ph.className = "dock-ph"; ph.style.height = `${Math.min(r.height, 150)}px`;
    Object.assign(dr, { on: true, ph, dx: dr.x - r.left, dy: dr.y0 - r.top });
    flip(() => { it.before(ph); it.style.width = `${r.width}px`; it.classList.add("lifted"); dockR.hidden = false; }, it);
    document.body.classList.add("dock-drag");
    carry(); requestAnimationFrame(scrollEdge);
  }
  function carry() {
    const it = dr.item, ph = dr.ph;
    it.style.left = `${dr.x - dr.dx}px`; it.style.top = `${dr.y - dr.dy}px`;
    const rr = dockR.getBoundingClientRect();
    const right = narrow.matches ? dr.y > rr.top : dr.x > document.querySelector(".mapcol").getBoundingClientRect().left;
    const dock = right ? dockR : dockL, top = dock.getBoundingClientRect().top - dock.scrollTop;
    const usable = (x) => x !== ph && x !== it && x.offsetHeight > 0;
    const next = [...dock.children].find((x) => usable(x) && top + x.offsetTop + Math.min(x.offsetHeight / 2, 90) > dr.y) || null;
    let cur = ph.nextElementSibling;
    while (cur && !usable(cur)) cur = cur.nextElementSibling;
    if (ph.parentElement !== dock || cur !== next) flip(() => dock.insertBefore(ph, next), it);
  }
  function scrollEdge() {
    if (!dr || !dr.on) return;
    const e = 70, v = dr.y < e ? dr.y - e : Math.max(0, dr.y - window.innerHeight + e);
    if (v) {
      if (!narrow.matches && dr.x > dockR.getBoundingClientRect().left) dockR.scrollTop += v * 0.25;
      else window.scrollBy(0, v * 0.25);
      carry();
    }
    requestAnimationFrame(scrollEdge);
  }
  function drop() {
    if (!dr) return;
    clearTimeout(dr.timer);
    const d = dr; dr = null;
    if (!d.on) return;
    blockClick = performance.now();
    document.body.classList.remove("dock-drag");
    const a = d.item.getBoundingClientRect();
    flip(() => { d.ph.replaceWith(d.item); d.item.classList.remove("lifted"); d.item.style.cssText = ""; }, d.item);
    const b = d.item.getBoundingClientRect();
    if (!calm.matches) d.item.animate([{ transform: `translate(${a.left - b.left}px, ${a.top - b.top}px)` }, { transform: "none" }], { duration: 260, easing: EASE });
    Dock.refresh(); Dock.save(); placeMap();
  }
  document.addEventListener("pointerdown", (e) => {
    const h = e.target.closest?.(HEAD);
    if (!h || e.button || dr) return;
    dr = { item: h.closest(".dock-item"), id: e.pointerId, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, touch: e.pointerType === "touch" };
    if (dr.touch) dr.timer = setTimeout(() => { if (dr) lift(); }, 280);
  });
  window.addEventListener("pointermove", (e) => {
    if (!dr || e.pointerId !== dr.id) return;
    dr.x = e.clientX; dr.y = e.clientY;
    if (dr.on) { carry(); return; }
    const far = Math.hypot(dr.x - dr.x0, dr.y - dr.y0);
    if (dr.touch) { if (far > 9) { clearTimeout(dr.timer); dr = null; } } else if (far > 6) lift();
  });
  window.addEventListener("pointerup", drop);
  window.addEventListener("pointercancel", drop);
  window.addEventListener("blur", drop);
  window.addEventListener("touchmove", (e) => { if (dr && dr.on) e.preventDefault(); }, { passive: false });
  document.addEventListener("contextmenu", (e) => { if (dr && dr.touch) e.preventDefault(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") drop(); });

  /* ---- Handy: die Karte steht direkt vor dem Ergebnis, damit Band und Karte zusammen zu sehen sind */
  const mapParts = [document.querySelector(".map-tools"), $("map"), $("legend")], holder = document.createElement("div");
  holder.className = "map-holder";
  function placeMap() {
    if (narrow.matches) {
      const r = dockL.querySelector('[data-id="result"]');
      if (holder.parentElement !== dockL || holder.nextElementSibling !== r) dockL.insertBefore(holder, r);
      if ($("map").parentElement !== holder) holder.append(...mapParts);
    } else if (holder.isConnected) {
      $("col-split").after(...mapParts); holder.remove();
    } else return;
    requestAnimationFrame(() => map.invalidateSize());
  }
  narrow.addEventListener("change", placeMap);
  new MutationObserver(() => { if (!dr) placeMap(); }).observe(dockL, { childList: true });   // Stand vom Login, Zurücksetzen
  placeMap();

  /* ---- Einfach/Alles: Kacheln gleiten an ihren Platz; Reiter: der Strich wandert mit */
  let before = null;
  $("view-switch").addEventListener("click", () => {
    before = new Map([...document.querySelectorAll(".dock > *")].map((x) => [x, x.getBoundingClientRect()]));
  }, true);
  $("view-switch").addEventListener("click", () => {
    const was = before; before = null;
    if (!was || calm.matches) return;
    requestAnimationFrame(() => was.forEach((a, x) => {
      const b = x.getBoundingClientRect();
      if (!b.height) return;
      if (!a.height) x.animate([{ opacity: 0, transform: "translateY(14px)" }, { opacity: 1, transform: "none" }], { duration: 240, easing: EASE });
      else if (Math.abs(a.top - b.top) > 1) x.animate([{ transform: `translateY(${a.top - b.top}px)` }, { transform: "none" }], { duration: 240, easing: EASE });
    }));
  });
  const tabs = $("tabs"), line = document.createElement("span");
  line.className = "tab-line"; line.setAttribute("aria-hidden", "true"); tabs.append(line);
  function underline() {
    const b = tabs.querySelector('[aria-selected="true"]');
    if (b && b.offsetWidth) line.style.cssText = `left:${b.offsetLeft}px;top:${b.offsetTop + b.offsetHeight - 2}px;width:${b.offsetWidth}px`;
  }
  new MutationObserver(underline).observe(tabs, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["aria-selected"] });
  new ResizeObserver(underline).observe(tabs);

  window.Griff = { ...api, render };
  if (route) renderAll();
})();
