/* Tourenkatalog (#97): Karte, Filter und Budget für /touren und /touren/<slug>. Die Zahlen kommen fertig vom Server
   (touren.py), Maut und Budget rechnen Toll und Budget – dieselben Dateien wie in der App.
   Reine Funktionen in Node per require (tests/js/touren.test.cjs). */
(function (root) {
  const T = typeof module !== "undefined" && module.exports ? require("./toll.js") : root.Toll;
  const B = typeof module !== "undefined" && module.exports ? require("./budget.js") : root.Budget;
  // Standard-Womo wie DEFAULTS in rig.js (Test vergleicht beide)
  const WOMO = { height: 2.87, width: 2.33, length: 7.43, weight: 3.5, zgg: 3.5, trailer: false, cons: 11.5, price: 2.14, adcons: 0.33 };

  /** Budget einer Tour (ohne Anfahrt); null ohne Kennzahlen */
  function budget(t, sonder) {
    if (!t.etappen) return null;
    const cs = t.laender || [];
    const toll = T.trip(cs, WOMO, (cc) => (cs.find((x) => x.cc === cc) || {}).days || 1, T.special(t.special, sonder, WOMO));
    return B.build({ rows: t.etappen.map((x) => ({ nights: x.naechte, name: "" })), liters: t.km * WOMO.cons / 100, price: WOMO.price,
      adLiters: t.km * WOMO.adcons / 100, toll, days: t.tage });
  }
  const mitte = (b) => (b ? (b.total.min + b.total.max) / 2 : null);

  /** Passt die Tour zu den Filtern? f: {region, art, tage, km, budget, monat, gespann} – leer = egal */
  function passt(t, f, eur) {
    const bis = (v, max) => !max || (v != null && v <= +max);
    const m = +f.monat;
    return (!f.region || t.region === f.region) && (!f.art || t.arten.includes(f.art)) && bis(t.tage, f.tage) && bis(t.km, f.km)
      && bis(eur, f.budget) && (!m || (m >= t.saison[0] && m <= t.saison[1])) && (!f.gespann || t.gespann === "ja");
  }

  const api = { WOMO, budget, mitte, passt };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }
  root.Touren = api;

  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("tk-data").textContent);
  const FARBE = "#6b3fd4", AN = "#d9480f";   // fest statt Theme-Farbe: die Karte ist in Hell und Dunkel ähnlich hell
  const map = L.map("tk-map", { scrollWheelZoom: false, zoomSnap: 0.5 });
  // ohne Referer blockt OSM die Kacheln (403)
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 17, referrerPolicy: "strict-origin-when-cross-origin",
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap-Mitwirkende</a>' }).addTo(map);
  const text = (s) => { const d = document.createElement("span"); d.textContent = s; return d; };
  const line = (t, w) => L.polyline(t.linie, { color: FARBE, weight: w, opacity: 0.9 });

  if (data.tour) einzeln(data.tour); else katalog(data.touren);

  function einzeln(t) {
    const l = line(t, 5).addTo(map);
    map.fitBounds(l.getBounds(), { padding: [24, 24] });
    t.orte.forEach((o, i) => {
      const rand = i === 0 || i === t.orte.length - 1;
      if (i && rand && o.lat === t.orte[0].lat && o.lon === t.orte[0].lon) return;   // Rundtour: Start nur einmal
      L.circleMarker([o.lat, o.lon], { radius: o.n || rand ? 7 : 4, color: "#fff", weight: 2, fillColor: FARBE, fillOpacity: 1 })
        .bindTooltip(text(o.n ? `${o.name} · ${o.n} ${o.n === 1 ? "Nacht" : "Nächte"}` : o.name)).addTo(map);
    });
    const b = budget(t, data.sonder), box = $("tk-budget");
    if (!b || !box) return;
    const ul = document.createElement("dl");
    ul.className = "tk-dl";
    for (const x of [...b.lines, { label: "Zusammen", ...b.total }]) {
      const row = document.createElement("div"), dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = x.label; dd.textContent = B.fmt(x);
      row.append(dt, dd); ul.append(row);
    }
    const p = document.createElement("p");
    p.className = "hint";
    p.textContent = "Schätzung ab dem Startpunkt der Tour, ohne Anfahrt, Verpflegung, Fähren und Panoramastraßen mit eigener Maut. Im Planer rechnet ihr sie mit eurem Verbrauch und euren Plätzen.";
    box.lastElementChild.append(ul, p);
    box.hidden = false;
  }

  function katalog(list) {
    const form = $("tk-filter"), cards = new Map([...document.querySelectorAll(".tk[data-slug]")].map((c) => [c.dataset.slug, c]));
    const rows = list.map((t) => {
      const b = budget(t, data.sonder), l = line(t, 4), card = cards.get(t.slug);
      if (b) card.querySelector(".tk-b").textContent = ` · ca. ${B.fmt(b.total)}`;
      l.bindTooltip(text(t.titel), { sticky: true }).on("click", () => { location.href = `/touren/${t.slug}`; });
      const hell = (an) => { l.setStyle({ weight: an ? 7 : 4, color: an ? AN : FARBE }); if (an) l.bringToFront(); card.classList.toggle("on", an); };
      l.on("mouseover", () => hell(true)).on("mouseout", () => hell(false));
      card.addEventListener("mouseenter", () => hell(true));
      card.addEventListener("mouseleave", () => hell(false));
      return { t, l, card, eur: mitte(b) };
    });
    const lesen = () => Object.fromEntries(new FormData(form));
    function filtern(merken) {
      const f = lesen(), aktiv = Object.values(f).some(Boolean);
      let n = 0;
      const box = L.latLngBounds([]);
      for (const r of rows) {
        const ja = passt(r.t, f, r.eur);
        r.card.hidden = !ja;
        if (ja) { n++; r.l.addTo(map); box.extend(r.l.getBounds()); } else r.l.remove();
      }
      $("tk-n").textContent = `${n} von ${rows.length} Touren`;
      $("tk-none").hidden = n > 0; $("tk-reset").hidden = !aktiv;
      if (n) map.fitBounds(box, { padding: [20, 20] });
      if (merken) {   // Filter in der Adresse: teilbar, und „Zurück“ von der Tourseite behält sie
        const q = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
        history.replaceState(null, "", q ? `?${q}` : location.pathname);
      }
    }
    for (const [k, v] of new URLSearchParams(location.search)) {
      const el = form.elements[k];
      if (el) { if (el.type === "checkbox") el.checked = v === "1"; else if ([...el.options].some((o) => o.value === v)) el.value = v; }
    }
    form.hidden = false;
    form.addEventListener("change", () => filtern(true));
    form.addEventListener("submit", (e) => e.preventDefault());
    $("tk-reset").addEventListener("click", () => { form.reset(); filtern(true); });
    filtern(false);
  }
})(typeof window !== "undefined" ? window : globalThis);
