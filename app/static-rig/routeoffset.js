/* Linie seitlich versetzen (Karte, Färbung „Etappen“): jede Etappe läuft ein paar Pixel RECHTS ihrer
   Fahrtrichtung. Fährt eine Etappe dieselbe Straße zurück, liegen Hin- und Rückweg so nebeneinander statt
   übereinander. Rechnet in Bildschirm-Pixeln ({x, y}, y nach unten); die Karte rechnet bei jedem Zoom neu. */
(function (root) {
  // pts: [{x, y}], px: Versatz (positiv = rechts in Fahrtrichtung) -> neue Punkte, gleiche Anzahl
  function offsetLine(pts, px) {
    const n = pts.length;
    if (n < 2 || !px) return pts.map((p) => ({ x: p.x, y: p.y }));
    // Normale je Kante: Richtung (dx, dy) -> rechts davon (-dy, dx) bei y nach unten
    const nrm = [];
    for (let i = 0; i < n - 1; i++) {
      const dx = pts[i + 1].x - pts[i].x, dy = pts[i + 1].y - pts[i].y, len = Math.hypot(dx, dy);
      nrm.push(len ? { x: -dy / len, y: dx / len } : null);
    }
    // doppelte Punkte (Kante der Länge 0): Normale vom Nachbarn übernehmen
    for (let i = 0; i < nrm.length; i++) if (!nrm[i]) nrm[i] = nrm[i - 1] || null;
    for (let i = nrm.length - 1; i >= 0; i--) if (!nrm[i]) nrm[i] = nrm[i + 1] || { x: 0, y: 0 };
    return pts.map((p, i) => {
      const a = nrm[Math.max(0, i - 1)], b = nrm[Math.min(nrm.length - 1, i)];
      // Gehrung: Mittel der beiden Normalen, gestreckt, damit der Abstand zu beiden Kanten px bleibt;
      // bei sehr spitzen Kehren gedeckelt (sonst schießt die Ecke weit hinaus)
      let mx = a.x + b.x, my = a.y + b.y;
      const ml = Math.hypot(mx, my);
      if (ml < 1e-6) { mx = b.x; my = b.y; } else { mx /= ml; my /= ml; }
      const cos = mx * b.x + my * b.y, k = Math.min(1 / Math.max(cos, 1e-6), 2.5);
      return { x: p.x + mx * px * k, y: p.y + my * px * k };
    });
  }
  const api = { offsetLine };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.RouteOffset = api;
})(typeof window !== "undefined" ? window : globalThis);
