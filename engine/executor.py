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
from .planner import plan_demo


def _origin(url):
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


# Traduce UNA acción del guion a Playwright. Si no encuentra su objetivo, LANZA un error
# claro (para que el paso salga ✗ con el motivo, en vez de tragárselo en silencio).
async def _apply_action(page, step, origin, state):
    action_type = step.get("action_type")
    target = step.get("target") or ""
    value = step.get("value") or ""

    if action_type == "navigate":
        loc = await resolve_or_reveal(page, target, state)  # despliega submenús si hace falta
        if loc:
            await human_click(page, loc, state)   # clic robusto (visible + plan B por JS)
            await page.wait_for_timeout(1200)      # deja que la vista se pinte
            await place_cursor(page, state)
        elif target.startswith("/") or target.startswith("http"):
            dest = target if target.startswith("http") else origin + target
            await page.goto(dest, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(800)
            await place_cursor(page, state)
        else:
            raise ValueError(f"couldn't find the menu item {target!r}")
        return

    if not target:
        return

    if action_type == "type":
        field = page.locator(f'[name="{target}"]').first
        if not await field.count():
            raise ValueError(f"couldn't find the field {target!r}")
        if not await field.is_visible():
            raise ValueError(f"the field {target!r} is not visible")
        await glide_to(page, field, state)
        await field.click(timeout=4000)
        await field.fill("")
        await field.press_sequentially(str(value), delay=45)  # teclea visible
    elif action_type == "select":
        field = page.locator(f'[name="{target}"]').first
        if not await field.count():
            raise ValueError(f"couldn't find the field {target!r}")
        try:
            await field.select_option(value=str(value))
        except Exception:
            await field.select_option(label=str(value))
    elif action_type == "click":
        loc = await resolve_or_reveal(page, target, state)
        if not loc:
            raise ValueError(f"couldn't find the button {target!r}")
        await human_click(page, loc, state)


# Ejecuta el guion sobre un navegador YA abierto. Por cada paso: emite la narración,
# hace una pausa para que se lea, ejecuta la acción y emite el resultado (ok/error).
async def execute_on_page(page, plan, origin, emit=None, state=None):
    if state is None:
        state = {"x": None, "y": None}
    results = []
    for i, step in enumerate(plan.get("demo_script", [])):
        if emit:
            await emit({
                "type": "narration",
                "i": i,
                "action": step.get("action_type"),
                "target": step.get("target"),
                "text": step.get("narration", ""),
            })
            await asyncio.sleep(0.6)  # deja leer lo que va a hacer antes de hacerlo
        ok, error = True, None
        try:
            await _apply_action(page, step, origin, state)
        except Exception as e:  # noqa: BLE001
            ok = False
            error = str(e).split("\n")[0]
        if emit:
            await emit({"type": "step_result", "i": i, "ok": ok, "error": error})
        results.append({"i": i, "step": step, "ok": ok, "error": error})
        await page.wait_for_timeout(600)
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
