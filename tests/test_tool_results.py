# Invariantes de lo que se le manda al LLM. No se puede testear que el agente no mienta, pero sí
# que nunca reciba material para mentir: una acción sin confirmar no puede llegarle como un hecho,
# y una vista que no cambió no puede presentarse como la nueva.


import pytest

from engine.perception import ViewKnowledge
from live.browser import LiveBrowser
from live.knowledge import KnowledgeState
from live.tools import build_tools


class _BrowserFalso(LiveBrowser):
    """Sustituye la actuación real: devuelve la vista y el `changed` que se le pidan."""

    def __init__(self, vista, changed):
        self._vista = vista
        self._changed = changed
        self.login_ok = None

    async def act(self, action_type, target, value=""):
        return self._vista, self._changed

    async def open(self, url):
        return self._vista


class _Params:
    def __init__(self, **argumentos):
        self.arguments = argumentos
        self.resultado = None

    async def result_callback(self, resultado):
        self.resultado = resultado


def _vista(**kwargs):
    base = dict(label="x", url="https://x.test", title="Campaigns", content='- heading "Campaigns"')
    base.update(kwargs)
    return ViewKnowledge(**base)


def _tool(nombre, browser, state=None):
    for esquema in build_tools(browser, state or KnowledgeState()):
        if esquema.name == nombre:
            return esquema.handler
    raise AssertionError(f"no existe la tool {nombre}")


async def test_si_la_vista_no_cambio_se_avisa_antes_del_contenido():
    # El aviso detrás de 9 KB de filas concretas llega después de todo lo que lo contradice.
    params = _Params(section="Campaigns")
    await _tool("navigate", _BrowserFalso(_vista(), False))(params)
    assert params.resultado.startswith("WARNING")
    assert "did NOT change" in params.resultado


async def test_si_no_se_pudo_confirmar_tampoco_se_afirma():
    # `None` es "no lo sé", no "sí": tratarlo como éxito daba una afirmación limpia justo donde
    # menos se sabe.
    params = _Params(section="Campaigns")
    await _tool("navigate", _BrowserFalso(_vista(), None))(params)
    assert params.resultado.startswith("NOTE")
    assert "could not confirm" in params.resultado


async def test_si_la_vista_cambio_no_se_mete_ruido():
    params = _Params(section="Campaigns")
    await _tool("navigate", _BrowserFalso(_vista(), True))(params)
    assert params.resultado.startswith("Navigated to 'Campaigns'")


@pytest.mark.parametrize("changed", [False, None])
async def test_una_navegacion_sin_confirmar_no_se_archiva_como_vista(changed):
    # `KnowledgeState` es permanente: guardar aquí la pantalla anterior bajo la etiqueta nueva
    # envenena el resto de la llamada, y el dedup impide corregirlo después. Ni False ni None
    # (que es "no sé si cambió") pueden archivarse: solo lo confirmado.
    estado = KnowledgeState()
    estado.note_landing("https://x.test", "App", "landing", ["Campaigns"])
    params = _Params(section="Campaigns")
    await _tool("navigate", _BrowserFalso(_vista(title="Contacts"), changed), estado)(params)
    assert [s.label for s in estado.sections if s.ok] == []
    assert "Contacts" not in estado.summary_for_llm()


async def test_una_navegacion_confirmada_si_se_archiva():
    estado = KnowledgeState()
    params = _Params(section="Campaigns")
    await _tool("navigate", _BrowserFalso(_vista(), True), estado)(params)
    assert [s.label for s in estado.sections if s.ok] == ["Campaigns"]


async def test_un_clic_fallido_no_ensucia_las_secciones():
    # `mark_gap` es para secciones del menú; meter ahí botones hacía que el agente anunciara
    # "no pude enseñarte Goals" justo después de enseñarlo.
    class _Rompe(_BrowserFalso):
        async def act(self, *a, **k):
            raise RuntimeError("el elemento no responde")

    estado = KnowledgeState()
    params = _Params(label="Exportar")
    await _tool("click", _Rompe(_vista(), None), estado)(params)
    assert estado.sections == []
    assert "Exportar" in params.resultado


async def test_los_errores_crudos_no_viajan_hacia_la_voz():
    class _Rompe(_BrowserFalso):
        async def act(self, *a, **k):
            raise RuntimeError(
                "Timeout 30000ms exceeded.\n=========== logs ===========\nwaiting for locator(...)"
            )

    params = _Params(label="Goals")
    await _tool("click", _Rompe(_vista(), None))(params)
    assert "logs ===" not in params.resultado
    assert "locator(" not in params.resultado


async def test_las_urls_internas_no_viajan_hacia_la_voz():
    # Mismo threat model que safety pero por otra vía: si un goto a un host interno tras un redirect
    # deja la URL en el mensaje de error, `_breve` la tacha para que no se diga en voz alta.
    class _Rompe(_BrowserFalso):
        async def act(self, *a, **k):
            raise RuntimeError("net::ERR_FAILED navegando a https://10.0.0.5/internal/admin")

    params = _Params(section="Metrics")
    await _tool("navigate", _Rompe(_vista(), None))(params)
    assert "10.0.0.5" not in params.resultado
    assert "<url>" in params.resultado


async def test_la_tabla_vacia_no_se_confunde_con_la_ilegible():
    vacia = _vista(columns=["Name"], rows=[], row_count=0).to_prompt()
    ilegible = _vista(columns=["Name"], rows=[], row_count=8, rows_unreadable=True).to_prompt()
    assert "genuinely EMPTY" in vacia
    assert "do NOT say the table is empty" in ilegible


def test_no_puede_decir_ilegible_teniendo_filas():
    # La guarda de ViewKnowledge: si hay filas leídas, no puede quedar marcada como ilegible,
    # que es la mentira que el estado contradictorio produciría.
    v = _vista(columns=["Name"], rows=[["Ana"]], row_count=2, rows_unreadable=True)
    assert v.rows_unreadable is False
    assert "could NOT read" not in v.to_prompt()


async def test_open_url_confiesa_el_muro_de_login():
    # Si el login no se pudo pasar, el agente NO debe describir el formulario como si fuera el
    # producto. Es el fallo silencioso que justifica toda la maquinaria de login.
    browser = _BrowserFalso(_vista(title="Sign in"), None)
    browser.login_ok = False
    params = _Params(url="https://x.test")
    await _tool("open_url", browser)(params)
    assert "LOGIN screen" in params.resultado
    assert "do NOT describe the login form as if it were the product" in params.resultado


async def test_open_url_sin_muro_no_mete_la_nota_de_login():
    browser = _BrowserFalso(_vista(), None)  # login_ok = None: no hubo muro
    params = _Params(url="https://x.test")
    await _tool("open_url", browser)(params)
    assert "LOGIN screen" not in params.resultado
