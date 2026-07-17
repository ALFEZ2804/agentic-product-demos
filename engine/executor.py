# Ejecutor: coge el guion del planificador y lo REPRODUCE sobre el navegador real con
# Playwright, como lo haría una persona — clics reales, cursor visible. La navegación es
# POR CLIC en el texto del menú (no por URL), acorde a apps modernas.

import asyncio
import os
from urllib.parse import urlparse

from playwright.async_api import async_playwright

from .explorer import explore_app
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
        # Navegación por clic: localiza el elemento de menú por su texto y clícalo.
        loc = await resolve_label(page, target)
        if loc:
            try:
                await loc.scroll_into_view_if_needed()
            except Exception:
                pass
            await glide_to(page, loc, state)          # el ratón viaja hasta el menú
            try:
                await loc.click(timeout=8000)
            except Exception:
                pass
            await page.wait_for_timeout(2000)         # deja que la vista se pinte
            await place_cursor(page, state)
        elif target.startswith("/") or target.startswith("http"):
            # Respaldo por si el plan trae una ruta (apps con URLs reales).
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
        await field.press_sequentially(str(value), delay=60)  # teclea visible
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


# Ejecuta la demo completa sobre base_url. Devuelve el plan y el resultado por paso.
async def run_demo(base_url, headless=True, shot_dir=None, on_step=None, storage_state=None):
    origin = _origin(base_url)

    # 1. Reutiliza el Paso 1: explorar (por clic) y generar el guion.
    explored = await explore_app(base_url, headless=headless, storage_state=storage_state)
    plan = await plan_demo(explored["pages"])

    # 2. Lanza el navegador y ejecuta el guion paso a paso.
    if shot_dir:
        os.makedirs(shot_dir, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 800}, storage_state=storage_state
        )
        page = await ctx.new_page()
        await page.add_init_script(CURSOR_SCRIPT)  # repinta el cursor en cada carga
        await page.goto(base_url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(1200)

        state = {"x": None, "y": None}  # última posición del cursor (para que no salte)
        results = []
        for i, step in enumerate(plan["demo_script"]):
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
            await page.wait_for_timeout(1000)  # pausa entre pasos para que se vea

        await browser.close()
    return {"plan": plan, "results": results}


# Ejecución directa para depurar:  HEADLESS=false python -m engine.executor <url>
if __name__ == "__main__":
    import sys

    from dotenv import load_dotenv

    load_dotenv()  # carga ANTHROPIC_API_KEY desde .env

    url = sys.argv[1] if len(sys.argv) > 1 else "https://mautic-demo-cbdg.onrender.com"
    is_headless = os.environ.get("HEADLESS", "true").lower() != "false"
    auth = "auth_state.json" if os.path.exists("auth_state.json") else None
    asyncio.run(run_demo(url, headless=is_headless, shot_dir="shots", storage_state=auth))
