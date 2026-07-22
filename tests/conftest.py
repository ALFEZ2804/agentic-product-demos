# Fixtures comunes. Los tests de percepción usan un navegador real pero NUNCA red: las páginas se
# sirven con `set_content`, así que son deterministas y funcionan offline.

import pytest
import pytest_asyncio
from playwright.async_api import async_playwright


@pytest.fixture(autouse=True)
def _entorno_limpio(monkeypatch):
    """Ni el `.env` del repo ni el entorno del deploy deciden qué hacen los tests.

    Importar `live.bot` ejecuta `load_dotenv()`, así que sin esto las credenciales reales entran
    en el entorno del proceso de pytest y el resultado depende de la máquina.
    """
    for var in ("LIVE_TARGET_URL", "TARGET_EMAIL", "TARGET_PASSWORD", "AUTH_STATE_B64"):
        monkeypatch.delenv(var, raising=False)


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def browser():
    # Un solo Chromium para toda la sesión: arrancarlo por test multiplica el tiempo por 30.
    async with async_playwright() as pw:
        navegador = await pw.chromium.launch(headless=True)
        yield navegador
        await navegador.close()


@pytest_asyncio.fixture(loop_scope="session")
async def page(browser):
    contexto = await browser.new_context()
    pagina = await contexto.new_page()
    yield pagina
    await contexto.close()


@pytest_asyncio.fixture(loop_scope="session")
async def html(page):
    """Sirve un fragmento HTML y devuelve la página lista para percibir."""

    async def _cargar(fragmento: str):
        await page.set_content(f"<!doctype html><html><body>{fragmento}</body></html>")
        return page

    return _cargar
