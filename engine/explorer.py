# Explorador: dada una URL, RENDERIZA la app con Playwright y la explora NAVEGANDO POR
# CLIC — lee los elementos de navegación reales (que en apps modernas son botones onClick,
# no <a href>), hace clic en cada sección y serializa su contenido.
#
# `explore_on_page` trabaja sobre un navegador YA abierto (lo usa la interfaz web, que
# necesita ir emitiendo frames del mismo navegador). `explore_app` es el envoltorio que
# abre y cierra su propio navegador (uso por CLI / pruebas).

import base64
import contextlib
import hashlib
import logging
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

from .cursor import human_click, resolve_or_reveal

log = logging.getLogger(__name__)

_WS = re.compile(r"\s+")

# Selector de la región de contenido principal (lo que cambia entre secciones).
_MAIN_SELECTOR = "main, [role=main], #content, .content"
# "Chrome" que se repite en todas las secciones de una SPA y hay que descontar.
_CHROME_SELECTOR = "nav, aside, [role=navigation], header, footer"


def _clean(text):
    return _WS.sub(" ", text or "").strip()


def _hash(text):
    return hashlib.md5((text or "").encode("utf-8", "ignore")).hexdigest()


# Captura la vista actual como JPEG en base64 (para dársela a Claude como contexto visual).
async def _shot(page):
    try:
        buf = await page.screenshot(type="jpeg", quality=55)
        return base64.b64encode(buf).decode()
    except Exception:
        return None


# Renderiza una URL en un navegador ya abierto y devuelve el HTML tras ejecutar el JS.
async def render_html(page, url, settle_ms=1200):
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)
    with contextlib.suppress(Exception):
        await page.wait_for_function(
            "() => { const el = document.querySelector('#root') || document.querySelector('#app')"
            " || document.querySelector('#__next') || document.body;"
            " return !!(el && el.innerText && el.innerText.trim().length > 0); }",
            timeout=8000,
        )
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

# JS que devuelve el texto visible de la región de contenido principal.
_MAIN_TEXT_JS = r"""
() => {
  const el = document.querySelector('main, [role=main], #content, .content') || document.body;
  return (el.innerText || '').replace(/\s+/g, ' ').trim();
}
"""


async def _discover_nav_labels(page):
    try:
        return await page.evaluate(_NAV_JS)
    except Exception as e:
        log.debug("no se pudo descubrir la navegación: %s", e)
        return []


async def _main_text(page):
    try:
        return await page.evaluate(_MAIN_TEXT_JS)
    except Exception:
        return ""


# Tras un clic, espera a que el texto de la región principal cambie (SPA pintando la
# vista nueva) en vez de confiar en un tiempo fijo. Nunca lanza.
async def _wait_for_content_change(page, before, timeout=4000):  # noqa: ASYNC109  timeout de Playwright
    # Si salta la excepción puede ser una sección que reutiliza el mismo texto, o una
    # espera agotada; seguimos igualmente y serializamos lo que haya.
    with contextlib.suppress(Exception):
        await page.wait_for_function(
            "(prev) => {"
            " const el = document.querySelector('main, [role=main], #content, .content') || document.body;"
            " const t = (el.innerText || '').replace(/\\s+/g, ' ').trim();"
            " return t.length > 0 && t !== prev;"
            " }",
            arg=before,
            timeout=timeout,
        )
    await page.wait_for_timeout(250)  # pequeño margen para renders tardíos


