from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pipecat.audio.filters.rnnoise_filter import RNNoiseFilter
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
)

from live.turns import SpeakerTurnStart


@pytest.mark.parametrize("kind", [TranscriptionFrame, InterimTranscriptionFrame])
async def test_only_sustained_speech_interrupts(kind):
    strategy = SpeakerTurnStart()
    started = AsyncMock()
    strategy.add_event_handler("on_user_turn_started", started)
    await strategy.process_frame(BotStartedSpeakingFrame())
    await strategy.process_frame(VADUserStartedSpeakingFrame())
    await strategy.process_frame(kind("unknown timings", "guest", "now"))

    def transcript(text, end):
        words = [SimpleNamespace(start=2.0, end=2.2)]
        if " " in text:
            words.append(SimpleNamespace(start=2.3, end=end))
        else:
            words[0].end = end
        channel = SimpleNamespace(alternatives=[SimpleNamespace(words=words)])
        return kind(text, "guest", "now", result=SimpleNamespace(channel=channel))

    await strategy.process_frame(transcript("vale", 3.0))
    await strategy.process_frame(transcript("muy bien", 2.74))
    started.assert_not_awaited()
    await strategy.process_frame(transcript("muéstrame contactos", 2.75))
    started.assert_awaited_once()


async def test_one_word_reply_when_agent_is_silent():
    strategy = SpeakerTurnStart()
    started = AsyncMock()
    strategy.add_event_handler("on_user_turn_started", started)
    await strategy.process_frame(BotStartedSpeakingFrame())
    await strategy.process_frame(BotStoppedSpeakingFrame())
    await strategy.process_frame(TranscriptionFrame("sí", "guest", "now"))
    started.assert_awaited_once()


async def test_late_final_does_not_reopen_rejected_interruption():
    strategy = SpeakerTurnStart()
    started = AsyncMock()
    strategy.add_event_handler("on_user_turn_started", started)
    result = SimpleNamespace(start=2.3)
    await strategy.process_frame(BotStartedSpeakingFrame())
    await strategy.process_frame(InterimTranscriptionFrame("vale", "guest", "now", result=result))
    await strategy.process_frame(BotStoppedSpeakingFrame())
    await strategy.process_frame(TranscriptionFrame("vale", "guest", "now", result=result))
    started.assert_not_awaited()
    await strategy.process_frame(
        TranscriptionFrame("sí", "guest", "now", result=SimpleNamespace(start=3.0))
    )
    started.assert_awaited_once()


async def test_rnnoise_processes_synthetic_pcm():
    noise_filter = RNNoiseFilter()
    await noise_filter.start(16000)
    try:
        chunk = b"\x11\x01" * 320
        output = b"".join([await noise_filter.filter(chunk) for _ in range(25)])
        assert 24 * len(chunk) <= len(output) <= 25 * len(chunk)
        assert output != (chunk * 25)[: len(output)]
    finally:
        await noise_filter.stop()
