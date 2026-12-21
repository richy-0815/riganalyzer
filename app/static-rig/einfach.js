/* Einfache Ansicht (RigAnalyzer, seit 0.59.0): Umschalter „Einfach / Alles“ oben, am Login gespeichert (prefs „view“).
   Einfach zeigt nur Ampel-Fazit, Tankplan, Plätze am Etappenziel und Fahrplan – der Rest steckt hinter „mehr“.
   Dazu eine kurze Einführung in drei Schritten beim ersten Login.
   Reine Funktionen auch fuer node --test; im Browser nach rig.js und camps.js geladen (nutzt route/trip/veh/map/esc/fmt). */
(function () {
  const MODES = ["einfach", "alles"];
  // Karten, die nur in „Alles“ (oder nach „mehr“) zu sehen sind
  const MORE_CARDS = ["water", "profile", "list", "rules", "quality"];
  // Reihenfolge fuer Plaetze am Etappenziel: passt sicher vor wahrscheinlich vor unbekannt; zu gross faellt raus
  const FIT_RANK = { ok: 0, likely: 1, unknown: 2, likely_no: 3 };
  const NEAR_KM = 10;

  /** Ansicht beim Laden: gemerkt (Login oder Browser) gilt; sonst neue Nutzer „einfach“, alle anderen wie bisher „alles“. */
  function startMode(saved, known) {
    if (saved && MODES.includes(saved.mode)) return saved.mode;
    return known ? "alles" : "einfach";
  }

  /** Zwei Staende (mit at): der juengere gewinnt, ohne Zeitstempel gilt er als aelter. */
  function newer(a, b) {
    if (!a || !MODES.includes(a.mode)) return b && MODES.includes(b.mode) ? b : null;
    if (!b || !MODES.includes(b.mode)) return a;
    return (a.at || 0) >= (b.at || 0) ? a : b;
  }

  /** Plaetze am Ende jeder Etappe: stages = [{km, pois}], fit(p) -> ok|likely|unknown|likely_no|no, station(p) -> bool.
   *  -> [{stage (1…), camps: [p, …]}] mit hoechstens `per` Plaetzen, Stellplaetze vor Campingplaetzen, dann naeher dran. */
  function stageCamps(stages, fit, station, per = 3) {
    return stages.map((st, i) => {
      const cand = (st.pois || []).filter((p) => p.group === "camp" && !station(p)
        && (p.near_stage != null ? p.near_stage === i + 1 : p.km >= (st.km || 0) - NEAR_KM));
      const ranked = cand.map((p) => ({ p, f: fit(p) })).filter((x) => x.f in FIT_RANK);
      ranked.sort((a, b) => FIT_RANK[a.f] - FIT_RANK[b.f]
        || ((a.p.flags || {}).kind === "caravan_site" ? 0 : 1) - ((b.p.flags || {}).kind === "caravan_site" ? 0 : 1)
        || (a.p.off || 0) - (b.p.off || 0));
      return { stage: i + 1, camps: ranked.slice(0, per).map((x) => ({ ...x.p, fit: x.f })) };
    });
  }

  // Einfuehrung: drei Schritte
  const STEPS = [
    { t: "1 · Fahrzeug anlegen", b: "Tragt Höhe, Breite, Länge und Gewicht ein. Tank und Verbrauch braucht der Tankplan. Alles wird an eurem Login gespeichert.", card: "vehicle-card" },
    { t: "2 · Route planen", b: "Ort suchen oder Punkte auf der Karte setzen, dann „Route planen“. Eine GPX aus eurem Navi geht auch – oder probiert ein Beispiel.", card: "planner-card" },
    { t: "3 · Ergebnis lesen", b: "Oben die Ampel: Grün passt, Orange wird knapp, Rot passt laut Karte nicht. Darunter Tankplan, Plätze am Etappenziel und der Fahrplan. Alles Weitere unter „mehr“ oder oben mit „Alles“.", card: null },
  ];

  const api = { MODES, MORE_CARDS, FIT_RANK, startMode, newer, stageCamps, STEPS };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }

  /* ---------------------------------------------------------------- Seite */
  const KEY = "rig.view";
  const read = () => { try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch { return null; } };
  const write = (v) => { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch { /* privat */ } };
  let state = read();
  // bis der Stand vom Login da ist: wie im Browser gemerkt, sonst „alles“ (erst „prefs-ready“ erkennt neue Konten)
  let mode = startMode(state, true);
  let more = false;

  function apply() {
    document.body.classList.toggle("einfach", mode === "einfach");
    document.body.classList.toggle("einfach-mehr", mode === "einfach" && more);
    document.querySelectorAll("#view-switch button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === mode)));
    const mb = $("more-btn");
    if (mb) {
      mb.textContent = more ? "▴ weniger anzeigen" : "▾ mehr: Wasser & Entsorgung, Höhenprofil, Engstellen-Liste, Steigungen, Einkaufen, Maut, Datenqualität …";
      mb.setAttribute("aria-expanded", String(more));
    }
    $("more-card").hidden = mode !== "einfach";
    // Karte/Profil neu ausmessen
    requestAnimationFrame(() => { if (typeof map !== "undefined") map.invalidateSize(); window.dispatchEvent(new Event("resize")); });
  }
  function save(extra = {}) {
    state = { ...(state || {}), mode, ...extra, at: Date.now() };
    write(state);
    if (window.Prefs && Prefs.synced) Prefs.put("view", { mode: state.mode, intro: !!state.intro });
  }
  function setMode(m) {
    if (!MODES.includes(m) || m === mode) return;
    mode = m; more = false; apply(); save();
  }

  $("view-switch").addEventListener("click", (e) => { const b = e.target.closest("button[data-view]"); if (b) setMode(b.dataset.view); });
  $("more-btn").addEventListener("click", () => { more = !more; apply(); if (more) $("more-card").scrollIntoView({ behavior: "smooth", block: "start" }); });

  /* Plaetze am Etappenziel */
  const FIT_TXT = { ok: ["green", "passt"], likely: ["lgreen", "passt wahrscheinlich"], unknown: ["amber", "Länge unbekannt"],
    likely_no: ["orange", "wohl zu kurz"] };
  let shownCamps = [];
  function render() {
    const box = $("stagecamps-card");
    if (typeof route === "undefined" || !route) { box.hidden = true; return; }
    const stages = trip ? trip.stages.map((s) => ({ km: s.stats.km, pois: s.pois, name: s.stage && s.stage.name }))
      : [{ km: route.stats.km, pois: route.pois, name: route.name }];
    const res = stageCamps(stages, (p) => CampFilter.fitsRig(p.flags || {}, veh), isStation);
    shownCamps = [];
    const rows = res.map((r, i) => {
      const last = i === res.length - 1;
      const head = stages.length > 1 ? `${last ? "Ziel" : `Etappe ${r.stage}`}: ${esc(shortStage(stages[i].name || ""))}` : "Am Ziel";
      const items = r.camps.length ? r.camps.map((p) => {
        const [cls, tip] = FIT_TXT[p.fit];
        shownCamps.push(p);
        return `<li data-sc="${shownCamps.length - 1}" tabindex="0" role="button"><span class="sev ${cls}" title="${tip}"></span>`
          + `<span>${esc(campName(p))} <span class="csym">${campSymbols(p.flags || {})}</span>`
          + `<small>${esc(campKind(p))} · ${tip} · ${fmt(p.off)} m abseits</small></span></li>`;
      }).join("") : `<li class="empty">Kein passender Platz bis ${NEAR_KM} km vor dem Ziel – unter „mehr“ → Übernachten &amp; Versorgen weitersuchen.</li>`;
      return `<h4>${head}</h4><ol class="list sc-list">${items}</ol>`;
    }).join("");
    box.innerHTML = `<h3>${ico("bed")}Plätze am Etappenziel</h3>${rows}<p class="hint">Bis ${NEAR_KM} km vor dem Ziel, Stellplätze zuerst. Antippen zeigt den Platz auf der Karte.</p>`;
    box.hidden = false;
  }
  function openCamp(el) {
    const p = shownCamps[Number(el.dataset.sc)];
    if (!p) return;
    map.setView([p.lat, p.lon], Prefs.zoom().jump);
    L.popup({ maxWidth: 360 }).setLatLng([p.lat, p.lon]).setContent(campPopup(p)).openOn(map);
    if (window.innerWidth < 900) $("map").scrollIntoView({ behavior: "smooth", block: "center" });
  }
  $("stagecamps-card").addEventListener("click", (e) => { const li = e.target.closest("li[data-sc]"); if (li) openCamp(li); });
  $("stagecamps-card").addEventListener("keydown", (e) => {
    const li = e.target.closest("li[data-sc]");
    if (li && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openCamp(li); }
  });

  /* Einfuehrung: kleines Fenster unten, blockiert die Seite nicht */
  let step = 0;
  function showStep() {
    const s = STEPS[step], d = $("intro");
    d.querySelector(".intro-t").textContent = s.t;
    d.querySelector(".intro-b").textContent = s.b;
    d.querySelector(".intro-dots").innerHTML = STEPS.map((_, i) => `<span${i === step ? ' class="on"' : ""}></span>`).join("");
    $("intro-back").hidden = step === 0;
    $("intro-next").textContent = step === STEPS.length - 1 ? "Los geht's" : "Weiter";
    document.querySelectorAll(".intro-focus").forEach((el) => el.classList.remove("intro-focus"));
    const c = s.card && $(s.card);
    if (c) {
      if (c.tagName === "DETAILS") c.open = true;
      c.classList.add("intro-focus");
      c.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }
  function endIntro() {
    $("intro").close();
    document.querySelectorAll(".intro-focus").forEach((el) => el.classList.remove("intro-focus"));
    save({ intro: true });
  }
  function startIntro() { step = 0; showStep(); $("intro").show(); }
  $("intro-next").addEventListener("click", () => {
    if (step < STEPS.length - 1) { step++; showStep(); return; }
    endIntro();
    $("vehicle-card").open = true;
    $("vehicle-card").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  $("intro-back").addEventListener("click", () => { if (step > 0) { step--; showStep(); } });
  $("intro-skip").addEventListener("click", endIntro);
  $("intro-start").addEventListener("click", startIntro);   // im „So geht's“-Dialog

  /* Stand vom Login: rig.js meldet „prefs-ready“ mit fresh = noch gar nichts am Login (erster Login) */
  document.addEventListener("prefs-ready", (e) => {
    const srv = Prefs.data.view || null;
    const win = newer(srv, state);
    if (win) {
      if (win.mode !== mode) { mode = win.mode; more = false; apply(); }
      state = win; write(state);
      if (win !== srv) Prefs.put("view", { mode: win.mode, intro: !!win.intro });
      return;
    }
    // noch nie gewaehlt: neues Konto -> einfach + Einfuehrung, bestehendes -> alles wie bisher
    const fresh = e.detail && e.detail.fresh;
    mode = startMode(null, !fresh); apply();
    save({ intro: !fresh });
    if (fresh && !new URLSearchParams(location.search).get("demo")) startIntro();
  });

  window.Einfach = { render, setMode, mode: () => mode, startIntro };
  apply();
})();
