/* „Diese Reise“ im Planer (#114 Stufe 3, nur RigAnalyzer): Werte, die sich je Reise ändern – Füllstand Diesel und
   AdBlue beim Start und ein Schätzpreis für Diesel (zählt nur, wo es keine echten Preise gibt).
   Das Fahrzeugprofil liefert die Vorgabe, die Tour speichert nur ihre Abweichungen (plan.reise). */
(function (root) {
  const FIELDS = {
    start: { min: 0, max: 100, label: "Diesel beim Start", unit: "%" },
    adstart: { min: 0, max: 100, label: "AdBlue beim Start", unit: "%" },
    price: { min: 0.5, max: 5, label: "Schätzpreis Diesel", unit: "€/l" },
  };
  const num = (x) => (x === null || x === "" || typeof x === "boolean" ? NaN : Number(x));
  const ok = (k, v) => Number.isFinite(v) && v >= FIELDS[k].min && v <= FIELDS[k].max;
  /** Nur bekannte Felder mit Werten in den Grenzen. */
  function clean(o) {
    const out = {};
    if (!o || typeof o !== "object") return out;
    for (const k of Object.keys(FIELDS)) {
      const v = num(o[k]);
      if (ok(k, v)) out[k] = v;
    }
    return out;
  }
  /** Werte dieser Reise: Vorgabe aus dem Profil, darüber die eigenen der Tour. */
  function values(veh, own) {
    const v = veh || {};
    return { start: v.start, adstart: v.adstart, price: v.price, ...clean(own) };
  }
  /** Eigene Werte ohne die, die ohnehin der Vorgabe entsprechen (gespeichert wird nur, was abweicht). */
  function diff(own, veh) {
    const c = clean(own), v = veh || {};
    for (const k of Object.keys(c)) if (c[k] === num(v[k])) delete c[k];
    return c;
  }
  /** Eingabe „95“, „2,09“ → Zahl oder null (leer/ungültig/außerhalb der Grenzen). */
  function parse(k, txt) {
    const v = num(String(txt ?? "").trim().replace(",", "."));
    return FIELDS[k] && String(txt ?? "").trim() !== "" && ok(k, v) ? v : null;
  }
  const de = (x, d) => Number(x).toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d });
  /** Kurztext für die Zeile: „Diesel 100 % · AdBlue 100 % · Schätzpreis 2,14 €/l“. */
  function summary(vals, { adblue = true } = {}) {
    const v = vals || {}, parts = [];
    parts.push(`Diesel ${Number.isFinite(num(v.start)) ? de(v.start, 0) : "–"} %`);
    if (adblue) parts.push(`AdBlue ${Number.isFinite(num(v.adstart)) ? de(v.adstart, 0) : "–"} %`);
    parts.push(num(v.price) > 0 ? `Schätzpreis ${de(v.price, 2)} €/l` : "Schätzpreis Standard");
    return parts.join(" · ");
  }
  const api = { FIELDS, clean, values, diff, parse, summary };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.ReiseZeile = api;
})(typeof window !== "undefined" ? window : globalThis);
