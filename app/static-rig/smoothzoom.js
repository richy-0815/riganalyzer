/* Weicher Mausrad-/Touchpad-Zoom fuer die Rig-Karte (seit 0.59.0).
   Leaflets eigener Mausrad-Zoom rundet jeden 20-ms-Schub auf eine Viertelstufe AUF und bricht dabei die laufende
   Animation ab: am Touchpad ruckelt es in Stufen und die Tempo-Wahl („⚙ Karte“) wirkt gar nicht (gemessen: 6 → 7,25
   bei allen drei Stufen). Hier sammeln die Drehungen stufenlos ein Ziel, die Karte gleitet pro Bild dorthin –
   um den Mauszeiger herum. Reine Rechenfunktionen auch fuer node --test; im Browser window.SmoothZoom.attach(map, tempo). */
(function () {
  // Bildschirm-Pixel Drehung je Zoomstufe: ein Mausrad-Klick (100 px) ≈ ½ / 1 / 2 Stufen
  const PER_LEVEL = { normal: 200, schnell: 100, sehr_schnell: 50 };
  const TAU = 90;   // ms: Zeitkonstante des Gleitens (nach ~0,4 s angekommen)

  /** Wheel-Ereignis -> Pixel (positiv = hochdrehen = reinzoomen). Zeilen/Seiten wie im Browser umgerechnet;
   *  bewusst nicht Leaflets getWheelDelta – das teilt am Mac durch 3 × Pixeldichte, auf Windows anders. */
  function pixels(e) {
    const f = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;
    return -(e.deltaY || 0) * f;
  }
  /** Pixel -> Zoomstufen, linear (kein Runden je Schub). */
  function levels(px, tempo) {
    return px / (PER_LEVEL[tempo] || PER_LEVEL.schnell);
  }
  /** Ein Bild weiter gleiten (dt in ms), unabhaengig von der Bildrate; nah am Ziel einrasten. */
  function step(cur, goal, dt) {
    const next = cur + (goal - cur) * (1 - Math.exp(-dt / TAU));
    return Math.abs(goal - next) < 0.01 ? goal : next;
  }

  const api = { PER_LEVEL, pixels, levels, step };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }

  /** Karte umstellen: Leaflets Mausrad-Zoom aus, eigener an. tempo() liefert die aktuelle Stufe (Vorliebe am Login). */
  function attach(map, tempo) {
    map.scrollWheelZoom.disable();
    const box = map.getContainer();
    let goal = null, anchor = null, mouse = null, raf = 0, last = 0, endT = 0, moving = false;

    function frame(t) {
      const dt = Math.min(t - last, 64); last = t;
      const z = step(map.getZoom(), goal, dt);
      // Punkt unter dem Mauszeiger bleibt stehen
      const half = map.getSize().divideBy(2);
      const center = map.unproject(map.project(anchor, z).subtract(mouse.subtract(half)), z);
      if (!moving) { map._moveStart(true, false); moving = true; }
      map._move(center, z);
      if (z !== goal) raf = requestAnimationFrame(frame);
      else { raf = 0; finish(); }
    }
    function finish() {
      clearTimeout(endT);
      endT = setTimeout(() => {   // erst wenn nichts mehr kommt: Kacheln/Ebenen auf den neuen Stand
        if (raf || !moving) return;
        moving = false; goal = null;
        map._moveEnd(true);
      }, 120);
    }
    box.addEventListener("wheel", (e) => {
      e.preventDefault(); e.stopPropagation();
      const d = pixels(e);
      if (!d) return;
      mouse = map.mouseEventToContainerPoint(e);
      if (goal === null) { map._stop(); goal = map.getZoom(); }
      anchor = map.containerPointToLatLng(mouse);
      goal = Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), goal + levels(d, tempo())));
      if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); }
    }, { passive: false });
  }

  window.SmoothZoom = { ...api, attach };
})();
