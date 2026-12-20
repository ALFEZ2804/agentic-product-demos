"""Contrato del agente independiente de la aplicación de muestra."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame, TTSTextFrame
from pipecat.services.elevenlabs.tts import ElevenLabsHttpTTSService

from engine.executor import _apply_action
from engine.perception import read_view
from live.knowledge import KnowledgeState
from live.speech_gate import SpeechGate
from live.tools import build_tools
from live.voice import DemoVoice


async def act(page, kind, label, value=""):
    return await _apply_action(
        page, {"action_type": kind, "target": label, "value": value}, "https://example.test", {}
    )


async def test_custom_options_in_portal_and_validation(html):
    page = await html("""
      <main><button aria-expanded="false" onclick="this.setAttribute('aria-expanded','true');
      list.hidden=false">Choose</button><input required aria-label="Owner"></main>
      <div role="listbox" id="list" hidden><div role="option"
      onclick="document.querySelector('input').value='Ada';list.hidden=true">Ada</div></div>""")
    assert await act(page, "click", "Choose")
    view = (await read_view(page)).to_prompt()
    assert "Ada" in view and "invalid" in view
    assert await act(page, "click", "Ada")
    assert await page.input_value("input") == "Ada"
    assert "invalid" not in (await read_view(page)).to_prompt()


async def test_native_selection_by_label(html):
    page = await html(
        '<select aria-label="Size"><option>Small</option><option value="l">Large</option></select>'
    )
    assert await act(page, "select", "Size", "Large")
    assert "selected=Large" in (await read_view(page)).to_prompt()
    with pytest.raises(ValueError):
        await act(page, "select", "Size", "Unknown")


@pytest.mark.parametrize(
    "element",
    [
        "<button disabled>Proceed</button>",
        "<form><button>Proceed</button></form>",
        '<button aria-disabled="true">Proceed</button>',
    ],
)
async def test_no_forced_click(html, element):
    page = await html(element)
    with pytest.raises(ValueError, match="Blocked"):
        await act(page, "click", "Proceed")


async def test_safe_preview_updates_only_control_values(html):
    page = await html("""<main><textarea></textarea>
        <button onclick="document.querySelector('textarea').value='visible'">Preview</button>
        </main>""")
    assert await act(page, "click", "Preview")
    assert "visible" in (await read_view(page)).to_prompt()


async def test_pointer_does_not_click(html):
    from engine.cursor import CURSOR_SCRIPT

    page = await html('<button onclick="this.remove()">Inspect</button>')
    await page.evaluate(CURSOR_SCRIPT)
    assert await act(page, "point", "Inspect")
    assert await page.locator("button").count() == 1
    assert await page.locator("#__demo_cursor").is_visible()


def test_session_memory_tracks_latest_and_forgets_on_new_site():
    state = KnowledgeState()
    state.note_landing("https://x.test", "App", "Home", ["Inventory"])
    state.add_section("Inventory", "Stock", "Unavailable")
    state.refresh("Stock", "In stock")
    assert "In stock" in state.summary_for_llm() and "Unavailable" not in state.summary_for_llm()
    state.note_landing("https://y.test", "Other", "Landing", [])
    assert "Stock" not in state.summary_for_llm()


async def test_no_stale_result_after_interrupt():
    state = KnowledgeState()
    browser = MagicMock()

    async def delayed(*args):
        state.interrupt()
        return MagicMock(), True

    browser.act = delayed
    tools = {t.name: t.handler for t in build_tools(browser, state, has_target=True)}
    assert "open_url" not in tools
    params = MagicMock(arguments={"section": "Inventory"}, result_callback=AsyncMock())
    await tools["navigate"](params)
    params.result_callback.assert_not_awaited()
    assert not state.sections


async def test_stop_after_two_unproductive_attempts():
    state = KnowledgeState()
    browser = MagicMock(act=AsyncMock(return_value=(MagicMock(), False)))
    click = next(t.handler for t in build_tools(browser, state) if t.name == "click")
    params = MagicMock(arguments={"label": "Preview"}, result_callback=AsyncMock())
    for _ in range(3):
        await click(params)
    assert browser.act.await_count == 2
    assert "blocked" in params.result_callback.call_args.args[0]


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [("empty", 2), ("quota_exceeded", 1), ("interrupt", 1), ("partial", 1), ("recover", 2)],
)
async def test_voice_delivery(monkeypatch, scenario, expected):
    state = KnowledgeState()
    calls = []

    async def provider(self, text, context_id):
        calls.append(text)
        if scenario == "interrupt":
            asyncio.get_running_loop().call_soon(state.interrupt)
        if scenario == "partial" or (scenario == "recover" and len(calls) == 2):
            yield TTSAudioRawFrame(b"\x00\x40", 24000, 1, context_id=context_id)
        if scenario in ("partial", "quota_exceeded"):
            yield ErrorFrame(error=scenario)

    monkeypatch.setattr(ElevenLabsHttpTTSService, "run_tts", provider)
    voice = DemoVoice(
        state=state,
        api_key="test",
        aiohttp_session=MagicMock(),
        settings=DemoVoice.Settings(voice="test", model="eleven_flash_v2_5"),
    )
    voice.push_frame = AsyncMock()
    result = [frame async for frame in voice.run_tts("Test", "one")]
    assert len(calls) == expected
    assert len(result) == int(scenario in ("partial", "recover"))
    assert state.voice_failed == (scenario in ("partial", "empty", "quota_exceeded"))
    if state.voice_failed:
        voice.push_frame.assert_awaited_once()
        assert "one" in voice.failed_contexts


async def test_form_field_values_exposed_except_password(html):
    page = await html("""<main>
        <input aria-label="Subject" value="Q4 Follow-up">
        <input type="password" aria-label="Secret" value="top-secret-123">
        <textarea aria-label="Notes">Draft body</textarea>
    </main>""")
    view = (await read_view(page)).to_prompt()
    assert "value='Q4 Follow-up'" in view
    assert "value='Draft body'" in view
    assert "top-secret-123" not in view


async def test_voice_failed_drops_tts_text_frame(monkeypatch):
    state = KnowledgeState()
    voice = DemoVoice(
        state=state,
        api_key="test",
        aiohttp_session=MagicMock(),
        settings=DemoVoice.Settings(voice="test", model="eleven_flash_v2_5"),
    )
    voice.failed_contexts.add("ctx-1")
    pushed = []

    async def fake_super_push(self, frame, direction=None):
        pushed.append(frame)

    monkeypatch.setattr(ElevenLabsHttpTTSService, "push_frame", fake_super_push)
    await voice.push_frame(TTSTextFrame(text="Lost sentence", aggregated_by="sentence"))
    # Un TTSTextFrame con el context_id fallido no debe propagarse al agregador.
    failed = TTSTextFrame(text="Silent", aggregated_by="sentence")
    failed.context_id = "ctx-1"
    await voice.push_frame(failed)
    assert len(pushed) == 1
    assert pushed[0].text == "Lost sentence"


async def test_navigate_dismisses_open_modal_first(html):
    page = await html("""
      <nav><button
        onclick="document.querySelector('main').innerText='Pipeline View'">Pipeline</button></nav>
      <main>Contacts View</main>
      <div role="dialog" id="dlg">
        <button onclick="document.getElementById('dlg').remove()">Cancel</button>
      </div>
    """)
    assert await act(page, "navigate", "Pipeline") is True
    assert await page.locator("#dlg").count() == 0
    assert "Pipeline View" in (await read_view(page)).to_prompt()


async def test_resolve_field_prefers_exact_label_over_placeholder_substring(html):
    page = await html("""<main>
      <label for="f-name">Name</label><input id="f-name" placeholder="Jane Doe">
      <label for="f-email">Email</label><input id="f-email" placeholder="name@company.com">
    </main>""")
    await act(page, "type", "Name", "Ana")
    assert await page.input_value("#f-name") == "Ana"
    assert await page.input_value("#f-email") == ""


async def test_point_works_on_icon_button_with_aria_label(html):
    from engine.cursor import CURSOR_SCRIPT

    page = await html('<button aria-label="Move deal forward">→</button>')
    await page.evaluate(CURSOR_SCRIPT)
    assert await act(page, "point", "Move deal forward") is True
    assert await page.locator("#__demo_cursor").is_visible()


async def test_navigate_dismisses_dropdown_and_modal_before_navigating(html):
    page = await html("""
      <nav><button
        onclick="document.querySelector('main').innerText='Comms'">Communications</button></nav>
      <main>Contacts View</main>
      <div role="dialog" id="dlg">
        <p>Add Contact</p>
        <div role="listbox" id="dd">Option 1</div>
      </div>
      <script>
        document.addEventListener('keydown', (e) => {
          if (e.key !== 'Escape') return;
          const dd = document.getElementById('dd');
          if (dd) { dd.remove(); return; }
          const dlg = document.getElementById('dlg');
          if (dlg) dlg.remove();
        });
      </script>
    """)
    assert await act(page, "navigate", "Communications") is True
    assert await page.locator("#dd").count() == 0
    assert await page.locator("#dlg").count() == 0
    assert "Comms" in (await read_view(page)).to_prompt()


async def test_interrupt_during_narration_cancels_pending_navigation():
    state = KnowledgeState(narration=asyncio.Event())
    browser = MagicMock(act=AsyncMock())
    tools = build_tools(browser, state, gate=SpeechGate(state))
    navigate = next(t.handler for t in tools if t.name == "navigate")
    params = MagicMock(arguments={"section": "Stock"}, result_callback=AsyncMock())
    pending = asyncio.create_task(navigate(params))
    await asyncio.sleep(0)
    state.interrupt()
    await asyncio.wait_for(pending, 1)
    browser.act.assert_not_awaited()
