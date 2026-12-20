# Herramientas que el LLM invoca durante la llamada para CONDUCIR el navegador y APRENDER en vivo.
# Cada tool devuelve la percepción real de la vista (tabla, campos de formulario y árbol de
# accesibilidad) -> el contexto del LLM crece con lo que el agente REALMENTE ve, no con texto
# pre-escrito. Eso hace la demo steerable ("enséñame Analytics" -> navega de verdad y narra).
#
# Reutilizan `LiveBrowser` (que a su vez reutiliza la percepción/actuación de engine/).
# TODAS las acciones son SEGURAS/no destructivas: navegar, leer, teclear en buscadores. Nunca
# se envían formularios ni se borran datos (instancias ajenas/compartidas).

import asyncio
import json
import re
import time

from loguru import logger
from pipecat.adapters.schemas.direct_function import tool_options
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.services.llm_service import FunctionCallParams

from .browser import LiveBrowser
from .knowledge import KnowledgeState
from .speech_gate import SpeechGate
from .video import BrowserVideoTrack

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


async def open_product(browser: LiveBrowser, state: KnowledgeState, url: str) -> str:
    state.opening = True
    try:
        async with asyncio.timeout(40):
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
        logger.warning("open failed: {}", type(e).__name__)
        result = "Could not open this product. Explain the limitation."
    finally:
        state.opening = False
    return result


