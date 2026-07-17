# Ejecutor: coge el guion del planificador y lo REPRODUCE sobre el navegador real con
# Playwright, como lo haría una persona — clics reales, cursor visible. La navegación es
# POR CLIC en el texto del menú (no por URL).
#
# `execute_on_page` ejecuta sobre un navegador YA abierto y emite la narración de cada
# paso (lo usa la interfaz web). `run_demo` es el envoltorio CLI (abre navegador + capturas).

import asyncio
import os
from urllib.parse import urlparse

from playwright.async_api import async_playwright

from .explorer import explore_on_page
from .planner import plan_demo
from .cursor import CURSOR_SCRIPT, glide_to, place_cursor, resolve_label


def _origin(url):
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


# Traduce una acción del guion a operaciones de Playwright sobre la página.
async def _apply_action(page, step, origin, state):
    action_type = step.get("action_type")
    target = step.get("target") or ""
    value = step.get("value") or ""

    if action_type == "navigate":
        loc = await resolve_label(page, target)
        if loc:
            try:
                await loc.scroll_into_view_if_needed()
            except Exception:
                pass
            await glide_to(page, loc, state)
            try:
                await loc.click(timeout=8000)
            except Exception:
                pass
            await page.wait_for_timeout(2000)
            await place_cursor(page, state)
        elif target.startswith("/") or target.startswith("http"):
            dest = target if target.startswith("http") else origin + target
            await page.goto(dest, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(800)
            await place_cursor(page, state)
        return

    if not target:
        return

    field = page.locator(f'[name="{target}"]').first
    if action_type == "type":
        try:
            await field.scroll_into_view_if_needed()
        except Exception:
            pass
        await glide_to(page, field, state)
        await field.click(timeout=8000)
        await field.fill("")
        await field.press_sequentially(str(value), delay=60)
    elif action_type == "select":
        try:
            await field.select_option(value=str(value))
        except Exception:
            await field.select_option(label=str(value))
    elif action_type == "click":
        loc = await resolve_label(page, target)
        if not loc:
            return
        try:
            await loc.scroll_into_view_if_needed()
        except Exception:
            pass
        await glide_to(page, loc, state)
        await loc.click(timeout=8000)


# Ejecuta el guion sobre un navegador YA abierto. `emit` (async) recibe la narración de
# cada paso ANTES de ejecutarlo (para que la UI la muestre a la vez que la acción).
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
        ok, error = True, None
        try:
            await _apply_action(page, step, origin, state)
        except Exception as e:
            ok = False
            error = str(e).split("\n")[0]
        results.append({"i": i, "step": step, "ok": ok, "error": error})
        await page.wait_for_timeout(1000)
    return results


# Envoltorio CLI: abre navegador, explora, planifica, ejecuta y guarda capturas.
async def run_demo(base_url, headless=True, shot_dir=None, on_step=None, storage_state=None):
    origin = _origin(base_url)
    explored = await explore_app_wrapper(base_url, headless, storage_state)
    plan = await plan_demo(explored["pages"])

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
            except Exception as e:
                ok = False
                error = str(e).split("\n")[0]
            if shot_dir:
                try:
                    await page.screenshot(path=f"{shot_dir}/step-{i + 1:02d}.png")
                except Exception:
                    pass
            results.append({"i": i, "step": step, "ok": ok, "error": error})
            if on_step:
                on_step({"i": i, "step": step, "ok": ok, "error": error})
            await page.wait_for_timeout(1000)

        await browser.close()
    return {"plan": plan, "results": results}


async def explore_app_wrapper(base_url, headless, storage_state):
    from .explorer import explore_app
    return await explore_app(base_url, headless=headless, storage_state=storage_state)


# Ejecución directa para depurar:  HEADLESS=false python -m engine.executor <url>
if __name__ == "__main__":
    import sys

    from dotenv import load_dotenv

    load_dotenv()  # carga ANTHROPIC_API_KEY desde .env

    url = sys.argv[1] if len(sys.argv) > 1 else "https://mautic-demo-cbdg.onrender.com"
    is_headless = os.environ.get("HEADLESS", "true").lower() != "false"
    auth = "auth_state.json" if os.path.exists("auth_state.json") else None
    asyncio.run(run_demo(url, headless=is_headless, shot_dir="shots", storage_state=auth))
