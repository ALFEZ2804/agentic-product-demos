# Dos piezas que ningún otro test tocaba y cuyo fallo es silencioso:
#
# 1. La propagación de `changed`. Todo el mecanismo de honestidad (los avisos al modelo, lo que se
#    archiva en la memoria) cuelga de que `_apply_action` devuelva el resultado REAL de la espera.
#    Los tests de tools usan un navegador falso, así que el cable entre ambos no se probaba: si
#    devolviera siempre True, la suite seguía verde y cada vista rancia se narraría como nueva.
# 2. El anclaje del auto-login al origen, que es el agujero que ya se coló una vez: su fallo es
#    que el agente teclea las credenciales reales en un login ajeno, y nadie se entera.

import pytest

from engine.executor import _apply_action
from live.browser import LiveBrowser

CURSOR = {"x": None, "y": None}


# ---------- propagación de `changed` ----------


async def test_un_clic_que_no_cambia_nada_devuelve_false(html):
    page = await html("<main><h1>Quieto</h1><button>Inerte</button></main>")
    step = {"action_type": "click", "target": "Inerte", "value": ""}
    assert await _apply_action(page, step, "https://x.test", CURSOR) is False


async def test_un_clic_que_cambia_la_vista_devuelve_true(html):
    page = await html(
        "<main><h1 id=t>Uno</h1>"
        "<button onclick=\"document.getElementById('t').textContent='Dos'\">Ir</button></main>"
    )
    step = {"action_type": "click", "target": "Ir", "value": ""}
    assert await _apply_action(page, step, "https://x.test", CURSOR) is True


async def test_un_objetivo_que_no_existe_lanza(html):
    page = await html("<main><h1>Nada</h1></main>")
    step = {"action_type": "click", "target": "No existe", "value": ""}
    with pytest.raises(ValueError, match="couldn't find"):
        await _apply_action(page, step, "https://x.test", CURSOR)


async def test_un_objetivo_vacio_lanza_en_vez_de_fingir(html):
    # Devolver None en silencio hacía que la tool contestara "Clicked ''" y el agente narrara
    # una transición que no ocurrió.
    page = await html("<main><h1>Nada</h1></main>")
    step = {"action_type": "click", "target": "", "value": ""}
    with pytest.raises(ValueError, match="no target"):
        await _apply_action(page, step, "https://x.test", CURSOR)


async def test_teclear_que_filtra_devuelve_true(html):
    # Teclear en un buscador que filtra la lista SÍ cambia la vista.
    page = await html(
        '<main><input aria-label="Buscar" oninput="'
        "document.getElementById('r').textContent = this.value"
        '"><p id=r>vacio</p></main>'
    )
    step = {"action_type": "type", "target": "Buscar", "value": "Ana"}
    assert await _apply_action(page, step, "https://x.test", CURSOR) is True


async def test_teclear_que_no_filtra_devuelve_false(html):
    # Si el campo no filtra nada, la tool no debe afirmar que la vista cambió (o el agente narraría
    # resultados que no aparecieron).
    page = await html('<main><input aria-label="Buscar"><ul><li>Ana</li><li>Ben</li></ul></main>')
    step = {"action_type": "type", "target": "Buscar", "value": "zzz"}
    assert await _apply_action(page, step, "https://x.test", CURSOR) is False


# ---------- auto-login anclado al origen ----------


class _NavegadorConPagina(LiveBrowser):
    """LiveBrowser sobre una página ya abierta, para probar `_maybe_login` sin lanzar Chromium."""

    def __init__(self, page, login_origin):
        super().__init__(login_origin=login_origin)
        self.page = page
        self._started = True


_FORMULARIO = (
    '<form><input type="email" name="email"><input type="password" name="password">'
    "<button>Sign In</button></form>"
)


async def test_no_teclea_credenciales_fuera_del_origen(html, monkeypatch):
    monkeypatch.setenv("TARGET_EMAIL", "yo@empresa.com")
    monkeypatch.setenv("TARGET_PASSWORD", "secreto")
    page = await html(_FORMULARIO)
    nav = _NavegadorConPagina(page, login_origin="https://el-target.test")
    assert await nav._maybe_login() is False
    assert await page.input_value('input[type="password"]') == ""
    assert await page.input_value('input[type="email"]') == ""


async def test_sin_origen_configurado_no_autocompleta_nunca(html, monkeypatch):
    # FAIL-CLOSED: sin `LIVE_TARGET_URL` no se autocompleta, aunque haya credenciales.
    monkeypatch.setenv("TARGET_EMAIL", "yo@empresa.com")
    monkeypatch.setenv("TARGET_PASSWORD", "secreto")
    page = await html(_FORMULARIO)
    nav = _NavegadorConPagina(page, login_origin=None)
    assert await nav._maybe_login() is False
    assert await page.input_value('input[type="password"]') == ""


async def test_sin_credenciales_no_intenta_entrar(html, monkeypatch):
    monkeypatch.delenv("TARGET_EMAIL", raising=False)
    monkeypatch.delenv("TARGET_PASSWORD", raising=False)
    page = await html(_FORMULARIO)
    # `about://` es el origen que _origin() saca de la página servida con set_content: así el
    # origen CASA y es la puerta de credenciales la que devuelve False, no la de origen. Con
    # "about:blank" salía antes por la puerta de origen y el test no probaba lo que dice.
    nav = _NavegadorConPagina(page, login_origin="about://")
    assert await nav._maybe_login() is False
    assert await page.input_value('input[type="password"]') == ""


async def test_sin_muro_de_login_no_hay_nada_que_hacer(html):
    page = await html("<main><h1>Ya dentro</h1></main>")
    nav = _NavegadorConPagina(page, login_origin="https://el-target.test")
    assert await nav._maybe_login() is None


# ---------- guard de red ----------


class _RutaFalsa:
    def __init__(self, url):
        self.request = type("R", (), {"url": url})()
        self.accion = None

    async def continue_(self):
        self.accion = "continue"

    async def abort(self):
        self.accion = "abort"


@pytest.mark.parametrize(
    ("url", "esperado"),
    [
        ("https://mautic-demo.onrender.com/app", "continue"),
        ("data:text/css,body{}", "continue"),
        ("about:blank", "continue"),
        ("blob:https://x.test/abc", "continue"),
        ("http://169.254.169.254/latest/meta-data/", "abort"),
        ("http://127.0.0.1:8080/x", "abort"),
        ("http://10.0.0.5/interno", "abort"),
    ],
)
async def test_el_guard_de_red_bloquea_lo_interno(url, esperado):
    # Es la barrera buena: por aquí pasa TODA petición del navegador, no solo las URLs que
    # nombran las tools.
    ruta = _RutaFalsa(url)
    await LiveBrowser(login_origin=None)._guard_request(ruta)
    assert ruta.accion == esperado
