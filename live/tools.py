# Herramientas que el LLM invoca durante la llamada para CONDUCIR el navegador y APRENDER en vivo.
# Cada tool devuelve la percepción real de la vista (tabla, campos de formulario y árbol de
# accesibilidad) -> el contexto del LLM crece con lo que el agente REALMENTE ve, no con texto
# pre-escrito. Eso hace la demo steerable ("enséñame Analytics" -> navega de verdad y narra).
#
# Reutilizan `LiveBrowser` (que a su vez reutiliza la percepción/actuación de engine/).
# TODAS las acciones son SEGURAS/no destructivas: navegar, leer, teclear en buscadores. Nunca
# se envían formularios ni se borran datos (instancias ajenas/compartidas).

import asyncio
import re

from loguru import logger
from pipecat.adapters.schemas.direct_function import tool_options
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.services.llm_service import FunctionCallParams

from .browser import LiveBrowser
from .knowledge import KnowledgeState
from .speech_gate import SpeechGate

# Tope del contenido devuelto al LLM. Generoso para que el agente vea la vista entera y responda
# sobre cualquier detalle sin volver a mirar. En páginas densas recorta la cola del árbol de
# accesibilidad, que va al final de `to_prompt()` y es lo menos valioso.
_MAX = 9000

_URL_EN_ERROR = re.compile(r"\b(?:https?|wss?)://\S+", re.IGNORECASE)


def _breve(e: Exception) -> str:
    """Primera línea del error, sin el volcado de locators ni URLs.

    Lo que devuelven las tools acaba en el contexto del modelo y de ahí puede salir por la voz.
    Se recorta el volcado de Playwright, y se tachan las URLs: un `goto` a un host interno tras un
    redirect deja la URL interna en el mensaje de error, y no queremos que se diga en voz alta.
    """
    linea = str(e).split("\n")[0][:200]
    return _URL_EN_ERROR.sub("<url>", linea) or type(e).__name__


