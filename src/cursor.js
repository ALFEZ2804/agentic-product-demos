// Cursor visible para la demo. Playwright actúa "por arte de magia" (clica sin mover un
// puntero), lo cual queda fatal. Aquí inyectamos un cursor pintado en la página y lo
// deslizamos hasta cada elemento antes de actuar — la idea del human.js de karumi,
// adaptada para inyectarse vía Playwright.

// Script inyectado en CADA carga de página (page.addInitScript). Pinta el cursor (oculto
// al principio) y expone dos funciones:
//   __moveCursor(x,y)  -> se desliza suavemente (para acciones).
//   __placeCursor(x,y) -> aparece al instante en una posición (para no "saltar" tras navegar).
export const CURSOR_SCRIPT = `
(() => {
  if (window.__cursorReady) return;
  window.__cursorReady = true;
  const SLIDE = 'transform .6s cubic-bezier(.4,.1,.2,1), opacity .2s';
  const make = () => {
    if (!document.body || document.getElementById('__demo_cursor')) return;
    const c = document.createElement('div');
    c.id = '__demo_cursor';
    c.innerHTML = '<svg width="24" height="24" viewBox="0 0 24 24"><path d="M4 2 L4 20 L9 15 L12 22 L15 21 L12 14 L19 14 Z" fill="#fff" stroke="#1a1a1a" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;opacity:0;' +
      'transition:' + SLIDE + ';transform:translate(60px,60px);filter:drop-shadow(0 1px 2px rgba(0,0,0,.5));';
    document.body.appendChild(c);
  };
  const el = () => { make(); return document.getElementById('__demo_cursor'); };
  window.__moveCursor = (x, y) => {
    const c = el(); if (!c) return;
    c.style.transition = SLIDE; c.style.opacity = '1';
    c.style.transform = 'translate(' + x + 'px,' + y + 'px)';
  };
  window.__placeCursor = (x, y) => {
    const c = el(); if (!c) return;
    c.style.transition = 'none'; c.style.opacity = '1';
    c.style.transform = 'translate(' + x + 'px,' + y + 'px)';
    void c.offsetWidth;          // fuerza el repintado antes de reactivar la transición
    c.style.transition = SLIDE;
  };
  if (document.readyState !== 'loading') make();
  else document.addEventListener('DOMContentLoaded', make);
})();
`;

// Desliza el cursor hasta el centro de un elemento, recordando dónde quedó (state).
export async function glideTo(page, locator, state) {
  try {
    const box = await locator.boundingBox();
    if (!box) return;
    const x = box.x + box.width / 2, y = box.y + box.height / 2;
    await page.evaluate(([x, y]) => window.__moveCursor && window.__moveCursor(x, y), [x, y]);
    if (state) { state.x = x; state.y = y; }
    await page.waitForTimeout(650); // espera a que termine la transición (.6s)
  } catch { /* la página puede estar navegando: ignoramos */ }
}

// Recoloca el cursor (al instante) donde estaba antes de navegar, para que no "salte".
export async function placeCursor(page, state) {
  if (!state || state.x == null) return;
  try {
    await page.evaluate(([x, y]) => window.__placeCursor && window.__placeCursor(x, y), [state.x, state.y]);
  } catch { /* ignoramos */ }
}
