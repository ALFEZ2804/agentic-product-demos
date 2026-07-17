# Explorador: dada una URL, RENDERIZA la app con Playwright y la explora NAVEGANDO POR
# CLIC — lee los elementos de navegación reales (que en apps modernas son botones onClick,
# no <a href>), hace clic en cada sección y serializa su contenido. Devuelve las vistas
# listas para el planificador.
#
# Por qué así: metric-master-suite (y las SPA en general) no exponen rutas por enlaces;
# la navegación es estado de React. "Descubrir rutas por href" no encuentra nada. Aquí
# imitamos a una persona: leemos el menú y clicamos.

import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

from .cursor import resolve_label

_WS = re.compile(r"\s+")


def _clean(text):
    return _WS.sub(" ", text or "").strip()


# Renderiza una URL en un navegador ya abierto y devuelve el HTML tras ejecutar el JS.
# Espera a que el contenedor raíz tenga texto (la SPA ya se pintó) + un margen.
async def render_html(page, url, settle_ms=1200):
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        await page.wait_for_function(
            "() => { const el = document.querySelector('#root') || document.querySelector('#app')"
            " || document.querySelector('#__next') || document.body;"
            " return !!(el && el.innerText && el.innerText.trim().length > 0); }",
            timeout=8000,
        )
    except Exception:
        pass
    await page.wait_for_timeout(settle_ms)
    return await page.content()


# JS que devuelve los textos de los elementos clicables de navegación (menú/sidebar).
_NAV_JS = r"""
() => {
  const scopes = [...document.querySelectorAll('nav, aside, [role=navigation]')];
  const roots = scopes.length ? scopes : [document.body];
  const seen = new Set();
  const out = [];
  for (const s of roots) {
    for (const el of s.querySelectorAll('a, button, [role=button], [role=menuitem], [role=tab], [role=link]')) {
      const t = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
      if (t && t.length <= 30 && !seen.has(t)) { seen.add(t); out.push(t); }
    }
  }
  return out.slice(0, 12);
}
"""


async def _discover_nav_labels(page):
    try:
        return await page.evaluate(_NAV_JS)
    except Exception:
        return []


# Serializa una página a una vista de texto compacta: título, botones/acciones,
# campos de formulario (con el value real de los selects) y columnas de tabla.
def serialize(html):
    soup = BeautifulSoup(html, "html.parser")
    out = []

    h1 = soup.find("h1")
    title = _clean(h1.get_text() if h1 else (soup.title.get_text() if soup.title else ""))
    if title:
        out.append("TÍTULO: " + title)

    btns = []
    for b in soup.select("a.btn, button, [role=button]"):
        t = _clean(b.get_text())
        if t and len(t) <= 40:
            btns.append(t)
    if btns:
        uniq = list(dict.fromkeys(btns))[:20]  # dedupe preservando orden
        out.append("BOTONES/ACCIONES: " + " | ".join(uniq))

    fields = []
    for el in soup.select("input[name], select[name], textarea[name]"):
        name = el.get("name")
        el_type = el.get("type") or el.name
        if not name or el_type == "hidden":
            continue
        el_id = el.get("id")
        label = ""
        if el_id:
            lab = soup.select_one(f'label[for="{el_id}"]')
            label = _clean(lab.get_text()) if lab else ""
        if not label:
            label = el.get("placeholder") or ""
        opts = ""
        if el.name == "select":
            options = []
            for o in el.find_all("option"):
                txt = _clean(o.get_text())
                val = o.get("value") or ""
                if txt:
                    options.append(f"{txt} (value={val})")
            opts = " opciones=[" + ", ".join(options[:6]) + "]"
        fields.append(f"{label or '(sin etiqueta)'} [name={name}, tipo={el_type}]{opts}")
    if fields:
        out.append("CAMPOS DE FORMULARIO:\n" + "\n".join(fields[:35]))

    cols = [_clean(th.get_text()) for th in soup.select("table thead th")]
    cols = [c for c in cols if c]
    if cols:
        out.append("COLUMNAS DE TABLA: " + " | ".join(cols[:12]))

    return "\n\n".join(out)


# Explora una app: renderiza el inicio, descubre el menú, y CLICA cada sección para
# serializar su contenido. Un solo navegador vivo, como haría una persona.
async def explore_app(base_url, headless=True, storage_state=None):
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 800}, storage_state=storage_state
        )
        page = await ctx.new_page()
        try:
            home_html = await render_html(page, base_url)
            base = page.url
            nav_labels = await _discover_nav_labels(page)

            pages = [
                f"PÁGINA DE INICIO ({urlparse(base).path})\n"
                "ELEMENTOS DE NAVEGACIÓN (clicables; usa EXACTAMENTE estos textos como target de 'navigate'):\n"
                + ("\n".join(f"- {label}" for label in nav_labels) or "(ninguno detectado)")
                + "\n\n"
                + serialize(home_html)
            ]

            # Clica cada sección para que Claude vea su contenido real.
            for label in nav_labels[:6]:
                loc = await resolve_label(page, label)
                if not loc:
                    continue
                try:
                    await loc.click(timeout=8000)
                    await page.wait_for_timeout(1500)  # deja que la SPA pinte la vista
                    html = await page.content()
                    pages.append(f"SECCIÓN '{label}':\n" + serialize(html))
                except Exception:
                    pass  # sección no clicable/estable: la omitimos

            return {"pages": pages, "nav_labels": nav_labels}
        finally:
            await browser.close()
