# Cursor visible + resolución de elementos por texto/rol. Playwright actúa "por arte de
# magia" (clica sin mover un puntero); aquí inyectamos un cursor pintado y lo deslizamos.
# Además `resolve_label` localiza un elemento clicable por su texto visible (para navegar
# por clic en apps modernas, donde la navegación NO son enlaces sino botones onClick).

# Script inyectado en CADA carga de página (page.add_init_script).
CURSOR_SCRIPT = r"""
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
    void c.offsetWidth;
    c.style.transition = SLIDE;
  };
  if (document.readyState !== 'loading') make();
  else document.addEventListener('DOMContentLoaded', make);
})();
"""


# Localiza un elemento clicable por su TEXTO visible, probando primero por rol accesible
# (link/button/menuitem/tab) y cayendo a texto exacto. Devuelve un locator o None.
async def resolve_label(page, label):
    getters = [
        lambda: page.get_by_role("link", name=label, exact=True),
        lambda: page.get_by_role("button", name=label, exact=True),
        lambda: page.get_by_role("menuitem", name=label, exact=True),
        lambda: page.get_by_role("tab", name=label, exact=True),
        lambda: page.get_by_text(label, exact=True),
    ]
    for get in getters:
        try:
            loc = get().first
            if await loc.count():
                return loc
        except Exception:
            pass
    return None


# Desliza el cursor hasta el centro de un elemento, recordando dónde quedó (state).
async def glide_to(page, locator, state):
    try:
        box = await locator.bounding_box()
        if not box:
            return
        x = box["x"] + box["width"] / 2
        y = box["y"] + box["height"] / 2
        await page.evaluate(
            "([x, y]) => window.__moveCursor && window.__moveCursor(x, y)", [x, y]
        )
        if state is not None:
            state["x"], state["y"] = x, y
        await page.wait_for_timeout(650)  # espera a que termine la transición (.6s)
    except Exception:
        pass


# Recoloca el cursor (al instante) donde estaba antes de navegar, para que no "salte".
async def place_cursor(page, state):
    if not state or state.get("x") is None:
        return
    try:
        await page.evaluate(
            "([x, y]) => window.__placeCursor && window.__placeCursor(x, y)",
            [state["x"], state["y"]],
        )
    except Exception:
        pass
