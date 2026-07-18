// Motor del cursor "humano" que se inyecta en la página. Playwright clica sin mover ningún
// puntero (invisible, queda fatal en una demo); esto dibuja un cursor falso y lo mueve por
// una CURVA BÉZIER con velocidad variable usando requestAnimationFrame, para que se sienta
// natural en vez de deslizarse en línea recta y a duración fija.
//
// Expone dos funciones que Python (Playwright) invoca por page.evaluate:
//   window.__moveCursor(x, y)  -> anima el cursor hasta (x,y). Devuelve una PROMESA que se
//                                 resuelve al terminar, para que Python la await-ee y espere
//                                 exactamente lo que dura la animación.
//   window.__placeCursor(x, y) -> coloca el cursor al instante (tras navegar, sin animar).
(() => {
  if (window.__cursorReady) return;
  window.__cursorReady = true;

  const SVG =
    '<svg width="24" height="24" viewBox="0 0 24 24">' +
    '<path d="M4 2 L4 20 L9 15 L12 22 L15 21 L12 14 L19 14 Z" fill="#fff" ' +
    'stroke="#1a1a1a" stroke-width="1.4" stroke-linejoin="round"/></svg>';

  let cursor = null;
  const pos = { x: 60, y: 60 }; // posición actual del cursor

  const make = () => {
    if (!document.body || cursor) return;
    cursor = document.createElement('div');
    cursor.id = '__demo_cursor';
    cursor.innerHTML = SVG;
    cursor.style.cssText =
      'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;opacity:0;' +
      'will-change:transform;transform:translate(60px,60px);' +
      'filter:drop-shadow(0 1px 2px rgba(0,0,0,.5));';
    document.body.appendChild(cursor);
  };
  const ensure = () => { if (!cursor) make(); return cursor; };

  const paint = (x, y) => {
    pos.x = x; pos.y = y;
    if (cursor) cursor.style.transform = 'translate(' + x + 'px,' + y + 'px)';
  };

  const smooth = (t) => t * t * (3 - 2 * t);            // easing: acelera y frena
  const bez = (t, a, c, b) => {                          // Bézier cuadrática (1 dimensión)
    const u = 1 - t;
    return u * u * a + 2 * u * t * c + t * t * b;
  };

  // Teletransporte instantáneo (tras navegar, para que el cursor no cruce toda la pantalla).
  window.__placeCursor = (x, y) => {
    ensure();
    cursor.style.opacity = '1';
    paint(x, y);
  };

  // Movimiento humano: curva Bézier + duración proporcional a la distancia.
  window.__moveCursor = (x, y) => new Promise((resolve) => {
    ensure();
    cursor.style.opacity = '1';
    const x0 = pos.x, y0 = pos.y;
    const dx = x - x0, dy = y - y0;
    const dist = Math.hypot(dx, dy);
    if (dist < 2) { paint(x, y); return resolve(); }

    // Punto de control perpendicular al punto medio -> la trayectoria hace curva (no recta).
    const mx = (x0 + x) / 2, my = (y0 + y) / 2;
    const nx = -dy / dist, ny = dx / dist;               // normal a la recta A->B
    const curv = (0.08 + Math.random() * 0.16) * dist * (Math.random() < 0.5 ? -1 : 1);
    const cx = mx + nx * curv, cy = my + ny * curv;

    // Duración según distancia (entre 300 y 850 ms) + un pequeño jitter -> velocidad variable.
    const dur = Math.min(850, Math.max(300, dist * 1.1)) + Math.random() * 80;
    const t0 = performance.now();

    const stepFrame = (now) => {
      let t = (now - t0) / dur;
      if (t >= 1) { paint(x, y); return resolve(); }
      const e = smooth(t);
      paint(bez(e, x0, cx, x), bez(e, y0, cy, y));
      requestAnimationFrame(stepFrame);
    };
    requestAnimationFrame(stepFrame);
  });

  make();
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', make);
})();
