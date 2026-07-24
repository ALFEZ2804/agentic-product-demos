# Renderizado de una URL en un navegador Playwright ya abierto: navega y espera a que el JS pinte
# contenido real antes de percibir. Lo usa `LiveBrowser.open` en el agente en vivo.

import contextlib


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
