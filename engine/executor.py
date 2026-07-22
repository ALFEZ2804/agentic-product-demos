# Ejecutor: coge el guion del planificador y lo REPRODUCE sobre el navegador real con
# Playwright, como lo haría una persona. Navegación POR CLIC robusto en el texto del menú.
#
# `execute_on_page` ejecuta sobre un navegador YA abierto y emite, por cada paso, la
# narración ANTES y el resultado (ok/fallo) DESPUÉS. `run_demo` es el envoltorio CLI.

import asyncio
import contextlib
import os
from urllib.parse import urlparse

from playwright.async_api import async_playwright

from .cursor import CURSOR_SCRIPT, glide_to, human_click, place_cursor, resolve_or_reveal
from .perception import content_text, wait_for_content_change
from .planner import plan_demo


def _origin(url):
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


# Acciones que REVELAN una vista/efecto: se ejecutan ANTES de narrar, para que la vista ya
# esté en pantalla mientras se habla (más natural). Las demás (type/select) se anuncian antes.
_ACT_FIRST = {"navigate", "click"}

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


# Traduce UNA acción del guion a Playwright. Si no encuentra su objetivo, LANZA un error
# claro (para que el paso salga ✗ con el motivo, en vez de tragárselo en silencio).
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
            # Mismo tope que `click`: navegar es la acción más frecuente de la demo y con 1200 ms
            # una SPA normal daba "no cambió" mientras la vista nueva ya estaba en pantalla. Esperar
            # de más no cuesta: vuelve en cuanto detecta el cambio.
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
        # Espera al cambio, igual que `navigate`: sin esto se leía la pantalla anterior y la tool
        # informaba de éxito. El tope es mayor porque un clic abre vistas pesadas (formularios,
        # editores). Si no cambia nada —desplegar un menú— se agota y devuelve False, que el
        # llamador propaga hasta el LLM.
        before = await content_text(page)
        await human_click(page, loc, state)
        return await wait_for_content_change(page, before, timeout=_ESPERA_VISTA)
    return None


# Ejecuta el guion sobre un navegador YA abierto. Por cada paso: emite la narración,
# hace una pausa para que se lea, ejecuta la acción y emite el resultado (ok/error).
async def execute_on_page(page, plan, origin, emit=None, state=None):
    if state is None:
        state = {"x": None, "y": None}
    results = []
    for i, step in enumerate(plan.get("demo_script", [])):
        action_type = step.get("action_type")
        act_first = action_type in _ACT_FIRST
        narration_msg = {
            "type": "narration",
            "i": i,
            "action": action_type,
            "target": step.get("target"),
            "text": step.get("narration", ""),
        }

        # Anuncio (type/select): se dice la intención ANTES de tocar el dato.
        if emit and not act_first:
            await emit(narration_msg)
            await asyncio.sleep(0.4)

        ok, error = True, None
        try:
            await _apply_action(page, step, origin, state)
        except Exception as e:  # noqa: BLE001
            ok = False
            error = str(e).split("\n")[0]

        # Revelado (navigate/click): la vista YA está en pantalla; se narra encima de ella.
        if emit and act_first:
            await page.wait_for_timeout(250)  # deja asentar el render antes de hablar
            await emit(narration_msg)

        if emit:
            await emit({"type": "step_result", "i": i, "ok": ok, "error": error})
        results.append({"i": i, "step": step, "ok": ok, "error": error})
        await page.wait_for_timeout(400)
    return results


# Envoltorio CLI: abre navegador, explora, planifica, ejecuta y guarda capturas.
async def run_demo(base_url, headless=True, shot_dir=None, on_step=None, storage_state=None):
    origin = _origin(base_url)
    from .explorer import explore_app

    explored = await explore_app(base_url, headless=headless, storage_state=storage_state)
    plan = await plan_demo(explored["pages"], explored.get("shots"))

    if shot_dir:
        os.makedirs(shot_dir, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 800}, storage_state=storage_state
        )
        page = await ctx.new_page()
        await page.add_init_script(CURSOR_SCRIPT)
        await page.goto(base_url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(1200)

        state = {"x": None, "y": None}
        results = []
        for i, step in enumerate(plan.get("demo_script", [])):
            ok, error = True, None
            try:
                await _apply_action(page, step, origin, state)
            except Exception as e:  # noqa: BLE001
                ok = False
                error = str(e).split("\n")[0]
            if shot_dir:
                with contextlib.suppress(Exception):
                    await page.screenshot(path=f"{shot_dir}/step-{i + 1:02d}.png")
            results.append({"i": i, "step": step, "ok": ok, "error": error})
            if on_step:
                on_step({"i": i, "step": step, "ok": ok, "error": error})
            await page.wait_for_timeout(700)

        await browser.close()
    return {"plan": plan, "results": results}


# Ejecución directa para depurar:  HEADLESS=false python -m engine.executor <url>
if __name__ == "__main__":
    import sys

    from dotenv import load_dotenv

    load_dotenv()

    url = sys.argv[1] if len(sys.argv) > 1 else "https://mautic-demo-cbdg.onrender.com"
    is_headless = os.environ.get("HEADLESS", "true").lower() != "false"
    auth = "auth_state.json" if os.path.exists("auth_state.json") else None
    asyncio.run(run_demo(url, headless=is_headless, shot_dir="shots", storage_state=auth))
