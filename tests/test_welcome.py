"""Arranque de la llamada sin red. Se simulan el transporte, la voz y el navegador."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from live import bot
from live.knowledge import KnowledgeState


@pytest.mark.parametrize("scenario", ["hd", "slow", "interrupted", "audio_only", "failed"])
async def test_first_explanation_follows_the_viewer(
    monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    for key in ("ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.setenv(key, "offline")
    for name in (
        "DemoLLM",
        "DemoVoice",
        "build_tools",
        "ToolsSchema",
        "LLMContext",
        "SileroVADAnalyzer",
        "LLMUserAggregatorParams",
        "Pipeline",
        "PipelineWorker",
        "WorkerRunner",
        "SpeechGate",
    ):
        monkeypatch.setattr(bot, name, Mock())
    state = KnowledgeState(url="https://demo.test/")
    if scenario == "failed":
        state.url = None
    browser = Mock(close=AsyncMock(), login_ok=None)
    browser.display.pixels = (1280, 720)
    monkeypatch.setattr(bot, "open_product", AsyncMock(return_value="Dashboard"))
    handlers = {}
    transport = Mock()
    user = Mock()
    for emitter in (transport, user):
        emitter.event_handler.side_effect = lambda name: lambda fn: handlers.setdefault(name, fn)
    monkeypatch.setattr(bot, "LLMContextAggregatorPair", Mock(return_value=(user, Mock())))
    gate = bot.SpeechGate.return_value
    gate.diagnostics = None
    gate.wait_until_idle = AsyncMock()
    worker = bot.PipelineWorker.return_value
    explained = asyncio.Event()
    reveal = asyncio.Event()
    retry = asyncio.Event()
    spoken = []

    async def queue(frames: list) -> None:
        for frame in frames:
            if isinstance(frame, bot.TTSSpeakFrame):
                spoken.append(frame.text)
            if isinstance(frame, bot.LLMRunFrame):
                explained.set()

    async def show(frame: bot.OutputTransportMessageUrgentFrame) -> None:
        if frame.message == {"demo": "screen_confirmed"}:
            return
        assert frame.message == {"demo": "show_crm"}
        (retry if reveal.is_set() else reveal).set()

    worker.queue_frames = queue
    bot.DemoVoice.return_value.push_frame = show

    async def run() -> None:
        await handlers["on_client_connected"](transport, "visitor")
        if scenario != "audio_only":
            await reveal.wait()
            confirm = handlers["on_app_message"]
            await confirm(transport, {"demo": "audio_diagnostics"}, "visitor")
            assert not explained.is_set()
            if scenario == "failed":
                await explained.wait()
                assert (
                    "did not open"
                    in bot.LLMContext.return_value.add_message.call_args.args[0]["content"]
                )
                return
            if scenario == "slow":
                await retry.wait()
                assert len(spoken) == 2
                assert not explained.is_set()
            elif scenario == "interrupted":
                await handlers["on_user_turn_started"](user, None)
                await handlers["on_user_turn_stopped"](user, None, SimpleNamespace(content="Stop"))
                await retry.wait()
            await confirm(transport, {"demo": "screen_visible"}, "visitor")
            await confirm(transport, {"demo": "screen_visible"}, "visitor")
        if scenario != "interrupted":
            await explained.wait()

    runner = bot.WorkerRunner.return_value
    runner.add_workers = AsyncMock()
    runner.run = run
    async with asyncio.timeout(5):
        await bot._run_session(
            transport,
            browser,
            state,
            Mock(),
            "https://demo.test/",
            False,
            "",
            scenario != "audio_only",
            None,
            Mock(),
        )
    assert len(spoken) == (2 if scenario == "slow" else 1)
    assert bot.LLMContext.return_value.add_message.call_count == (
        0 if scenario == "interrupted" else 1
    )