def build_tools(
    browser: LiveBrowser, state: KnowledgeState, gate: SpeechGate | None = None
) -> list[FunctionSchema]:
    # Antes de mover la pantalla, espera a que el bot termine la frase que anuncia la acción, para
    # que el visual no se adelante a la voz. Sin gate (audio sin vídeo), no hace nada.
    async def _await_speech() -> None:
        if gate is not None:
            await gate.wait_until_idle()

    # Las acciones que conducen el navegador NO se cancelan por interrupción (barge-in): así el
    # login y la navegación se completan en background aunque el usuario hable; el resultado se
    # inyecta al terminar. (cancel_on_interruption=False -> tool asíncrona en pipecat.)
    # timeout_secs=60 (no 30): la acción empieza esperando en el gate a que el bot termine de narrar
    # la vista ACTUAL (30-40s) antes de mover la pantalla; si la tool se cancelara antes, el cambio
    # de pantalla no llegaría a ocurrir. El tope alto cubre esa espera + la propia navegación.
    @tool_options(cancel_on_interruption=False, timeout_secs=60)
    async def open_url(params: FunctionCallParams) -> None:
        url = (params.arguments.get("url") or "").strip()
        if url and not url.startswith("http"):
            url = "https://" + url
        # La carga+login arranca YA, en paralelo con el anuncio de apertura, para que el producto
        # vaya apareciendo en la cámara MIENTRAS se habla en vez de dejar silencio después. A
        # diferencia de navigate/click, en el primer open_url no hay vista previa que proteger.
        abrir = asyncio.create_task(browser.open(url))
        try:
            await _await_speech()
            view = await abrir
            state.note_landing(view.url, view.title, view.to_prompt(), view.nav)
            menu = ", ".join(view.nav) or "(sin menú visible)"
            result = (
                f"Opened {url}. It looks like: {view.title or 'a web app'}.\n"
                f"Navigation menu: {menu}.\n"
                f"What's on this first view:\n{view.to_prompt()[:_MAX]}"
            )
            if browser.login_ok is False:
                # Había un muro de login y NO se pudo pasar: no finjas estar dentro del producto.
                result += (
                    "\n\nNOTE: this is a LOGIN screen and I could not get in (missing or invalid"
                    " demo credentials). Tell the user honestly that the product is behind a login;"
                    " do NOT describe the login form as if it were the product."
                )
        except Exception as e:  # noqa: BLE001
            # El error completo al log (para diagnosticar); al modelo solo el motivo corto.
            logger.exception("open_url({}) falló", url)
            result = f"I couldn't open {url}: {_breve(e)}. Tell the user honestly."
        finally:
            # Si la tool se cancela (timeout) a mitad, cancela la carga: awaitar una Task y ser
            # cancelado NO la cancela, y seguiría viva reteniendo el _lock del navegador.
            if not abrir.done():
                abrir.cancel()
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False, timeout_secs=20)
    async def read_current_view(params: FunctionCallParams) -> None:
        try:
            view = await browser.read_current()
            state.current = view.title or state.current
            result = f"Current view ({view.title or '—'}):\n{view.to_prompt()[:_MAX]}"
        except Exception as e:  # noqa: BLE001
            logger.exception("read_current_view falló")
            result = f"I couldn't read the current view: {_breve(e)}."
        await params.result_callback(result)

    # Avisos para cuando la acción no se confirmó. Van DELANTE del volcado: al final quedarían a
    # 9 KB de la afirmación que corrigen, detrás de todo el contenido que la contradice.
    _STALE = (
        "WARNING: the view did NOT change after this action, so what follows is probably the"
        " PREVIOUS screen. Do not present it as the new one: call read_current_view to check, and"
        " if it still looks the same, say out loud that it's taking a moment to load.\n\n"
    )
    # `None` no es éxito: es "no se pudo determinar". Tratarlo como sí devolvía una afirmación
    # limpia justo en los casos donde menos se sabe.
    _UNKNOWN = (
        "NOTE: I could not confirm whether this action changed the screen. Treat what follows as"
        " possibly stale: check with read_current_view before describing any detail.\n\n"
    )

    def _flag(result: str, changed: bool | None) -> str:
        if changed is True:
            return result
        return (_STALE if changed is False else _UNKNOWN) + result

    @tool_options(cancel_on_interruption=False, timeout_secs=60)
    async def navigate(params: FunctionCallParams) -> None:
        section = (params.arguments.get("section") or "").strip()
        try:
            await _await_speech()
            view, changed = await browser.act("navigate", section)
            # Solo se archiva lo CONFIRMADO (changed is True). El aviso dura un turno, pero
            # `KnowledgeState` es la memoria de toda la llamada y `add_section` deduplica, así que
            # una vista sin confirmar (False o None) guardada aquí ya no se corrige después. No se
            # marca hueco: que la espera se agote no significa que la sección no exista.
            if changed is True:
                state.add_section(section, view.title, view.to_prompt())
            else:
                logger.info(
                    "navigate({}) no confirmó cambio (changed={}); no se archiva", section, changed
                )
            result = _flag(
                f"Navigated to '{section}'. Now showing ({view.title or '—'}):\n"
                f"{view.to_prompt()[:_MAX]}",
                changed,
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("navigate({}) falló", section)
            state.mark_gap(section, "no alcanzable")
            result = (
                f"I couldn't open '{section}': {_breve(e)}. Say so honestly, don't invent its"
                " content."
            )
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False, timeout_secs=60)
    async def click(params: FunctionCallParams) -> None:
        label = (params.arguments.get("label") or "").strip()
        try:
            await _await_speech()
            view, changed = await browser.act("click", label)
            result = _flag(f"Clicked '{label}'. Now:\n{view.to_prompt()[:_MAX]}", changed)
        except Exception:
            # Sin `mark_gap`: esa lista es de secciones del menú, y meter ahí botones hacía que el
            # agente anunciara "no pude enseñarte Goals" justo después de enseñarlo.
            logger.exception("click({}) falló", label)
            result = (
                f"I couldn't click '{label}' — the element didn't respond. Say so plainly,"
                " don't invent what it would have shown, and carry on."
            )
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False, timeout_secs=60)
    async def type_text(params: FunctionCallParams) -> None:
        field = (params.arguments.get("field") or "").strip()
        value = (params.arguments.get("value") or "").strip()
        try:
            await _await_speech()
            view, changed = await browser.act("type", field, value)
            result = _flag(
                f"Typed '{value}' into '{field}'. Now:\n{view.to_prompt()[:_MAX]}", changed
            )
        except Exception:
            logger.exception("type_text({}) falló", field)
            result = (
                f"I couldn't type into '{field}' — I couldn't find that box. Say so plainly and"
                " don't describe results that didn't appear."
            )
        await params.result_callback(result)

    async def whats_learned(params: FunctionCallParams) -> None:
        await params.result_callback(state.summary_for_llm())

    return [
        FunctionSchema(
            name="open_url",
            description="Open a website by URL and perceive its first view. Call this first to "
            "start the demo. Returns the product's apparent purpose, its navigation menu and "
            "the content of the landing view.",
            properties={
                "url": {
                    "type": "string",
                    "description": "The URL to open (e.g. https://example.com).",
                }
            },
            required=["url"],
            handler=open_url,
        ),
        FunctionSchema(
            name="read_current_view",
            description="Re-read what is currently on screen: the table shown (with its columns "
            "and first rows), the form fields, and the accessibility tree of the main content. "
            "Use to ground your narration in what is actually visible, and whenever a previous "
            "action warned you that the view may not have changed yet.",
            properties={},
            required=[],
            handler=read_current_view,
        ),
        FunctionSchema(
            name="navigate",
            description="Click a MENU/navigation item by its exact visible text to move to that "
            "section, then perceive it. Use the labels from the navigation menu.",
            properties={
                "section": {
                    "type": "string",
                    "description": "Exact menu item text, e.g. 'Dashboard'.",
                }
            },
            required=["section"],
            handler=navigate,
        ),
        FunctionSchema(
            name="click",
            description="Click a button/tab/link by its exact visible text (NOT for submitting "
            "forms or destructive actions). Use for tabs like 'Goals' or buttons like 'Export'.",
            properties={"label": {"type": "string", "description": "Exact button/tab text."}},
            required=["label"],
            handler=click,
        ),
        FunctionSchema(
            name="type_text",
            description="Type a value into a text field (e.g. a search box) to demonstrate it. "
            "Safe only: never submit forms, delete data or send anything.",
            properties={
                "field": {
                    "type": "string",
                    "description": "Field label/placeholder, e.g. 'Search members...'.",
                },
                "value": {
                    "type": "string",
                    "description": "Text to type; use realistic values you saw.",
                },
            },
            required=["field", "value"],
            handler=type_text,
        ),
        FunctionSchema(
            name="whats_learned",
            description="Get a summary of everything you have discovered so far about the product "
            "and your coverage (which sections you have/haven't seen). Use to stay honest about gaps.",
            properties={},
            required=[],
            handler=whats_learned,
        ),
    ]
