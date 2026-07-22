# Herramientas que el LLM invoca durante la llamada para CONDUCIR el navegador y APRENDER en
# vivo. Cada tool devuelve la percepción real de la vista (tabla en pantalla, campos de
# formulario y árbol de accesibilidad) como resultado -> el contexto del LLM crece con lo que el
# agente REALMENTE ve, no con texto pre-escrito. Eso es el "aprende y presenta a la vez" del enunciado, y hace la demo steerable
# ("enséñame Analytics" -> el agente navega de verdad y narra lo que aparece).
#
# Reutilizan `LiveBrowser` (que a su vez reutiliza la percepción/actuación de engine/).
# TODAS las acciones son SEGURAS/no destructivas: navegar, leer, teclear en buscadores. Nunca
# se envían formularios ni se borran datos (instancias ajenas/compartidas).

from loguru import logger
from pipecat.adapters.schemas.direct_function import tool_options
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.services.llm_service import FunctionCallParams

from .browser import LiveBrowser
from .knowledge import KnowledgeState
from .speech_gate import SpeechGate

# Recorte del contenido devuelto al LLM (control de contexto). Generoso a propósito: el objetivo
# es que el agente vea la vista ENTERA que hay en pantalla (todas las filas del listado, todos los
# campos del formulario) y pueda responder sobre cualquier detalle sin volver a mirar. Cabe porque
# `_denoise` quitó el ruido: una vista de listado de Mautic pasó de 17.917 caracteres a ~4.200 con
# TODAS sus filas dentro (~1.000 tokens), y el prompt va cacheado. `to_prompt()` ya reparte por
# bloques (tabla, campos, árbol), así que este número es solo el tope final de seguridad.
_MAX = 9000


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
        try:
            await _await_speech()
            view = await browser.open(url)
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
            result = f"I couldn't open {url}: {e}. Tell the user honestly."
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False, timeout_secs=20)
    async def read_current_view(params: FunctionCallParams) -> None:
        try:
            view = await browser.read_current()
            state.current = view.title or state.current
            result = f"Current view ({view.title or '—'}):\n{view.to_prompt()[:_MAX]}"
        except Exception as e:  # noqa: BLE001
            result = f"I couldn't read the current view: {e}."
        await params.result_callback(result)

    # Avisos para el LLM cuando la acción NO se confirmó. Van DELANTE del volcado de la pantalla,
    # no detrás: con _MAX en 9000, un aviso al final queda a 9 KB de la afirmación que corrige y
    # después de todas las filas concretas que la contradicen, que es el peor orden posible para
    # que el modelo lo atienda.
    _STALE = (
        "WARNING: the view did NOT change after this action, so what follows is probably the"
        " PREVIOUS screen. Do not present it as the new one: call read_current_view to check, and"
        " if it still looks the same, say out loud that it's taking a moment to load.\n\n"
    )
    # `None` no es éxito: es "no se pudo determinar" (la región no se pudo leer, o la acción ni
    # siquiera se intentó). Tratarlo como éxito devolvía una afirmación limpia justo en los casos
    # donde menos se sabe.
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
            # Archivar SOLO lo confirmado. `_STALE` dura un turno; `KnowledgeState` es la memoria
            # de toda la llamada: guardar aquí una vista sin confirmar grababa la pantalla anterior
            # bajo la etiqueta de la sección nueva, con ok=True, y `add_section` deduplica por
            # etiqueta, así que un navigate posterior que SÍ funcionara ya no la corregía. Diez
            # minutos después el agente contaba las filas de Contacts como si fueran de Campaigns.
            if changed is False:
                state.mark_gap(section, "la vista no cambió al navegar")
            else:
                state.add_section(section, view.title, view.to_prompt())
            result = _flag(
                f"Navigated to '{section}'. Now showing ({view.title or '—'}):\n"
                f"{view.to_prompt()[:_MAX]}",
                changed,
            )
        except Exception as e:  # noqa: BLE001
            state.mark_gap(section, "no alcanzable")
            result = f"I couldn't open '{section}': {e}. Say so honestly, don't invent its content."
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False, timeout_secs=60)
    async def click(params: FunctionCallParams) -> None:
        label = (params.arguments.get("label") or "").strip()
        try:
            await _await_speech()
            view, changed = await browser.act("click", label)
            result = _flag(f"Clicked '{label}'. Now:\n{view.to_prompt()[:_MAX]}", changed)
        except Exception:
            # Aquí NO se llama a `mark_gap`: su lista es de SECCIONES del menú, y `click` opera
            # sobre botones y pestañas. Meterlos ahí hacía que un clic fallido apareciera en
            # `whats_learned` como sección no capturada —y como no se limpia al reintentar, el
            # agente anunciaba "Goals no he podido enseñártelo" justo después de enseñarlo.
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
                "url": {"type": "string", "description": "The URL to open (e.g. rebolt.ai)."}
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
