# Actuación: traduce UNA acción del agente (navigate/click/type/select) a Playwright y la ejecuta
# sobre el navegador real, como lo haría una persona (clic robusto por el texto del menú). Es el
# primitivo que usa `LiveBrowser.act` en el agente en vivo.

import contextlib
from urllib.parse import urlparse

from .cursor import glide_to, human_click, place_cursor, resolve_or_reveal
from .perception import content_text, wait_for_content_change


def _origin(url):
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


# Cuánto se espera a que la vista responda a una acción. Único para navigate y click: tenerlos
# distintos hacía que la misma SPA se considerara "cambiada" al clicar y "sin cambiar" al navegar.
# Teclear usa un tope menor porque solo filtra la vista, no la sustituye.
_ESPERA_VISTA = 2500
_ESPERA_FILTRO = 1500


# Resuelve un campo (input/textarea/select) por VARIAS vías, no solo por `name`: las SPA de
# React a menudo no ponen `name` y el campo se identifica por placeholder, aria-label o su
# <label> asociado. Reintenta un par de veces por si la vista aún se está pintando. Devuelve
# un Locator visible o None.
async def _resolve_field(page, target):
    def _strategies():
        return [
            page.locator(f'[name="{target}"]'),
            page.get_by_placeholder(target, exact=False),
            page.get_by_label(target, exact=False),
            page.get_by_role("textbox", name=target),
            page.get_by_role("searchbox", name=target),
            page.get_by_role("combobox", name=target),
            page.get_by_role("spinbutton", name=target),
            page.locator(f'[aria-label*="{target}" i]'),
            page.locator(f'[placeholder*="{target}" i]'),
        ]

    for attempt in range(3):
        for loc in _strategies():
            with contextlib.suppress(Exception):
                first = loc.first
                if await first.count() and await first.is_visible():
                    return first
        if attempt < 2:
            await page.wait_for_timeout(500)  # margen para renders tardíos de la SPA
    return None


# Traduce UNA acción (la que el LLM decide en el turno) a Playwright. Si no encuentra su objetivo,
# LANZA un error claro con el motivo, en vez de tragárselo en silencio.
#
# DEVUELVE si la vista cambió tras la acción: True/False/None (no se pudo determinar). El
# llamador lo necesita para no afirmar al LLM que una acción surtió efecto cuando lo que va a
# leer es todavía la pantalla anterior.
async def _apply_action(page, step, origin, state) -> bool | None:
    action_type = step.get("action_type")
    target = step.get("target") or ""
    value = step.get("value") or ""

    if action_type == "navigate":
        loc = await resolve_or_reveal(page, target, state)  # despliega submenús si hace falta
        if loc:
            before = await content_text(page)
            await human_click(page, loc, state)  # clic robusto (visible + plan B por JS)
            # Mismo tope que `click` (`_ESPERA_VISTA`): navegar es la acción más frecuente y un tope
            # corto daba falsos "no cambió" en SPAs normales. Esperar de más no cuesta: vuelve en
            # cuanto detecta el cambio.
            changed = await wait_for_content_change(page, before, timeout=_ESPERA_VISTA)
            await place_cursor(page, state)
            return changed
        if target.startswith("/") or target.startswith("http"):
            dest = target if target.startswith("http") else origin + target
            before = await content_text(page)
            await page.goto(dest, wait_until="domcontentloaded", timeout=60000)
            changed = await wait_for_content_change(page, before, timeout=_ESPERA_VISTA)
            await place_cursor(page, state)
            return changed
        raise ValueError(f"couldn't find the menu item {target!r}")

    # Sin objetivo no se ha hecho nada: devolver None hacía que la tool contestara "Clicked ''.
    # Now: <la misma pantalla>" y el agente narrara una transición que no ocurrió.
    if not target:
        raise ValueError(f"no target given for the {action_type!r} action")

    if action_type == "type":
        field = await _resolve_field(page, target)
        if field is None:
            raise ValueError(f"couldn't find the field {target!r}")
        await glide_to(page, field, state)
        await field.click(timeout=4000)
        await field.fill("")
        before = await content_text(page)
        await field.press_sequentially(str(value), delay=45)  # teclea visible
        # Teclear en un buscador filtra la vista: sin esperar se leía la tabla sin filtrar y el
        # agente narraba resultados que no estaban. Tope corto: si el campo no filtra, se agota.
        return await wait_for_content_change(page, before, timeout=_ESPERA_FILTRO)
    if action_type == "select":
        field = await _resolve_field(page, target)
        if field is None:
            raise ValueError(f"couldn't find the field {target!r}")
        try:
            await field.select_option(value=str(value))
        except Exception:
            await field.select_option(label=str(value))
        return None
    if action_type == "click":
        loc = await resolve_or_reveal(page, target, state)
        if not loc:
            raise ValueError(f"couldn't find the button {target!r}")
        # Espera al cambio con el mismo _ESPERA_VISTA que navigate: sin esto se leía la pantalla
        # anterior y la tool informaba de éxito. Si no cambia nada —desplegar un menú— se agota y
        # devuelve False, que el llamador propaga hasta el LLM.
        before = await content_text(page)
        await human_click(page, loc, state)
        return await wait_for_content_change(page, before, timeout=_ESPERA_VISTA)
    return None
