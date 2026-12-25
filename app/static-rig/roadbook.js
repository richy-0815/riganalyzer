/* Roadbook (nur RigAnalyzer, Ticket #98): Druckansicht der Reise – Deckblatt, je Etappe ein Blatt, Anhang. PDF macht der
   Druckdialog des Browsers. Rechnet nichts neu: Engstellen aus evaluate(), Tankstopps aus fuelPlan(), Fahrplan aus
   schedule(), Maut aus tollFor(), Regeln aus LaenderRegeln (alle rig.js). Oben reine Funktionen (Node:
   tests/js/roadbook.test.cjs), darunter die Seite. */
(function (root) {
  "use strict";
  const TILE = 256, MAX_AMBER = 14, MAX_STEEP = 8, MAX_WATER = 6;

  /* ---- Karte: feste Kacheln plus Linie als SVG, damit sie auf Papier wie auf dem Handy gleich aussieht */
  const mx = (lon) => (lon + 180) / 360 * TILE;
  const my = (lat) => {
    const s = Math.sin(Math.max(-85, Math.min(85, lat)) * Math.PI / 180);
    return (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * TILE;
  };
  /** Ausschnitt w × h (Punkte) um alle pts [[lat, lon]] -> {z, tiles: [{x, y, left, top, size}], xy(lat, lon)} */
  function frame(pts, w, h, { pad = 26, maxZ = 15 } = {}) {
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const [la, lo] of pts) {
      const x = mx(lo), y = my(la);
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
    }
    const k = Math.min(2 ** maxZ, (w - 2 * pad) / Math.max(x1 - x0, 1e-9), (h - 2 * pad) / Math.max(y1 - y0, 1e-9));
    const z = Math.max(2, Math.min(maxZ, Math.round(Math.log2(k))));   // Kacheln 0,7- bis 1,4-fach: Schrift bleibt lesbar
    const left = (x0 + x1) / 2 * k - w / 2, top = (y0 + y1) / 2 * k - h / 2, size = TILE * k / 2 ** z, n = 2 ** z;
    const tiles = [];
    for (let ty = Math.max(0, Math.floor(top / size)); ty <= Math.min(n - 1, Math.floor((top + h) / size)); ty++) {
      for (let tx = Math.floor(left / size); tx <= Math.floor((left + w) / size); tx++) {
        tiles.push({ x: ((tx % n) + n) % n, y: ty, left: tx * size - left, top: ty * size - top, size });
      }
    }
    return { z, w, h, tiles, xy: (la, lo) => [mx(lo) * k - left, my(la) * k - top] };
  }
  /** Linie als SVG-Pfad, Punkte dichter als `min` weggelassen */
  function path(pts, xy, min = 1.2) {
    let d = "", px = null, py = null;
    pts.forEach(([la, lo], i) => {
      const [x, y] = xy(la, lo);
      if (px !== null && i < pts.length - 1 && Math.hypot(x - px, y - py) < min) return;
      d += `${d ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`; px = x; py = y;
    });
    return d;
  }

  /* ---- Orte */
  function dist(a, b) {
    const R = Math.PI / 180, s = Math.sin((b.lat - a.lat) * R / 2), t = Math.sin((b.lon - a.lon) * R / 2);
    return 12742 * Math.asin(Math.sqrt(s * s + Math.cos(a.lat * R) * Math.cos(b.lat * R) * t * t));
  }
  /** Ort an der Strecke, der einer Stelle am naechsten liegt (hoechstens `max` km) – sonst "" */
  function nearPlace(p, places, max = 10) {
    let best = "", d = max;
    if (!Number.isFinite(p.lat) || !Number.isFinite(p.lon)) return "";
    for (const q of places || []) {
      const e = q.name && Number.isFinite(q.lat) ? dist(p, q) : Infinity;
      if (e < d) { d = e; best = q.name; }
    }
    return best;
  }
  const GENERIC = /^(camping|campingplatz|campingpark|campsite|stellplatz|wohnmobilstellplatz|wohnmobil|reisemobil|reisemobilstellplatz|platz|domaine|aire|area|sosta|parking|parkplatz|camper|village|park|familiencamping)$/;
  const words = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").split(/[^a-z0-9ß]+/)
    .filter((w) => w.length > 3 && !GENERIC.test(w));
  /** Platz aus der Karte zum Etappenziel: praktisch dieselbe Stelle oder gleicher Name in der Naehe. Sonst null –
      eine fremde Telefonnummer waere schlimmer als keine. */
  function siteFor(name, end, camps) {
    const want = words(String(name || "").split(",")[0]);
    const near = (camps || []).map((p) => ({ p, d: dist(end, p) })).filter((x) => x.d <= 1.6).sort((a, b) => a.d - b.d);
    const same = near.find((x) => { const w = words(x.p.name); return want.some((q) => w.includes(q)); });
    return same ? same.p : near.length && near[0].d <= 0.06 ? near[0].p : null;
  }
  /** Anschrift: Tourismusamt > Karte (Strasse, PLZ Ort) > Rest des Suchtreffers („Platz, Strasse, Ort“) > "" */
  function address(p, name) {
    const f = (p && p.flags) || {};
    if (p && p.fr && p.fr.a) return p.fr.a;
    const town = [f.postcode, f.city].filter(Boolean).join(" ");
    if (f.street) return [f.street, town].filter(Boolean).join(", ");
    return String(name || "").split(",").slice(1).map((s) => s.trim()).filter(Boolean).slice(0, 4).join(", ") || town;
  }
  const coords = (p) => `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`;
  /** Ziel aus dem Etappennamen: „Etappe 3: A → B“ -> „B“ */
  const goalOf = (name) => String(name || "").split("→").pop().replace(/^\s*Etappe \d+:\s*/, "").trim();

  /** „Adressen kopieren“: je Etappenziel eine Zeile. list = [{n, date, name, address, phone, lat, lon}] */
  function addressText(title, list) {
    const rows = list.map((x) => `${list.length > 1 ? `${x.n}. ` : ""}${[[x.date, x.name].filter(Boolean).join(": "), x.address, x.phone && `Tel. ${x.phone}`, coords(x)].filter(Boolean).join(" · ")}`);
    return [title, ...rows].filter(Boolean).join("\n");
  }

  /* ---- Auswahl je Etappe */
  /** Engstellen in Fahrtrichtung. Rot steht immer alles da; bei Gelb sagt `more`, wie viele fehlen. */
  function pickIssues(issues, full) {
    const red = issues.filter((i) => i.sev === "red" && i.kind !== "lez");
    const amber = issues.filter((i) => i.sev === "amber" && i.kind !== "lez" && i.kind !== "steep");
    // zuerst Masse und Sperren, dann der Rest (Anlieger, Kehren …)
    const keep = [...amber].sort((a, b) => (b.dim ? 1 : 0) - (a.dim ? 1 : 0) || a.km0 - b.km0).filter((i) => full || i.dim).slice(0, MAX_AMBER);
    return { list: [...red, ...keep].sort((a, b) => a.km0 - b.km0), more: amber.length - keep.length };
  }
  /** steile Abschnitte ab 9 % (kurz: ab 12 %): die steilsten, in Fahrtrichtung */
  function pickSteep(steep, full) {
    const all = (steep || []).filter((s) => s.max >= (full ? 9 : 12));
    const list = [...all].sort((a, b) => b.max - a.max).slice(0, full ? MAX_STEEP : 2).sort((a, b) => a.km0 - b.km0);
    return { list, more: all.length - list.length };
  }
  /** Wasser/Entsorgung, ueber die Etappe verteilt statt gehaeuft am Ziel. Dieselbe Stelle (300 m) zaehlt einmal,
      Campingplaetze ohne Angabe nur, wenn ihr dort uebernachtet (site = osm-Kennung eures Platzes). */
  function pickWater(list, full, total, site) {
    const rank = (s) => (s.dump && s.water ? 4 : s.dump ? 2 : 0) + (s.guests ? 0 : 1) + (s.osm && s.osm === site ? 8 : 0);
    const uniq = [];
    for (const s of [...(list || [])].filter((x) => !x.probable || (x.osm && x.osm === site)).sort((x, y) => rank(y) - rank(x) || !!y.name - !!x.name || x.km - y.km)) {
      if (!uniq.some((u) => dist(u, s) < 0.3)) uniq.push(s);
    }
    const max = full ? MAX_WATER : 2, gap = (total || 0) / (max + 1), out = [];
    for (const s of uniq) if (out.length < max && !out.some((o) => Math.abs(o.km - s.km) < gap)) out.push(s);
    return { list: out.sort((x, y) => x.km - y.km), more: uniq.length - out.length };
  }
  /** Saetze aneinanderreihen, jeder mit Punkt */
  const sentences = (list) => list.map((t) => (/[.!?)]$/.test(t.trim()) ? t.trim() : `${t.trim()}.`)).join(" ");

  /** Oeffnungszeiten aus OSM lesbar: „Tu,We 09:00-17:00; PH off“ -> „Di, Mi 09:00–17:00; Feiertag zu“ */
  const DAY = { Tu: "Di", We: "Mi", Th: "Do", Su: "So", PH: "Feiertag", SH: "Ferien", off: "zu", closed: "zu" };
  const hoursDe = (t) => String(t || "").replace(/\b(Tu|We|Th|Su|PH|SH|off|closed)\b/g, (m) => DAY[m])
    .replace(/,(?=\S)/g, ", ").replace(/(\d)-(?=\d)/g, "$1–");

  const api = { frame, path, dist, nearPlace, siteFor, address, coords, goalOf, addressText, pickIssues, pickSteep, pickWater, sentences, hoursDe, MAX_AMBER };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }
  root.Roadbook = api;

  /* ---------------------------------------------------------------- Seite (nutzt die Funktionen aus rig.js) */
  const LKEY = "rig.roadbook";
  let full = true, wasTitle = "", wasY = 0;
  try { full = localStorage.getItem(LKEY) !== "kurz"; } catch { /* privat */ }
  const box = document.createElement("section");
  box.id = "roadbook"; box.hidden = true; box.setAttribute("aria-label", "Roadbook");
  document.body.appendChild(box);

  const flat = (r) => r.segments.flatMap((s) => s.c);
  const km = (v) => `km ${fmt(v, 1)}`;
  const dateText = (iso) => {
    if (!iso) return "";
    const d = new Date(`${iso}T12:00:00`);
    return `${WD[d.getDay()]} ${String(d.getDate()).padStart(2, "0")}.${String(d.getMonth() + 1).padStart(2, "0")}.${d.getFullYear()}`;
  };
  const title = () => {
    const base = combined || route, info = titleInfo || { pts: null };
    return ReiseTitel.title({ name: base.name, ...info, countries: (base.rig || {}).countries });
  };

  /** Alles, was aufs Papier kommt – ganze Reise, auch wenn gerade nur eine Etappe angezeigt wird */
  function collect() {
    const base = combined || route;
    const plan = fuelPlan(base);
    markStopCountries(plan, base);
    const sch = trip ? schedule() : null;
    const P = window.plannerResult && window.planner;
    const pts = P && P.titel ? P.titel().pts || [] : [];
    const sites = trip && viaPlanner() ? tripSites() : [];
    const camps = base.pois.filter((p) => p.group === "camp" && !isStation(p));
    const cross = trip && CRULES ? LaenderRegeln.crossings(trip.stages.map((s) => (s.rig && s.rig.countries) || [])) : [];
    const water = (waterPlanFor() || { stations: [] }).stations;
    const count = trip ? trip.stages.length : 1;
    const stages = (trip ? trip.stages : [route]).map((s, i) => {
      const [k0, k1] = trip ? combined.stageBounds[i] : [0, route.stats.km];
      const n = trip ? s.stage.n : 1, last = i === count - 1, row = sch ? sch.rows[i] : null;
      const inside = (x) => (x.stage != null && trip ? x.stage === n : x.km >= k0 && x.km <= k1);
      const local = (x) => ({ ...x, km: x.km - k0 });
      const line = flat(s), e = line[line.length - 1], end = { lat: e[0], lon: e[1] };
      const planned = last ? (pts.length ? pts[pts.length - 1].name : "") : (sites[i] || {}).name;
      const dest = planned || goalOf(trip ? s.stage.name : s.name) || "Ziel";
      const own = camps.filter(inside).map(local);
      const site = siteFor(dest, end, own);
      const sc = Einfach.stageCamps([{ km: k1 - k0, pois: own.map((p) => ({ ...p, near_stage: p.near_stage === n ? 1 : p.near_stage })) }],
        (p) => CampFilter.fitsRig(p.flags || {}, veh), isStation, 4)[0].camps;
      return { s, i, n, row, line, end, last, when: stageWhen(n), km: k1 - k0,
        hours: row ? row.drive : travelHours(s), issues: evaluate(s), steep: (s.rig || {}).steep || [], places: s.places || [],
        fuel: plan.diesel.stops.filter(inside).map((x) => ({ ...x, kmLocal: x.km - k0 })),
        adblue: plan.ad.ok ? [] : (plan.ad.stops || []).filter(inside).map((x) => ({ ...x, kmLocal: x.km - k0 })),
        gaps: plan.diesel.gaps.filter((g) => g.from >= k0 && g.from < k1).map((g) => ({ from: g.from - k0, to: g.to - k0 })),
        tank: levelAt(plan.diesel.levels, k0), water: water.filter(inside).map(local), cross: cross.filter((c) => c.stage === i),
        goal: { name: (site && site.name && !planned ? site.name : dest.split(",")[0]).trim(), address: address(site, dest), phone: ((site && site.flags) || {}).phone || "",
          website: ((site && site.flags) || {}).website || "", site, ...end },
        alt: sc.filter((p) => !site || p.osm !== site.osm).slice(0, 3) };
    });
    return { base, plan, sch, stages, toll: tollFor(base), title: title() };
  }

  /* ---- Bausteine */
  const NO_MAP = `<p class="rb-nomap">Karte konnte nicht geladen werden</p>`;
  function mapHtml(lines, marks, w, h) {
    const f = frame(lines.flatMap((l) => l.pts), w, h);
    const pc = (v, a) => `${(v / a * 100).toFixed(3)}%`;
    const tiles = f.tiles.map((t) => `<img alt="" referrerpolicy="strict-origin-when-cross-origin" src="https://tile.openstreetmap.org/${f.z}/${t.x}/${t.y}.png" `
      + `style="left:${pc(t.left, w)};top:${pc(t.top, h)};width:${pc(t.size + 1, w)};height:${pc(t.size + 1, h)}">`).join("");
    const dd = lines.map((l) => ({ d: path(l.pts, f.xy), color: l.color }));
    const svg = dd.map((l) => `<path d="${l.d}" stroke="#fff" stroke-width="6.5"/>`).join("") + dd.map((l) => `<path d="${l.d}" stroke="${l.color}" stroke-width="3.6"/>`).join("");
    const pins = marks.filter((m) => Number.isFinite(m.lat) && Number.isFinite(m.lon)).map((m) => {
      const [x, y] = f.xy(m.lat, m.lon), r = m.t.length > 2 ? 10 : 8.5;
      return `<g><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r}" fill="${m.c}" stroke="#fff" stroke-width="1.6"/>`
        + `<text x="${x.toFixed(1)}" y="${(y + 3.3).toFixed(1)}">${esc(m.t)}</text></g>`;
    }).join("");
    return `<div class="rb-map" style="aspect-ratio:${w}/${h}">${NO_MAP}${tiles}<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">${svg}${pins}</svg>`
      + `<span class="rb-attr">© OpenStreetMap-Mitwirkende</span></div>`;
  }
  const C = { red: "#c92a2a", amber: "#b35c00", fuel: "#1864ab", water: "#0b7285", goal: "#17624f" };
  const mark = (t, c) => `<span class="rb-mark" style="background:${c}">${esc(t)}</span>`;
  const table = (cls, rows) => `<table class="rb-tab ${cls}"><tbody>${rows.join("")}</tbody></table>`;
  const more = (n, one, many) => (n > 0 ? `<p class="rb-more">Dazu ${n} ${n === 1 ? one : many} – alle stehen im RigAnalyzer.</p>` : "");
  const siteKind = (p) => campKind(p);

  function goalHtml(g, head) {
    const f = (g.site && g.site.flags) || {};
    const bits = [g.site && siteKind(g.site), f.hours && `Öffnungszeiten ${hoursDe(f.hours)}`, RESERVATION[f.reservation], f.charge && `Gebühr ${f.charge}`, f.power && "Strom", f.shower && "Duschen", f.toilets && "WC", f.wifi && "WLAN"].filter(Boolean);
    return `<div class="rb-goal"><h4>${esc(head)}</h4><b>${esc(g.name)}</b>${g.address ? `, ${esc(g.address)}` : ""}`
      + `<br>${g.phone ? `Tel. ${esc(g.phone)} · ` : ""}Koordinaten ${coords(g)}${bits.length ? `<br><small>${esc(bits.join(" · "))}</small>` : ""}</div>`;
  }

  function stageHtml(x, count, full) {
    const r = x.row, rig = x.s.rig || {};
    const iss = pickIssues(x.issues, full), steep = pickSteep(x.steep, full), water = pickWater(x.water, full, x.km, x.goal.site && x.goal.site.osm);
    const lez = x.issues.filter((i) => i.kind === "lez" && (full || i.sev !== "green"));
    const facts = [`${fmt(x.km)} km`, `${hm(x.hours)} Fahrt`, r && `ab ${hhmm(r.dep)}, an ca. ${hhmm(r.arr)}`,
      rig.ascent != null && `${fmt(rig.ascent)} hm bergauf, ${fmt(rig.descent || 0)} hm bergab`, `Tank bei Abfahrt ca. ${fmt(x.tank)} l`].filter(Boolean);
    const nights = r && !x.last ? (r.nights ? `${r.nights} ${r.nights === 1 ? "Nacht" : "Nächte"}` : "ohne Übernachtung") : "";
    let h = `<header class="rb-sh"><span class="rb-n">${count > 1 ? `Etappe ${x.i + 1} von ${count}` : "Strecke"}${x.when ? ` · ${esc(dateText(x.when))}` : r ? ` · Tag ${r.day + 1}` : ""}</span>`
      + `<h2>${esc(trip ? String(x.s.stage.name || "").replace(/^Etappe \d+:\s*/, "") : x.s.name)}</h2><p>${esc(facts.join(" · "))}</p></header>`;
    if (full) {
      h += mapHtml([{ pts: x.line, color: "#2f6fbf" }], [
        ...water.list.map((s, k) => ({ ...s, t: `W${k + 1}`, c: C.water })),
        ...iss.list.map((i, k) => ({ ...i, t: String(k + 1), c: C[i.sev] })),
        ...x.fuel.map((s, k) => ({ ...s, t: `T${k + 1}`, c: C.fuel })), { lat: x.line[0][0], lon: x.line[0][1], t: "S", c: C.goal }, { ...x.end, t: "Z", c: C.goal }], 700, 240);
    }
    for (const c of x.cross) {
      const name = ((CRULES.countries || {})[c.cc] || {}).name || CC_DE[c.cc] || c.cc, t = LaenderRegeln.entryHint(CRULES, c.cc, crCtx(x.when));
      h += `<p class="rb-note"><b>Ab hier ${esc(name)}</b>${t ? `: ${esc(t)}` : " – Regeln vor der Reise selbst prüfen"}</p>`;
    }
    h += (iss.list.length ? `<h3>Engstellen und Hinweise</h3>` + table("rb-iss", iss.list.map((i, k) => {
      const at = nearPlace(i, x.places);
      return `<tr><td>${mark(String(k + 1), C[i.sev])}</td><td class="km">${km(i.km0)}</td><td><b>${i.sev === "red" ? "Passt nicht – " : ""}${esc(i.title)}</b><br>${esc(i.detail)}</td>`
        + `<td class="at">${at ? `bei ${esc(at)}<br>` : ""}${Number.isFinite(i.lat) ? coords(i) : ""}</td></tr>`;
    })) : `<p class="rb-line"><b>Engstellen:</b> ${iss.more ? "keine, die an euren Maßen scheitert." : "laut Karte keine."}</p>`)
      + more(iss.more, "weitere Stelle zum Prüfen", "weitere Stellen zum Prüfen");
    if (lez.length) h += `<h3>Umweltzonen</h3><ul>${lez.map((i) => `<li><b>${esc(i.title)}</b> · ${esc(i.detail.replace(/ · Etappe \d+$/, ""))}</li>`).join("")}</ul>`;
    if (steep.list.length) {
      h += `<h3>Steile Abschnitte</h3><ul>${steep.list.map((s) => { const at = nearPlace(s, x.places); return `<li>${km(s.km0)}: ${s.dir === "up" ? "Steigung" : "Gefälle"} bis ${fmt(s.max)} %, ${fmt(s.len / 1000, 1)} km lang${at ? `, bei ${esc(at)}` : ""}</li>`; }).join("")}</ul>`
        + more(steep.more, "weiterer steiler Abschnitt", "weitere steile Abschnitte");
    }
    h += (x.fuel.length ? `<h3>Tanken</h3>` + table("rb-fuel", x.fuel.map((s, k) => {
      const d = CRULES && s.cc ? LaenderRegeln.dieselName(CRULES, s.cc) : null, at = nearPlace(s, x.places);
      return `<tr><td>${mark(`T${k + 1}`, C.fuel)}</td><td class="km">${km(s.kmLocal)}</td><td><b>${esc(s.name || "Tankstelle")}</b><br>ca. ${fmt(s.liters)} l tanken, ${s.live ? "" : "geschätzt "}${fmt(s.price, 2)} €/l`
        + `${s.live && s.live.at ? ` (Stand ${new Date(s.live.at * 1000).toLocaleDateString("de-DE")})` : ""}${d ? ` · Diesel heißt hier „${esc(d)}“` : ""}</td><td class="at">${at ? `bei ${esc(at)}<br>` : ""}${coords(s)}</td></tr>`;
    })) : `<p class="rb-line"><b>Tanken:</b> auf dieser Etappe nicht nötig.</p>`)
      + x.gaps.map((g) => `<p class="rb-note">Zwischen ${km(g.from)} und ${km(g.to)} liegt keine Tankstelle in Reichweite. Vorher volltanken.</p>`).join("")
      + x.adblue.map((s) => `<p class="rb-note">AdBlue nachfüllen: ${km(s.kmLocal)}, ${esc(s.name || "Tankstelle")} (${coords(s)})</p>`).join("");
    if (water.list.length) {
      h += `<h3>Wasser und Entsorgung</h3>${table("rb-wat", water.list.map((s, k) => {
        const what = [s.water && "Frischwasser", s.dump && "Entsorgung"].filter(Boolean).join(" und "), info = WaterPlan.info({ ...s, hours: hoursDe(s.hours) }), at = nearPlace(s, x.places);
        const name = s.name || `${s.kind === "camp_site" ? "Campingplatz" : s.kind === "caravan_site" ? "Stellplatz" : s.dump ? "Entsorgungsstation" : "Wasserstelle"}${at ? ` bei ${at}` : ""}`;
        return `<tr><td>${mark(`W${k + 1}`, C.water)}</td><td class="km">${km(s.km)}</td><td><b>${esc(name)}</b> · ${what}${s.probable ? " (wahrscheinlich)" : ""}${info ? ` · ${esc(info)}` : ""}</td><td class="at">${coords(s)}</td></tr>`;
      }))}${more(water.more, "weitere Stelle", "weitere Stellen")}`;
    }
    h += goalHtml(x.goal, x.last ? "Ziel" : `Übernachtung${nights ? ` · ${nights}` : ""}`);
    if (x.alt.length && (full || (!x.last && !x.goal.site))) {
      h += `<h3>${x.goal.site ? "Alternativen in der Nähe" : "Plätze in der Nähe"}</h3><ul class="rb-alt">${x.alt.slice(0, full ? 3 : 1).map((p) => {
        const f = p.flags || {}, a = address(p, "");
        return `<li><b>${esc(campName(p))}</b> · ${esc(siteKind(p))}${a ? ` · ${esc(a)}` : ""}${f.phone ? ` · Tel. ${esc(f.phone)}` : ""} · ${fmt(dist(x.end, p), 1)} km Luftlinie vom Ziel · ${coords(p)}${p.fit === "unknown" ? " · Länge unbekannt" : p.fit === "likely_no" ? " · wohl zu kurz für euch" : ""}</li>`;
      }).join("")}</ul>`;
    }
    return h;
  }

  function coverHtml(d) {
    const { base, sch, stages, toll } = d, rows = sch ? sch.rows : [], cfg = tripCfg();
    const days = rows.length ? rows[rows.length - 1].day + 1 : 1;
    const hours = stages.reduce((a, x) => a + x.hours, 0);
    const bud = trip ? tripBudget(rows, days).b : null;
    const span = cfg.date ? `${dateText(cfg.date)}${trip && days > 1 ? ` bis ${dateText(stages[stages.length - 1].when)}` : ""}` : "";
    const facts = [["Strecke", `${fmt(base.stats.km)} km`], ["Fahrzeit", hm(hours)], trip && ["Dauer", `${days} ${days === 1 ? "Tag" : "Tage"}, ${stages.length} Etappen`],
      ["Diesel", `ca. ${fmt(d.plan.liters)} l, ${d.plan.diesel.stops.length} ${d.plan.diesel.stops.length === 1 ? "Tankstopp" : "Tankstopps"}`],
      toll.total && ["Maut und Vignetten", toll.total], bud && bud.lines.length && ["Budget", `${Budget.fmt(bud.total)}${bud.perPerson ? `, ${Budget.fmt(bud.perPerson)} je Person` : ""}`]].filter(Boolean);
    const vehicle = [`${fmt(veh.height, 2)} m hoch`, `${fmt(veh.width, 2)} m breit`, `${fmt(veh.length, 1)} m lang`, `${fmt(veh.weight, 1)} t`, `zulässig ${fmt(veh.zgg, 1)} t`, veh.trailer && "mit Anhänger"].filter(Boolean).join(" · ");
    const colors = stages.map((_, i) => (stages.length > 1 ? STAGE_COLORS[i % STAGE_COLORS.length] : "#2f6fbf"));
    return `<header class="rb-cover"><span class="rb-n">Roadbook</span><h1>${esc(d.title)}</h1>${span ? `<p>${esc(span)}</p>` : ""}</header>`
      + mapHtml(stages.map((x, i) => ({ pts: x.line, color: colors[i] })), [{ lat: stages[0].line[0][0], lon: stages[0].line[0][1], t: "S", c: C.goal },
        ...stages.map((x, i) => ({ ...x.end, t: stages.length > 1 ? String(i + 1) : "Z", c: stages.length > 1 ? colors[i] : C.goal }))], 700, full ? 430 : 330)
      + `<dl class="rb-facts">${facts.map(([a, b]) => `<div><dt>${esc(a)}</dt><dd>${esc(b)}</dd></div>`).join("")}</dl>`
      + `<p class="rb-veh"><b>${esc(store.active)}</b> · ${esc(vehicle)}</p>`
      + (stages.length > 1 ? `<table class="rb-tab rb-plan"><thead><tr><th></th><th>Tag</th><th>Ziel</th><th>Strecke</th><th>ab / an</th><th>Nächte</th></tr></thead><tbody>${stages.map((x, i) =>
        `<tr><td>${mark(String(i + 1), colors[i])}</td><td>${esc(x.when ? dateText(x.when) : `Tag ${x.row.day + 1}`)}</td><td>${esc(x.goal.name)}</td><td>${fmt(x.km)} km</td><td>${hhmm(x.row.dep)} / ${hhmm(x.row.arr)}</td><td>${x.last ? "–" : x.row.nights}</td></tr>`).join("")}</tbody></table>` : "");
  }

  function appendixHtml(d) {
    const cs = [...((d.base.rig || {}).countries || [])].sort((a, b) => (a.stage || 0) - (b.stage || 0) || (a.enter_km || 0) - (b.enter_km || 0));
    const when = (c) => stageWhen(c.stage ?? (route.stage && route.stage.n));
    const sheets = cs.map((c) => ({ c, sh: CRULES ? LaenderRegeln.sheet(CRULES, c.cc, crCtx(when(c))) : null }));
    const sos = sheets.map(({ c, sh }) => {
      const g = sh && sh.groups.find((x) => x.k === "notruf");
      return `<tr><td><b>${esc(c.name)}</b></td><td>${g ? g.items.map((i) => esc(i.t)).join("<br>") : "Keine Angaben, Notruf in der EU: 112"}</td></tr>`;
    });
    const tolls = cs.map((c) => {
      const t = d.toll.rows.find((x) => x.cc === c.cc) || {}, rr = RULES[c.cc] ? RULES[c.cc](veh.zgg, veh.trailer) : { toll: "Maut- und Vignettenregeln vor der Reise prüfen." };
      const sp = d.toll.special.filter((x) => x.cc === c.cc).map((x) => `<br>${esc(x.name)}: ${esc(x.text)}${x.detail ? ` <small>${esc(x.detail)}</small>` : ""}`).join("");
      return `<tr><td><b>${esc(c.name)}</b><br>${fmt(c.km)} km</td><td>${t.text ? `<b>${esc(t.text)}</b>${t.detail ? `<br><small>${esc(t.detail)}</small>` : ""}` : esc(c.motorway_km ? rr.toll : "Keine Autobahn oder Schnellstraße auf dieser Route.")}${sp}`
        + `${speedLine(c.cc) ? `<br><small>${esc(speedLine(c.cc))}</small>` : ""}</td></tr>`;
    });
    let h = `<header class="rb-sh"><h2>Anhang</h2></header><h3>Notruf und Pannenhilfe</h3>${table("rb-cc", sos)}`
      + `<h3>Maut, Vignetten, Tempo${d.toll.total ? ` – zusammen ${esc(d.toll.total)}` : ""}</h3>${table("rb-cc", tolls)}`;
    if (full && CRULES) {
      h += `<h3>Länderregeln für euer Fahrzeug</h3>` + sheets.map(({ c, sh }) => (sh
        ? `<div class="rb-rules"><h4>${esc(sh.name)}</h4>${sh.groups.filter((g) => g.k !== "notruf").map((g) => `<p><b>${esc(g.label)}:</b> ${esc(sentences(g.items.map((i) => i.t + (i.period ? ` (${i.period})` : ""))))}</p>`).join("")}</div>`
        : `<p><b>${esc(c.name)}:</b> noch keine Regeln hinterlegt, vor der Reise selbst prüfen.</p>`)).join("")
        + `<p class="rb-more">Quellen: ADAC-Länderseiten und weitere, einzeln im RigAnalyzer verlinkt.</p>`;
    }
    return h;
  }

  function render() {
    const d = collect(), n = d.stages.length;
    const pages = full ? d.stages.map((x) => `<article class="rb-sheet rb-stage">${stageHtml(x, n, true)}</article>`).join("")
      : `<article class="rb-sheet rb-short">${d.stages.map((x) => `<section class="rb-stage">${stageHtml(x, n, false)}</section>`).join("")}</article>`;
    const now = new Date();
    box.innerHTML = `<div class="rb-bar"><b>Roadbook</b><span class="rb-seg" role="group" aria-label="Umfang">`
      + `<button type="button" data-rb="kurz" aria-pressed="${!full}">Kurz</button><button type="button" data-rb="lang" aria-pressed="${full}">Ausführlich</button></span>`
      + `<button type="button" class="primary" data-rb="print">Drucken / als PDF</button><button type="button" class="ghost" data-rb="copy">Adressen kopieren</button>`
      + `<button type="button" class="ghost" data-rb="close">Schließen</button><span class="rb-st" id="rb-st" role="status"></span></div>`
      + `<div class="rb-paper"><article class="rb-sheet">${coverHtml(d)}</article>${pages}<article class="rb-sheet">${appendixHtml(d)}`
      + `<p class="rb-foot">Erstellt am ${now.toLocaleDateString("de-DE")} mit ${esc($("ver").textContent.trim())}. Alle Angaben ohne Gewähr – Schilder vor Ort gehen vor. Kartendaten © OpenStreetMap-Mitwirkende (ODbL).</p></article></div>`;
    for (const img of box.querySelectorAll(".rb-map img")) img.addEventListener("error", () => { img.remove(); });
    root.Roadbook.last = d;
  }
  const say = (t) => { const s = $("rb-st"); if (s) s.textContent = t; };

  function open() {
    if (!route) return;
    wasTitle = document.title; wasY = window.scrollY;
    render();
    box.hidden = false; document.body.classList.add("rb-open");
    document.title = `Roadbook-${ReiseTitel.fileName(title())}`;   // wird im Druckdialog zum Dateinamen
    window.scrollTo(0, 0);
    box.querySelector('[data-rb="print"]').focus();
  }
  function close() {
    if (box.hidden) return;
    box.hidden = true; box.innerHTML = ""; document.body.classList.remove("rb-open");
    document.title = wasTitle;
    map.invalidateSize(); window.dispatchEvent(new Event("resize"));
    window.scrollTo(0, wasY);
    $("rb-open").focus();
  }
  /** erst drucken, wenn die Karten da sind – hoechstens 12 s warten */
  async function print(btn) {
    btn.disabled = true;
    const imgs = [...box.querySelectorAll(".rb-map img")], wait = imgs.filter((i) => !i.complete);
    if (wait.length) {
      say("Karten werden geladen …");
      await Promise.race([Promise.all(wait.map((i) => new Promise((ok) => { i.addEventListener("load", ok); i.addEventListener("error", ok); }))), new Promise((ok) => { setTimeout(ok, 12000); })]);
    }
    say(""); btn.disabled = false;
    if (!box.hidden) window.print();
  }
  async function copy(tell) {
    const d = collect();
    const text = addressText(d.title, d.stages.map((x) => ({ n: x.i + 1, date: dateText(x.when), ...x.goal })));
    try {
      await navigator.clipboard.writeText(text);
      tell(d.stages.length > 1 ? `${d.stages.length} Adressen kopiert` : "Adresse kopiert");
    } catch { window.prompt("Kopieren ging nicht von selbst – hier markieren und kopieren:", text); }
  }

  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-rb]");
    if (!b) return;
    const a = b.dataset.rb;
    if (a === "close") close();
    else if (a === "print") print(b);
    else if (a === "copy") copy(say);
    else {
      full = a === "lang";
      try { localStorage.setItem(LKEY, a); } catch { /* privat */ }
      render();
      box.querySelector(`[data-rb="${a}"]`).focus();
    }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !box.hidden) close(); });
  $("rb-open").addEventListener("click", open);
  $("rb-copy").addEventListener("click", () => copy((t) => {
    $("rb-copy-st").textContent = t;
    setTimeout(() => { $("rb-copy-st").textContent = ""; }, 4000);
  }));
})(typeof window !== "undefined" ? window : globalThis);