def build_tools(
    browser: LiveBrowser,
    state: KnowledgeState,
    video: BrowserVideoTrack | None = None,
    gate: SpeechGate | None = None,
    *,
    has_target: bool = False,
) -> list[FunctionSchema]:
    @tool_options(cancel_on_interruption=True, timeout_secs=45)
    async def open_url(params: FunctionCallParams) -> None:
        turn = state.turn
        state.steps += 1
        url = str(params.arguments.get("url") or "").strip()
        if url and not url.startswith("http"):
            url = "https://" + url
        result = await open_product(browser, state, url)
        if turn == state.turn:
            await params.result_callback(result)

    @tool_options(cancel_on_interruption=True, timeout_secs=22)
    async def read_current_view(params: FunctionCallParams) -> None:
        turn = state.turn
        state.steps += 1
        try:
            async with asyncio.timeout(10):
                view = await browser.read_current()
            if turn != state.turn:
                return
            state.refresh(view.title, view.to_prompt())
            result = f"Current view ({view.title}):\n{view.to_prompt()[:_MAX]}"
        except Exception as exc:
            if turn != state.turn:
                return
            result = f"I couldn't read the current view: {_breve(exc)}."
        if turn == state.turn:
            await params.result_callback(result)

    async def act(params: FunctionCallParams, kind: str, key: str) -> None:
        target = str(params.arguments.get(key) or "").strip()
        value = str(params.arguments.get("value") or "")
        if kind == "fill":
            value = json.dumps(params.arguments.get("fields"))
            target = "visible form"
        action = (kind, target, value)
        turn = state.turn
        start = time.monotonic()
        if state.voice_failed or state.visitor_speaking:
            await params.result_callback("Pause. Do not continue this task.")
            return
        if state.steps >= 14:
            await params.result_callback("Action budget reached. Explain progress and stop.")
            return
        state.steps += 1
        if state.last_action == action and state.stalled >= 2:
            await params.result_callback(
                "Repeated action blocked. Read the view and change strategy or ask."
            )
            return
        if goal := params.arguments.get("goal"):
            state.goal = str(goal)[:240]

        try:
            if gate is not None and kind != "point":
                try:
                    await gate.wait_for_transition()
                except TimeoutError:
                    if turn == state.turn:
                        await params.result_callback(
                            "Audio delayed. Stop here and wait for the visitor."
                        )
                    return
                if turn != state.turn or state.visitor_speaking or state.voice_failed:
                    return
            async with asyncio.timeout(
                min(39 if kind == "fill" else 16, 41 - (time.monotonic() - start))
            ):
                view, changed = await browser.act(kind, target, value)
            content = view.to_prompt()
            if turn != state.turn:
                return
            state.stalled = (
                0 if changed else (state.stalled + 1 if state.last_action == action else 1)
            )
            state.last_action = action
            if changed and (kind == "navigate" or (kind == "click" and target in state.nav_labels)):
                state.add_section(target, view.title, content)
            elif kind != "navigate":
                state.refresh(view.title, content)
            if video and changed and not await video.wait_for_view(browser.observed_at):
                logger.warning("turn={} video not confirmed", turn)
                await params.result_callback(
                    "Screen delivery delayed. Recheck before referring to it."
                )
                return
            if kind == "point":
                prefix = "Pointer moved. No click."
            elif changed:
                prefix = (
                    f"Navigated to '{target}'."
                    if kind == "navigate"
                    else "UI changed. Verify the intended result, including any validation errors."
                )
            elif state.stalled >= 2:
                prefix = "No progress twice. Inspect prerequisites and try another approach or ask."
            elif changed is False:
                prefix = (
                    "WARNING: displayed content did NOT change. Check values and prerequisites. "
                    "Typing alone does not confirm filtered results."
                )
            else:
                prefix = "NOTE: could not confirm a change. Check the current view."
            result = f"{prefix} Current view ({view.title}):\n{content[:_MAX]}"
        except Exception as exc:
            if turn != state.turn:
                return
            if kind == "navigate":
                state.mark_gap(target, "unconfirmed")
            state.stalled = state.stalled + 1 if state.last_action == action else 1
            state.last_action = action
            result = (
                f"Could not {kind} '{target}': {_breve(exc)}. Recheck the UI before proceeding."
            )
        logger.info(
            "turn={} action={} elapsed_ms={:.0f} stalled={}",
            turn,
            kind,
            (time.monotonic() - start) * 1000,
            state.stalled,
        )
        if turn == state.turn:
            await params.result_callback(result)

    @tool_options(cancel_on_interruption=True, timeout_secs=45)
    async def navigate(params: FunctionCallParams) -> None:
        await act(params, "navigate", "section")

    @tool_options(cancel_on_interruption=True, timeout_secs=45)
    async def click(params: FunctionCallParams) -> None:
        await act(params, "click", "label")

    @tool_options(cancel_on_interruption=True, timeout_secs=45)
    async def fill_form(params: FunctionCallParams) -> None:
        await act(params, "fill", "fields")

    @tool_options(cancel_on_interruption=True, timeout_secs=45)
    async def select_option(params: FunctionCallParams) -> None:
        await act(params, "select", "field")

    @tool_options(cancel_on_interruption=True, timeout_secs=45)
    async def point(params: FunctionCallParams) -> None:
        await act(params, "point", "label")

    async def whats_learned(params: FunctionCallParams) -> None:
        state.steps += 1
        await params.result_callback(state.summary_for_llm())

    goal = {"type": "string", "description": "Optional short user outcome that guides this task."}
    schemas = [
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
                "goal": goal,
                "section": {
                    "type": "string",
                    "description": "Exact menu item text, e.g. 'Dashboard'.",
                },
            },
            required=["section"],
            handler=navigate,
        ),
        FunctionSchema(
            name="click",
            description="Click one safe button, tab, menu trigger or visible option by exact accessible name. Never submit or persist changes.",
            properties={
                "goal": goal,
                "label": {"type": "string", "description": "Exact button/tab text."},
            },
            required=["label"],
            handler=click,
        ),
        FunctionSchema(
            name="fill_form",
            description="Fill all requested visible text inputs of the active form in ONE call with their labels and values. Also works for a single search field. The browser handles visual order. Never submit. Leave dropdowns to click or select_option.",
            properties={
                "fields": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 10,
                    "items": {
                        "type": "object",
                        "properties": {"field": {"type": "string"}, "value": {"type": "string"}},
                        "required": ["field", "value"],
                    },
                }
            },
            required=["fields"],
            handler=fill_form,
        ),
        FunctionSchema(
            name="point",
            description="Point next to a short unique visible text, without clicking.",
            properties={"label": {"type": "string"}},
            required=["label"],
            handler=point,
        ),
        FunctionSchema(
            name="select_option",
            description="Choose an exact option from a native select or an open listbox by field label. Inspect visible options first.",
            properties={"field": {"type": "string"}, "value": {"type": "string"}},
            required=["field", "value"],
            handler=select_option,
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
    return [s for s in schemas if not (has_target and s.name == "open_url")]
