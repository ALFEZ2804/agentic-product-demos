import asyncio
import time

from loguru import logger
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    LLMFullResponseEndFrame,
    TTSAudioRawFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from .audio_diagnostics import AudioDiagnostics
from .knowledge import KnowledgeState


class SpeechGate(FrameProcessor):
    def __init__(self, state: KnowledgeState | None = None, browser=None) -> None:
        super().__init__()
        self.browser = browser
        self.session = state
        self.diagnostics: AudioDiagnostics | None = None
        self._speaking = False
        self._started = asyncio.Event()  # se activa cuando el bot empieza a hablar
        self._stopped = asyncio.Event()  # se activa cuando el bot deja de hablar
        self._stopped.set()  # arranca callado

    def _mark(self, speaking: bool) -> None:
        if self.session and self._speaking != speaking:
            logger.info("turn={} transport_speaking={}", self.session.turn, speaking)
        self._speaking = speaking
        if speaking:
            self._stopped.clear()
            self._started.set()
        else:
            self._started.clear()
            self._stopped.set()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, BotStartedSpeakingFrame):
            self._mark(True)
            if self.diagnostics:
                self.diagnostics.last_write = None
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._mark(False)
            if self.diagnostics:
                self.diagnostics.last_write = None
        elif isinstance(frame, TTSAudioRawFrame) and self.diagnostics and self.diagnostics.active:
            self.diagnostics.written(frame.num_frames / frame.sample_rate)
        elif isinstance(frame, LLMFullResponseEndFrame):
            if done := frame.metadata.pop("demo_narration", None):
                done.set()
        elif (
            isinstance(frame, TTSTextFrame)
            and self.browser
            and (not self.session or not self.session.visitor_speaking)
        ):
            self.browser.spoken(frame.text)
        await self.push_frame(frame, direction)

    async def wait_for_transition(self) -> None:
        """Las acciones silenciosas pasan sin pausa. El hover sigue activo durante la voz."""
        done = self.session.narration if self.session else None
        if not done and not self._speaking:
            return
        async with asyncio.timeout(22):
            if done:
                await done.wait()
            # El último timestamp señala el inicio de la última palabra.
            while self._speaking:
                await self._stopped.wait()
            await asyncio.sleep(0.15)

    # Espera a que el bot termine de decir TODO lo que iba a decir, para mover la página justo
    # después. Parámetros:
    # `grace`: margen para que arranque el audio; si no arranca, es que no hay nada que decir. La
    #   tool puede dispararse antes de que el TTS emita la primera muestra, y con el margen corto
    #   la pantalla se movía justo antes de que el bot empezara a hablar.
    # `settle`: el TTS marca fin por SEGMENTO, no por turno, así que el hueco entre dos frases
    #   parece el final. Se exige que el silencio aguante este margen; si el bot rearranca, era una
    #   pausa. Con 0,35 s confundía las pausas largas con el fin del turno.
    # `playout`: el "dejó de hablar" llega cuando el audio se ENCOLA, no cuando se oye; este margen
    #   evita mover la página encima de las últimas palabras.
    # `timeout`: tope de seguridad por si el estado se quedara pegado, no un límite funcional:
    #   tiene que superar la narración más larga de una vista (con 15 s cortaba a media frase).
    async def wait_until_idle(
        self,
        grace: float = 1.2,
        settle: float = 0.7,
        playout: float = 0.25,
        timeout: float = 50.0,  # noqa: ASYNC109
    ) -> None:
        # Cada salida deja rastro: un `grep "gate:"` sobre una demo dice por cuál de los tres
        # caminos se movió la pantalla, que es lo que hace falta para ajustar los márgenes.
        inicio = time.monotonic()
        deadline = inicio + timeout
        if not self._speaking:
            try:
                await asyncio.wait_for(self._started.wait(), grace)
            except TimeoutError:
                logger.debug(
                    "gate: el bot no arrancó en {}s, no hay frase que esperar; se mueve ya", grace
                )
                return  # no hay frase que esperar: se procede al instante

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning(
                    "gate: agotado el tope de {}s esperando a que el bot calle (hablando={});"
                    " se mueve la pantalla igualmente",
                    timeout,
                    self._speaking,
                )
                return
            try:
                await asyncio.wait_for(self._stopped.wait(), remaining)
            except TimeoutError:
                logger.warning(
                    "gate: el bot no dejó de hablar en {}s; se mueve igualmente", timeout
                )
                return
            # ¿Silencio de verdad o solo el hueco entre dos frases del mismo turno?
            try:
                await asyncio.wait_for(self._started.wait(), settle)
            except TimeoutError:
                break  # aguantó callado: el turno terminó
        await asyncio.sleep(playout)
        logger.debug(
            "gate: turno terminado tras {:.1f}s; se mueve la pantalla", time.monotonic() - inicio
        )
