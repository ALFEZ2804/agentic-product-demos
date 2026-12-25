"""Streaming HTTP de ElevenLabs. Una respuesta vacía no equivale a voz entregada."""

import asyncio
import time
from collections.abc import AsyncGenerator

from loguru import logger
from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    OutputTransportMessageUrgentFrame,
    TTSAudioRawFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.elevenlabs.tts import ElevenLabsHttpTTSService

from .audio_diagnostics import AudioDiagnostics
from .knowledge import KnowledgeState


class DemoVoice(ElevenLabsHttpTTSService):
    def __init__(self, *, state: KnowledgeState, **kwargs):
        super().__init__(stop_frame_timeout_s=15, **kwargs)
        self.session = state
        self.diagnostics: AudioDiagnostics | None = None
        self.failed_contexts: set[str] = set()

    async def push_frame(self, frame: Frame, direction=FrameDirection.DOWNSTREAM) -> None:
        # Pipecat 1.5 completa texto pendiente al cerrar incluso sin audio.
        if isinstance(frame, TTSTextFrame) and frame.context_id in self.failed_contexts:
            return
        await super().push_frame(frame, direction)

    async def _discard(self, context_id: str) -> None:
        self.failed_contexts.add(context_id)
        if self.audio_context_available(context_id):
            await self.remove_audio_context(context_id)

    # La clase abstracta de Pipecat 1.5 declara una coroutine sin yield.
    # El adaptador HTTP concreto y el consumidor usan un generador asíncrono.
    async def run_tts(  # type: ignore[override]
        self, text: str, context_id: str
    ) -> AsyncGenerator[Frame | None, None]:
        turn = self.session.turn
        start = time.monotonic()
        if self.session.voice_failed:
            await self._discard(context_id)
            return
        for attempt in range(2):
            audible = False
            buffered_until = None
            error = ""
            async for frame in super().run_tts(text, context_id):
                if turn != self.session.turn:
                    await self._discard(context_id)
                    return
                if isinstance(frame, ErrorFrame):
                    error = next(
                        (
                            code
                            for code in (
                                "quota_exceeded",
                                "invalid_api_key",
                                "voice_not_found",
                                "rate_limit_exceeded",
                                "payment_required",
                            )
                            if code in frame.error
                        ),
                        "provider_error",
                    )
                    continue
                if isinstance(frame, TTSAudioRawFrame) and not audible:
                    if not any(frame.audio):
                        continue
                    audible = True
                    logger.info(
                        "turn={} first_pcm_ms={:.0f}", turn, (time.monotonic() - start) * 1000
                    )
                if (
                    self.diagnostics
                    and self.diagnostics.active
                    and isinstance(frame, TTSAudioRawFrame)
                ):
                    buffered_until = self.diagnostics.source(
                        buffered_until, frame.num_frames / frame.sample_rate
                    )
                yield frame
            if audible and not error:
                return
            logger.warning(
                "turn={} synthesis={} partial={} attempt={}",
                turn,
                error or "empty",
                audible,
                attempt + 1,
            )
            if audible or error not in ("", "provider_error", "rate_limit_exceeded") or attempt:
                break
            await asyncio.sleep(0.15)
            if self.session.turn != turn:
                await self._discard(context_id)
                return
        self.failed_contexts.add(context_id)
        self.session.voice_failed = True
        await self.push_frame(OutputTransportMessageUrgentFrame(message={"demo": "voice_failed"}))
        # La cola HTTP de Pipecat solo se cierra automáticamente si hubo PCM.
        if not audible and self.audio_context_available(context_id):
            await self.remove_audio_context(context_id)
