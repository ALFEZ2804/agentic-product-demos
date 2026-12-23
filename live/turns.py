"""Deepgram word timing keeps short speaker feedback from cancelling a demo."""

from pipecat.audio.vad.vad_analyzer import VAD_STOP_SECS
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
)
from pipecat.turns.types import ProcessFrameResult
from pipecat.turns.user_start import BaseUserTurnStartStrategy
from pipecat.turns.user_stop import SpeechTimeoutUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies

MIN_INTERRUPTION_SECONDS = 0.75
END_SILENCE_SECONDS = 0.65


class SpeakerTurnStart(BaseUserTurnStartStrategy):
    def __init__(self) -> None:
        super().__init__()
        self._speaking = False
        self._overlap_start: float | None = None

    async def reset(self) -> None:
        await super().reset()
        self._speaking = False
        self._overlap_start = None

    async def process_frame(self, frame: Frame) -> ProcessFrameResult:
        if isinstance(frame, BotStartedSpeakingFrame):
            self._speaking = True
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._speaking = False
        elif isinstance(frame, TranscriptionFrame | InterimTranscriptionFrame):
            # A final result can arrive after playback ends. Match the Deepgram
            # segment, so an unrelated short reply still starts a fresh turn.
            start = getattr(frame.result, "start", None)
            overlap = self._speaking or (start is not None and start == self._overlap_start)
            if isinstance(frame, TranscriptionFrame):
                self._overlap_start = None
            elif overlap:
                self._overlap_start = start
            if overlap and not self._is_interruption(frame):
                await self.trigger_reset_aggregation()
            elif frame.text.strip():
                await self.trigger_user_turn_started()
                return ProcessFrameResult.STOP
        return ProcessFrameResult.CONTINUE

    @staticmethod
    def _is_interruption(frame: TranscriptionFrame | InterimTranscriptionFrame) -> bool:
        # Deepgram includes leading silence in result.duration. Use spoken bounds instead.
        channel = getattr(frame.result, "channel", None)
        if not channel or not channel.alternatives:
            return False
        words = channel.alternatives[0].words
        return bool(
            words
            and len(words) >= 2
            and words[0].start is not None
            and words[-1].end is not None
            and words[-1].end - words[0].start >= MIN_INTERRUPTION_SECONDS
        )


def speaker_turns() -> UserTurnStrategies:
    # Pipecat starts this timer after Silero has already observed 200 ms of silence.
    return UserTurnStrategies(
        start=[SpeakerTurnStart()],
        stop=[
            SpeechTimeoutUserTurnStopStrategy(
                user_speech_timeout=END_SILENCE_SECONDS - VAD_STOP_SECS
            )
        ],
    )
