// Motor del cursor "humano" que se inyecta en la página. Playwright clica sin mover ningún
// puntero (invisible, queda fatal en una demo); esto dibuja un cursor falso y lo mueve por
// una CURVA BÉZIER con velocidad variable usando requestAnimationFrame, para que se sienta
// natural en vez de deslizarse en línea recta y a duración fija.
//
// El cursor CAMBIA DE FORMA como el de un navegador real: flecha por defecto, mano sobre lo
// clicable, palito (I-beam) sobre campos de texto. No se decide desde Python: al terminar cada
// movimiento se lee el `cursor` calculado (getComputedStyle) del elemento que hay debajo, así
// que cambia exactamente donde la propia web dice que cambia, en cualquier página y sin cablear
// nada. Cada glifo tiene su HOTSPOT (el punto que "apunta"), para que el ancla no salte al mutar.
//
// Expone tres funciones que Python (Playwright) invoca por page.evaluate:
//   window.__moveCursor(x, y)  -> anima el cursor hasta (x,y). Devuelve una PROMESA que se
//                                 resuelve al terminar, para que Python la await-ee y espere
//                                 exactamente lo que dura la animación.
//   window.__placeCursor(x, y) -> coloca el cursor al instante (tras navegar, sin animar).
//   window.__clickCursor()     -> "tap": un pulso de escala para que el clic se VEA.
(() => {
  if (window.__cursorReady) return;
  window.__cursorReady = true;

  // Glifos 24x24. `hx,hy` = hotspot (punto que apunta), en coords locales del SVG. La flecha
  // apunta con la punta (4,2); la mano, con la yema del dedo (arriba); el I-beam, por su centro.
  const GLYPHS = {
    default: {
      hx: 4, hy: 2,
      svg: '<path d="M4 2 L4 20 L9 15 L12 22 L15 21 L12 14 L19 14 Z" fill="#fff" ' +
           'stroke="#1a1a1a" stroke-width="1.4" stroke-linejoin="round"/>',
    },
    pointer: {
      hx: 10, hy: 2,
      svg: '<path d="M10 2c-.83 0-1.5.67-1.5 1.5v6.7L7.2 9.4a1.5 1.5 0 0 0-2.2 2l3.1 3.8a3 3 0 0 ' +
           '0 2.33 1.1h3.07a3 3 0 0 0 3-3V9.5c0-.83-.67-1.5-1.5-1.5-.27 0-.53.07-.75.2a1.5 1.5 0 ' +
           '0 0-1.75-1.1 1.5 1.5 0 0 0-1.5-1.3c-.2 0-.4.04-.55.1V3.5C11.5 2.67 10.83 2 10 2z" ' +
           'fill="#fff" stroke="#1a1a1a" stroke-width="1.2" stroke-linejoin="round"/>',
    },
    text: {
      hx: 8, hy: 12,
      svg: '<path d="M5 3.5 H11 V5 H8.9 V19 H11 V20.5 H5 V19 H7.1 V5 H5 Z" fill="#fff" ' +
           'stroke="#1a1a1a" stroke-width="1" stroke-linejoin="round"/>',
    },
  };

  const wrap = (inner) => '<svg width="24" height="24" viewBox="0 0 24 24">' + inner + '</svg>';

  let cursor = null;
  let cur = GLYPHS.default; // glifo actual (con su hotspot)
  const pos = { x: 520, y: 320 }; // posición APUNTADA (hotspot) del cursor

  const make = () => {
    if (!document.body || cursor) return;
    cursor = document.createElement('div');
    cursor.id = '__demo_cursor';
    cursor.innerHTML = wrap(cur.svg);
    cursor.style.cssText =
      'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;opacity:1;' +
      'will-change:transform;transform:translate(' + (pos.x - cur.hx) + 'px,' + (pos.y - cur.hy) + 'px);' +
      'filter:drop-shadow(0 1px 2px rgba(0,0,0,.5));';
    document.body.appendChild(cursor);
  };
  const ensure = () => { if (!cursor) make(); return cursor; };

  // Pinta en (x,y) descontando el hotspot del glifo actual, para que sea ESE punto el que se
  // posa sobre el objetivo (y no la esquina del SVG).
  const paint = (x, y) => {
    pos.x = x; pos.y = y;
    if (cursor) cursor.style.transform = 'translate(' + (x - cur.hx) + 'px,' + (y - cur.hy) + 'px)';
  };

  // Cambia el glifo (si hace falta) y re-pinta en la misma posición apuntada.
  const applyGlyph = (kind) => {
    const g = GLYPHS[kind] || GLYPHS.default;
    if (g === cur) return;
    cur = g;
    if (cursor) cursor.innerHTML = wrap(g.svg);
    paint(pos.x, pos.y);
  };

  // Forma que le tocaría al cursor en (x,y): la que la web pinta ahí de verdad (pointer/text),
  // leída del elemento que hay debajo. El cursor falso tiene pointer-events:none, así que
  // elementFromPoint devuelve el elemento real, no el puntero.
  const glyphFor = (x, y) => {
    try {
      const el = document.elementFromPoint(x, y);
      if (!el) return 'default';
      const c = getComputedStyle(el).cursor || '';
      if (c.indexOf('pointer') !== -1) return 'pointer';
      if (c.indexOf('text') !== -1) return 'text'; // 'text' y 'vertical-text'
    } catch (e) { /* página navegando: forma por defecto */ }
    return 'default';
  };

  const smooth = (t) => t * t * (3 - 2 * t);            // easing: acelera y frena
  const bez = (t, a, c, b) => {                          // Bézier cuadrática (1 dimensión)
    const u = 1 - t;
    return u * u * a + 2 * u * t * c + t * t * b;
  };

  // Teletransporte instantáneo (tras navegar, para que el cursor no cruce toda la pantalla).
  let motion = 0;
  window.__placeCursor = (x, y) => {
    ++motion;
    ensure();
    cursor.style.opacity = '1';
    paint(x, y);
    applyGlyph(glyphFor(x, y));
  };

  // Movimiento humano: curva Bézier + duración proporcional a la distancia.
  window.__moveCursor = (x, y, pointing = false) => new Promise((resolve) => {
    const token = ++motion;
    ensure();
    cursor.style.opacity = '1';
    const x0 = pos.x, y0 = pos.y;
    const dx = x - x0, dy = y - y0;
    const dist = Math.hypot(dx, dy);
    const finish = () => { paint(x, y); applyGlyph(glyphFor(x, y)); resolve(); };
    if (dist < 2) { finish(); return; }

    // Punto de control perpendicular al punto medio -> la trayectoria hace curva (no recta).
    const mx = (x0 + x) / 2, my = (y0 + y) / 2;
    const nx = -dy / dist, ny = dx / dist;               // normal a la recta A->B
    const curv = (0.08 + Math.random() * 0.16) * dist * (Math.random() < 0.5 ? -1 : 1);
    const cx = mx + nx * curv, cy = my + ny * curv;

    // Duración según distancia (entre 340 y 650 ms) + un pequeño jitter -> velocidad variable.
    const dur = pointing ? Math.min(320, 160 + dist * .24) : Math.min(650, Math.max(340, dist * 0.85)) + Math.random() * 40;
    const t0 = performance.now();

    const stepFrame = (now) => {
      if (token !== motion) return resolve();
      let t = (now - t0) / dur;
      if (t >= 1) { finish(); return; }
      const e = smooth(t);
      paint(bez(e, x0, cx, x), bez(e, y0, cy, y));
      requestAnimationFrame(stepFrame);
    };
    requestAnimationFrame(stepFrame);
  });

  // Sólo observamos el viewport. La transcripción nunca se envía al sitio.
  window.__visibleReferences = () => {
    const refs = [];
    const selector = 'td,th,[role=cell],[role=gridcell],a,button,label,[role=option],h1,h2,h3,span,strong,dt,dd,li';
    for (const el of document.querySelectorAll(selector)) {
      if (refs.length >= 180) break;
      const rect = el.getBoundingClientRect();
      // Mantener el hotspot dentro del destino sin tapar la palabra.
      const x = rect.left + rect.width * .78, y = rect.top + rect.height * .84;
      if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight ||
          !el.contains(document.elementFromPoint(x,y))) continue;
      const label = el.innerText?.trim() || el.getAttribute('aria-label');
      if (!label || label.length > 64 || label.includes('\n')) continue;
      const row = el.closest('tr,[role=row],li');
      const parent = refs.at(-1);
      if (parent?.label === label && parent.element.contains(el)) refs.pop();
      const heading = Boolean(el.closest('th,[role=columnheader]'));
      refs.push({label, x, y, heading, row:row?.innerText.slice(0,240), element:el});
    }
    return refs.map(({element, ...ref}) => ref);
  };

  // "Tap" al clicar: un pulso de escala rápido para que el clic se perciba en el vídeo. Se llama
  // con el cursor ya parado sobre el objetivo (tras el glide), así que no compite con la animación.
  window.__clickCursor = () => {
    if (!cursor) return;
    const base = 'translate(' + (pos.x - cur.hx) + 'px,' + (pos.y - cur.hy) + 'px)';
    cursor.style.transition = 'transform .09s ease-out';
    cursor.style.transform = base + ' scale(.72)';
    setTimeout(() => {
      cursor.style.transform = base + ' scale(1)';
      setTimeout(() => { cursor.style.transition = ''; }, 110);
    }, 135);
  };

  make();
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', make);
})();
