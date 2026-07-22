# Explorador: dada una URL, RENDERIZA la app con Playwright y la explora NAVEGANDO POR CLIC
# —lee el menú real (que en apps modernas son botones onClick o links, no siempre <a href>),
# clica cada sección y PERCIBE su contenido con la capa de percepción compartida.
#
# La percepción vive en `perception.py` (árbol de accesibilidad, almacén de conocimiento por
# vista, dedup por identidad de vista). Aquí solo está el BUCLE de exploración batch. El mismo
# toolbox alimentará el modo en vivo (pipecat), que percibe con `read_view` sobre demanda.
#
# `explore_on_page` trabaja sobre un navegador YA abierto (lo usa la interfaz web, que necesita
# emitir frames del mismo navegador). `explore_app` abre y cierra su propio navegador (CLI).

import contextlib
import logging
import time

from playwright.async_api import async_playwright

from .cursor import human_click, resolve_or_reveal
from .perception import content_text, read_view, wait_for_content_change

log = logging.getLogger(__name__)


# Renderiza una URL en un navegador ya abierto y espera a que el JS pinte contenido real.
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


# Explora sobre un navegador YA abierto: renderiza el inicio, percibe la home (con su menú) y
# CLICA cada sección del menú (SIN tope) percibiéndola. Deduplica por IDENTIDAD DE VISTA y
# reporta cobertura (secciones visitadas / no capturadas). Un presupuesto de tiempo global
# evita que una app colgada bloquee toda la demo.
async def explore_on_page(page, base_url, deadline_s=150):
    await render_html(page, base_url)
    home = await read_view(page, label="(inicio)", want_nav=True, want_shot=True)

    nav_labels = home.nav
    pages = [home.to_prompt(is_home=True)]
    shots = [home.shot]
    knowledge = {home.signature: home}  # almacén de conocimiento consultable: {identidad: vista}

    visited: list[str] = []  # secciones nuevas capturadas
    redundant: list[str] = []  # se alcanzó pero es una vista YA conocida (p.ej. el propio Home)
    missed: list[str] = []  # no se pudo resolver/clicar (hueco real de cobertura)
    start = time.monotonic()

    for idx, label in enumerate(nav_labels):
        if time.monotonic() - start > deadline_s:
            missed.extend(nav_labels[idx:])
            log.warning("presupuesto de exploración agotado; sin visitar: %s", nav_labels[idx:])
            break

        loc = await resolve_or_reveal(page, label)  # despliega grupos plegables si hace falta
        # Fallback: un clic previo pudo sacarnos de la vista con menú (modal, <a href> real).
        # Volvemos a inicio y reintentamos una vez; así aguanta apps mixtas, no solo sidebars.
        if not loc:
            await render_html(page, base_url)
            loc = await resolve_or_reveal(page, label)
        if not loc:
            missed.append(label)
            log.debug("label %r no encontrado; se omite", label)
            continue

        try:
            before = await content_text(page)
            await human_click(page, loc)  # clic robusto (con plan B por JS)
            changed = await wait_for_content_change(
                page, before
            )  # espera real (devuelve si cambió)
            if not changed:
                log.debug("la vista no cambió tras clicar %r (posible no-navegación)", label)
            view = await read_view(page, label=label, want_shot=True)
        except Exception as e:  # noqa: BLE001
            missed.append(label)
            log.debug("fallo al explorar la sección %r: %s", label, e)
            continue

        sig = view.signature
        if sig in knowledge:  # misma IDENTIDAD de vista (no un dedup pobre por texto)
            redundant.append(label)
            log.debug("sección %r es una vista ya conocida (misma identidad); se omite", label)
            continue
        knowledge[sig] = view
        pages.append(f"SECCIÓN '{label}':\n" + view.to_prompt())
        shots.append(view.shot)
        visited.append(label)

    coverage = {
        "total": len(nav_labels),
        "visited": visited,
        "redundant": redundant,
        "missed": missed,
    }
    log.info(
        "cobertura: %d/%d nuevas; visitadas=%s; redundantes=%s; sin capturar=%s",
        len(visited),
        len(nav_labels),
        visited,
        redundant,
        missed,
    )
    return {
        "pages": pages,
        "nav_labels": nav_labels,
        "shots": shots,
        "knowledge": knowledge,
        "coverage": coverage,
    }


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
