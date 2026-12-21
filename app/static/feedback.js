/* Rueckmeldung: Formular -> POST /api/feedback (Cookie + CSRF).
   Herkunftsseite aus ?von= (das Menue haengt sie an) – der Reverse-Proxy setzt „Referrer-Policy: no-referrer“,
   document.referrer ist im Betrieb deshalb leer. Lokal ohne Proxy bleibt der Referrer als Rueckfall.
   Anhaenge: Auswahl oder Einfuegen per Strg+V, bis zu 3 – dann multipart statt JSON.
   Reine Funktionen fromPage und addFiles auch fuer node --test. */
(function (root) {
  const MAX = 200;
  const ok = (p) => typeof p === "string" && p.startsWith("/") && !p.startsWith("//") && !p.startsWith("/rueckmeldung");
  function fromPage(search, referrer, origin) {
    try {
      const v = new URLSearchParams(search || "").get("von");
      if (v) return ok(v) ? v.slice(0, MAX) : "";
      const r = referrer && new URL(referrer);
      const p = r && r.origin === origin ? r.pathname + r.hash : "";
      return ok(p) ? p.slice(0, MAX) : "";
    } catch { return ""; }
  }
  const MAX_FILES = 3, MAX_IMAGE = 5 * 1024 * 1024, MAX_TEXT = 200 * 1024;
  const IMG = ["image/png", "image/jpeg", "image/webp"];
  const isText = (f) => /\.(txt|log)$/i.test(f.name || "");
  /* vorhandene Liste + neue Dateien -> { list, error }: Typ/Groesse vorab pruefen (der Server prueft nochmal). */
  function addFiles(list, incoming) {
    const out = list.slice();
    let error = "";
    for (const f of incoming) {
      if (out.length >= MAX_FILES) { error = `Höchstens ${MAX_FILES} Anhänge.`; break; }
      if (IMG.includes(f.type)) {
        if (f.size > MAX_IMAGE) { error = `„${f.name}“ ist zu groß (Bilder bis 5 MB).`; continue; }
      } else if (isText(f)) {
        if (f.size > MAX_TEXT) { error = `„${f.name}“ ist zu groß (Textdateien bis 200 KB).`; continue; }
      } else { error = `„${f.name}“: nur Bilder (PNG, JPEG, WebP) oder Textdateien (.txt, .log).`; continue; }
      out.push(f);
    }
    return { list: out, error };
  }
  if (typeof module !== "undefined" && module.exports) { module.exports = { fromPage, addFiles }; return; }
  root.FeedbackForm = { fromPage, addFiles };

  const $ = (id) => document.getElementById(id);
  const csrf = () => (document.cookie.match(/(?:^|; )ra_csrf=([^;]+)/) || [])[1] || "";
  const form = $("fb-form");
  if (!form) return;
  const from = fromPage(location.search, document.referrer, location.origin);
  let files = [];
  const input = $("fb-file"), att = $("fb-att");
  function render() {
    att.replaceChildren();
    files.forEach((f, i) => {
      const li = document.createElement("li");
      if (f.type.startsWith("image/")) {
        const img = document.createElement("img");   // data:-URL – die CSP erlaubt kein blob:
        img.alt = "";
        const rd = new FileReader();
        rd.onload = () => { img.src = rd.result; };
        rd.readAsDataURL(f);
        li.append(img);
      } else li.append("📄 ");
      li.append(`${f.name} (${Math.max(1, Math.round(f.size / 1024))} KB)`);
      const rm = document.createElement("button");
      rm.type = "button";
      rm.className = "ghost small";
      rm.textContent = "✕";
      rm.title = "Anhang entfernen";
      rm.setAttribute("aria-label", `${f.name} entfernen`);
      rm.addEventListener("click", () => { files.splice(i, 1); render(); });
      li.append(rm);
      att.append(li);
    });
    input.disabled = files.length >= MAX_FILES;
  }
  function take(list) {
    const r = addFiles(files, list);
    files = r.list;
    render();
    if (r.error) show(r.error, true); else $("fb-msg").hidden = true;
  }
  input.addEventListener("change", () => { take([...input.files]); input.value = ""; });
  form.addEventListener("paste", (ev) => {
    const pasted = [...(ev.clipboardData?.files || [])];
    if (!pasted.length) return;   // normaler Text bleibt normaler Text
    ev.preventDefault();
    const stamp = new Date().toISOString().slice(0, 19).replace(/[T:]/g, "-");
    take(pasted.map((f, i) => (f.name && f.name !== "image.png") ? f
      : new File([f], `screenshot-${stamp}${i ? `-${i}` : ""}.${(f.type.split("/")[1] || "png").replace("jpeg", "jpg")}`, { type: f.type })));
  });
  function show(text, bad) {
    const m = $("fb-msg");
    m.textContent = text;
    m.className = bad ? "lg-err" : "lg-ok";
    m.hidden = false;
  }
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    const fields = { kind: form.kind.value, text: form.text.value, page: form.page.checked ? from : "" };
    let body, headers = { "X-RA-CSRF": csrf() };
    if (files.length) {
      body = new FormData();
      for (const [k, v] of Object.entries(fields)) body.append(k, v);
      for (const f of files) body.append("files", f, f.name);
    } else {
      body = JSON.stringify(fields);
      headers = { ...headers, "Content-Type": "application/json" };
    }
    try {
      const r = await fetch("/api/feedback", { method: "POST", headers, body });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : r.status === 413 ? "Anhänge zu groß." : `Fehler ${r.status}`);
      form.reset();
      files = [];
      render();
      show("Danke! Deine Rückmeldung ist angekommen.");
    } catch (e) {
      show(e.message || "Senden nicht möglich.", true);
    } finally {
      btn.disabled = false;
    }
  });
})(typeof window !== "undefined" ? window : globalThis);
