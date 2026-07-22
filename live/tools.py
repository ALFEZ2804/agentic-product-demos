# Herramientas que el LLM invoca durante la llamada para CONDUCIR el navegador y APRENDER en
# vivo. Cada tool devuelve la percepción real de la vista (árbol de accesibilidad) como
# resultado -> el contexto del LLM crece con lo que el agente REALMENTE ve, no con texto
# pre-escrito. Eso es el "aprende y presenta a la vez" del enunciado, y hace la demo steerable
# ("enséñame Analytics" -> el agente navega de verdad y narra lo que aparece).
#
# Reutilizan `LiveBrowser` (que a su vez reutiliza la percepción/actuación de engine/).
# TODAS las acciones son SEGURAS/no destructivas: navegar, leer, teclear en buscadores. Nunca
# se envían formularios ni se borran datos (instancias ajenas/compartidas).

from pipecat.adapters.schemas.direct_function import tool_options
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.services.llm_service import FunctionCallParams

from .browser import LiveBrowser
from .knowledge import KnowledgeState
from .speech_gate import SpeechGate

_MAX = 1200  # recorte del contenido devuelto al LLM (control de contexto)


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
                f"What's on this first view:\n{view.content[:_MAX]}"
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

    @tool_options(cancel_on_interruption=False, timeout_secs=60)
    async def navigate(params: FunctionCallParams) -> None:
        section = (params.arguments.get("section") or "").strip()
        try:
            await _await_speech()
            view = await browser.act("navigate", section)
            state.add_section(section, view.title, view.to_prompt())
            result = f"Navigated to '{section}'. Now showing ({view.title or '—'}):\n{view.content[:_MAX]}"
        except Exception as e:  # noqa: BLE001
            state.mark_gap(section, "no alcanzable")
            result = f"I couldn't open '{section}': {e}. Say so honestly, don't invent its content."
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False, timeout_secs=60)
    async def click(params: FunctionCallParams) -> None:
        label = (params.arguments.get("label") or "").strip()
        try:
            await _await_speech()
            view = await browser.act("click", label)
            result = f"Clicked '{label}'. Now:\n{view.content[:_MAX]}"
        except Exception as e:  # noqa: BLE001
            result = f"I couldn't click '{label}': {e}."
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False, timeout_secs=60)
    async def type_text(params: FunctionCallParams) -> None:
        field = (params.arguments.get("field") or "").strip()
        value = (params.arguments.get("value") or "").strip()
        try:
            await _await_speech()
            view = await browser.act("type", field, value)
            result = f"Typed '{value}' into '{field}'. Now:\n{view.content[:_MAX]}"
        except Exception as e:  # noqa: BLE001
            result = f"I couldn't type into '{field}': {e}."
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
            description="Re-read what is currently on screen (accessibility tree of the main "
            "content). Use to ground your narration in what is actually visible.",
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