# Serializa una página a una vista de texto compacta: título, botones/acciones,
# campos de formulario (con el value real de los selects) y columnas de tabla.
# Acota la lectura a la región de contenido y descuenta el "chrome" repetido.
def serialize(html):
    soup = BeautifulSoup(html, "html.parser")

    # Fuera el chrome que se repite en cada sección (menú lateral, cabecera, pie...).
    for chrome in soup.select(_CHROME_SELECTOR):
        chrome.decompose()

    # Trabaja sobre la región de contenido; si no existe, sobre el body ya limpio.
    scope = soup.select_one(_MAIN_SELECTOR) or soup.body or soup

    out = []

    h1 = scope.find("h1")
    title = _clean(h1.get_text() if h1 else (soup.title.get_text() if soup.title else ""))
    if title:
        out.append("TÍTULO: " + title)

    btns = []
    for b in scope.select("a.btn, button, [role=button]"):
        t = _clean(b.get_text())
        if t and len(t) <= 40:
            btns.append(t)
    if btns:
        uniq = list(dict.fromkeys(btns))[:20]
        out.append("BOTONES/ACCIONES: " + " | ".join(uniq))

    fields = []
    for el in scope.select("input[name], select[name], textarea[name]"):
        name = el.get("name")
        el_type = el.get("type") or el.name
        if not name or el_type == "hidden":
            continue
        el_id = el.get("id")
        label = ""
        if el_id:
            lab = scope.select_one(f'label[for="{el_id}"]')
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

    cols = [_clean(th.get_text()) for th in scope.select("table thead th")]
    cols = [c for c in cols if c]
    if cols:
        out.append("COLUMNAS DE TABLA: " + " | ".join(cols[:12]))

    return "\n\n".join(out)


# Explora sobre un navegador YA abierto: renderiza el inicio, descubre el menú y CLICA
# cada sección para serializar su contenido. Devuelve las vistas + el menú detectado.
async def explore_on_page(page, base_url):
    home_html = await render_html(page, base_url)
    base = page.url
    nav_labels = await _discover_nav_labels(page)

    home_serialized = serialize(home_html)
    home_view = (
        f"PÁGINA DE INICIO ({urlparse(base).path})\n"
        "ELEMENTOS DE NAVEGACIÓN (clicables; usa EXACTAMENTE estos textos como target de 'navigate'):\n"
        + ("\n".join(f"- {label}" for label in nav_labels) or "(ninguno detectado)")
        + "\n\n"
        + home_serialized
    )

    pages = [home_view]
    shots = [await _shot(page)]  # captura del inicio (la página está en la home)
    seen_hashes = {_hash(home_serialized)}  # evita secciones duplicadas del inicio

    for label in nav_labels[:6]:
        loc = await resolve_or_reveal(page, label)  # despliega grupos plegables si hace falta

        # Fallback: si el label no aparece puede que un clic previo nos sacara de la
        # vista con menú (asistente, modal, <a href> real). Volvemos a inicio y
        # reintentamos una vez; así aguanta apps mixtas, no solo sidebars persistentes.
        if not loc:
            log.debug("label %r no encontrado; re-render de inicio y reintento", label)
            await render_html(page, base_url)
            loc = await resolve_or_reveal(page, label)
        if not loc:
            log.debug("label %r sigue sin encontrarse; se omite", label)
            continue

        try:
            before = await _main_text(page)
            await human_click(page, loc)                  # clic robusto (con plan B por JS)
            await _wait_for_content_change(page, before)  # espera a que la SPA pinte
            html = await page.content()
        except Exception as e:
            log.debug("fallo al explorar la sección %r: %s", label, e)
            continue

        view = serialize(html)
        h = _hash(view)
        if not view or h in seen_hashes:
            log.debug("sección %r vacía o duplicada; se omite", label)
            continue
        seen_hashes.add(h)
        pages.append(f"SECCIÓN '{label}':\n" + view)
        shots.append(await _shot(page))  # captura de la sección (para contexto visual)

    return {"pages": pages, "nav_labels": nav_labels, "shots": shots}


# Envoltorio: abre su propio navegador, explora y lo cierra (CLI / pruebas).
async def explore_app(base_url, headless=True, storage_state=None):
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 800}, storage_state=storage_state
        )
        page = await ctx.new_page()
        try:
            return await explore_on_page(page, base_url)
        finally:
            await browser.close()
