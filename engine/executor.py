# Actuación: traduce UNA acción del agente (navigate/click/type/select) a Playwright y la ejecuta
# sobre el navegador real, como lo haría una persona (clic robusto por el texto del menú). Es el
# primitivo que usa `LiveBrowser.act` en el agente en vivo.

import contextlib
import json
import re
from urllib.parse import urlparse

from playwright.async_api import TimeoutError as PlaywrightTimeout

from .cursor import glide_to, human_click, place_cursor, resolve_label, resolve_or_reveal
from .perception import content_text, control_state, wait_for_content_change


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
        # Primero coincidencias EXACTAS por label/rol/name/placeholder; las parciales van al final
        # y con label antes que placeholder (si no, "Name" casa con placeholder="name@company.com").
        return [
            page.get_by_label(target, exact=True),
            page.get_by_role("textbox", name=target, exact=True),
            page.get_by_role("searchbox", name=target, exact=True),
            page.get_by_role("combobox", name=target, exact=True),
            page.locator(f'[name="{target}"]'),
            page.get_by_placeholder(target, exact=True),
            page.get_by_label(target, exact=False),
            page.get_by_role("textbox", name=target),
            page.get_by_role("searchbox", name=target),
            page.get_by_role("combobox", name=target),
            page.get_by_role("spinbutton", name=target),
            page.get_by_placeholder(target, exact=False),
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


async def _fill_form(page, entries, state) -> bool:
    """Cada valor conserva su etiqueta aunque la interfaz reordene los campos."""
    if not isinstance(entries, list) or not 1 <= len(entries) <= 10:
        raise ValueError("Provide one to ten visible fields")
    pending = {}
    for entry in entries:
        label, value = entry["field"].strip(), entry["value"]
        if not label or not value or len(value) > 300 or label in pending:
            raise ValueError("Use distinct field labels and short nonempty values")
        pending[label] = value

    expected = pending.copy()
    while pending:
        # Releer después de cada escritura para no usar coordenadas de un DOM anterior.
        visible = []
        for label in pending:
            loc = await _resolve_field(page, label)
            if loc is None:
                raise ValueError(f"Unknown field {label!r}. Recheck remaining fields.")
            box = await loc.bounding_box(timeout=1000)
            if box:
                visible.append((box["y"], box["x"], label, loc))
        if not visible:
            raise ValueError("No visible editable field")
        top = min(item[0] for item in visible)
        _, _, label, field = min(
            (item for item in visible if item[0] < top + 5), key=lambda item: item[1]
        )
        if not await field.evaluate("""el => el.matches('textarea,input') &&
            ['text','email','tel','url','search','number','textarea'].includes(el.type)
            && !el.disabled && !el.readOnly && !el.autocomplete.includes('password')"""):
            raise ValueError("Protected or disabled field")
        value = pending.pop(label)
        if await field.input_value(timeout=1000) == value:
            continue
        await field.scroll_into_view_if_needed(timeout=1500)
        await glide_to(page, field, state)
        await field.click(timeout=1500)
        await field.fill("", timeout=1500)
        if len(value) > 70 or "\n" in value or "\r" in value:
            await field.fill(value, timeout=2000)
        else:
            await field.press_sequentially(value, delay=24, timeout=6000)
        if await field.input_value(timeout=1000) != value:
            raise ValueError(f"Could not verify {label!r}. Recheck the form.")
    for label, value in expected.items():
        loc = await _resolve_field(page, label)
        if loc is None or await loc.input_value(timeout=1000) != value:
            raise ValueError(f"{label!r} changed during entry. Inspect the remaining fields.")
    return True


_MODAL = "dialog[open]:visible,[role=dialog]:visible,[aria-modal=true]:visible,.modal:visible"
_POPUP = (
    "[role=listbox]:visible,[role=menu]:visible,"
    "[aria-haspopup]:not([aria-haspopup=false])[aria-expanded=true]:visible"
)
_CLOSE_NAMES = re.compile(r"^(cancel|close|dismiss|cancelar|cerrar|×|x)$", re.IGNORECASE)


async def _dismiss_blocking_modal(page, state) -> None:
    """Deshacer una capa por vez. Recordar solo métodos verificados en esta sesión."""
    memory = state.setdefault("dismissals", {}) if state is not None else {}
    for _ in range(6):
        modal = page.locator(_MODAL).last
        popup = page.locator(_POPUP).last
        has_modal = await modal.count() > 0
        if await popup.count():
            # No cerrar una lista permanente ni el menú de navegación de la página.
            transient = await popup.evaluate("""el => Boolean(
              el.closest('dialog,[role=dialog],.modal,[aria-modal=true]') ||
              el.matches('[aria-expanded=true]') ||
              document.querySelector('[aria-expanded=true][aria-haspopup]') ||
              (el.matches('[role=listbox]') &&
               ['absolute','fixed'].includes(getComputedStyle(el).position))
            )""")
        else:
            transient = False
        if not transient and not has_modal:
            return

        layer = popup if transient else modal
        handle = await layer.element_handle(timeout=700)
        key = await handle.evaluate("""el => [location.origin, el.tagName,
            el.getAttribute('role'),el.id,el.getAttribute('aria-label'),
            el.querySelector('h1,h2,h3')?.innerText].join('|')""")
        methods = ["toggle", "escape"] if transient else ["close", "escape"]
        if memory.get(key) == methods[-1]:
            methods.reverse()
        try:
            for method in methods:
                if method == "toggle":
                    trigger = page.locator("[aria-expanded=true][aria-haspopup]:visible")
                    if await trigger.count() != 1:
                        continue
                    await human_click(page, trigger, state)
                elif method == "close":
                    close = layer.get_by_role("button", name=_CLOSE_NAMES).filter(visible=True)
                    if not await close.count():
                        continue
                    await human_click(page, close.first, state)
                else:
                    await page.keyboard.press("Escape")
                try:
                    await page.wait_for_function(
                        """el => !el.isConnected || !el.getClientRects().length ||
                        getComputedStyle(el).visibility === 'hidden' ||
                        el.getAttribute('aria-expanded') === 'false'""",
                        arg=handle,
                        timeout=500,
                    )
                except PlaywrightTimeout:
                    continue
                memory[key] = method
                break
            else:
                raise ValueError("Overlay still open. Inspect its safe dismissal controls.")
        finally:
            await handle.dispose()
    raise ValueError("Too many overlays. Stop and inspect the view.")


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

    if action_type == "fill":
        return await _fill_form(page, json.loads(value), state)

    if action_type == "point":
        if not target:
            raise ValueError("Choose a visible element or text to point at")
        # Soporta tanto botones/iconos por nombre accesible (aria-label) como texto visible.
        loc = await resolve_label(page, target)
        if loc is None:
            cand = page.get_by_text(target, exact=False).filter(visible=True).first
            if await cand.count():
                loc = cand
        if loc is None:
            cand = page.locator(f'[aria-label*="{target}" i]:visible').first
            if await cand.count():
                loc = cand
        if loc is None:
            raise ValueError(f"Couldn't find visible element {target!r} to point at")
        await loc.scroll_into_view_if_needed(timeout=1500)
        await glide_to(page, loc, state, point=True)
        return True

    if action_type in ("navigate", "click") and re.search(
        r"\b(delete|send|submit|publish|buy|purchase|pay|save|remove|confirm|logout|sign out|"
        r"eliminar|borrar|enviar|publicar|comprar|pagar|guardar|confirmar|cerrar sesión)\b",
        target,
        re.I,
    ):
        raise ValueError("Unsafe action. Choose a read-only alternative.")

    if action_type == "click":
        # El LLM puede escoger click para una pestaña aunque sea navegación.
        nav = page.locator("nav, [role=navigation], [role=tablist], aside")
        destination = nav.get_by_text(target, exact=True).filter(visible=True)
        if (
            await destination.count()
            and not await page.locator(_MODAL).get_by_text(target, exact=True).count()
        ):
            action_type = "navigate"

    if action_type == "navigate":
        await _dismiss_blocking_modal(page, state)
        loc = await resolve_or_reveal(page, target, state)  # despliega submenús si hace falta
        if loc:
            before = await content_text(page)
            await human_click(page, loc, state)
            # Mismo tope que `click` (`_ESPERA_VISTA`): navegar es la acción más frecuente y un tope
            # corto daba falsos "no cambió" en SPAs normales. Esperar de más no cuesta: vuelve en
            # cuanto detecta el cambio.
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
        if await field.evaluate("e => e.type === 'password' || e.disabled || e.readOnly"):
            raise ValueError("Protected or disabled field")
        await glide_to(page, field, state)
        await field.click(timeout=4000)
        await field.fill("", timeout=2000)
        before = await content_text(page)
        text = str(value)[:300]
        delay = 45 if len(text) <= 80 else 10
        await field.press_sequentially(text, delay=delay, timeout=8000)  # teclea visible
        # Teclear en un buscador filtra la vista: sin esperar se leía la tabla sin filtrar y el
        # agente narraba resultados que no estaban. Tope corto: si el campo no filtra, se agota.
        return await wait_for_content_change(page, before, timeout=_ESPERA_FILTRO)
    if action_type == "select":
        # Una lista personalizada abierta puede vivir en un portal ajeno al formulario.
        triggers = page.locator("[aria-haspopup=listbox][aria-expanded=true]:visible")
        lists = page.locator("[role=listbox]:visible")
        if await triggers.count() == 1 and await lists.count() == 1:
            matches = await triggers.evaluate(
                """(el, label) => {
                const group = el.closest('label,.field,[role=group]') || el.parentElement;
                const names = [el.getAttribute('aria-label'),
                    group.querySelector('label')?.innerText,
                    document.getElementById(el.getAttribute('aria-labelledby'))?.innerText];
                return names.some(n => n && n.trim().toLowerCase() === label.toLowerCase());
            }""",
                target,
            )
            linked = await triggers.get_attribute("aria-controls")
            if matches and (not linked or linked == await lists.get_attribute("id")):
                option = lists.get_by_role("option", name=value, exact=True).filter(visible=True)
                if await option.count() != 1 or not await option.is_enabled():
                    raise ValueError("No unique enabled option. Inspect the available labels.")
                before, controls = await content_text(page), await control_state(page)
                await human_click(page, option, state)
                return await wait_for_content_change(
                    page, before, timeout=_ESPERA_VISTA, controls=controls
                )
        field = await _resolve_field(page, target)
        if field is None:
            raise ValueError(f"couldn't find the field {target!r}")
        await glide_to(page, field, state)
        options = await field.evaluate(
            """(el,v) => Array.from(el.options || []).filter(o =>
            !o.disabled && (o.value === v || o.label.trim() === v)).map(o => o.index)""",
            str(value),
        )
        if len(options) != 1:
            raise ValueError("No unique enabled option. Inspect the available labels.")
        await field.select_option(index=options[0], timeout=1500)
        return await field.evaluate("(el,i) => el.selectedIndex === i", options[0])
    if action_type == "click":
        loc = await resolve_or_reveal(page, target, state)
        if not loc:
            raise ValueError(f"couldn't find the button {target!r}")
        # Espera al cambio con el mismo _ESPERA_VISTA que navigate: sin esto se leía la pantalla
        # anterior y la tool informaba de éxito. Si no cambia nada —desplegar un menú— se agota y
        # devuelve False, que el llamador propaga hasta el LLM.
        before = await content_text(page)
        controls = await control_state(page)
        await human_click(page, loc, state)
        return await wait_for_content_change(page, before, timeout=_ESPERA_VISTA, controls=controls)
    return None
