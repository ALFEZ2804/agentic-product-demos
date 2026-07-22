# Sincroniza el cambio de página con la VOZ. El problema: los tools cambian la pantalla al
# instante, pero la voz va lenta, así que el visual se adelanta a lo que el agente está diciendo
# (narra la pestaña 1 mientras ya se ve la 2). Este procesador observa cuándo el bot EMPIEZA y
# TERMINA de hablar (frames que emite el transporte) y ofrece `wait_until_idle`, que las
# herramientas llaman ANTES de mover la página: así el visual aterriza al acabar la frase.
#
# No es una barra de carga ni preconocimiento: el agente sigue aprendiendo en vivo, y el rato de
# espera está lleno por la propia frase que está pronunciando. Con tope, para no colgar nunca.

import asyncio
import time

from loguru import logger
from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame, Frame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor


class SpeechGate(FrameProcessor):
    def __init__(self) -> None:
        super().__init__()
        self._speaking = False
        self._started = asyncio.Event()  # se activa cuando el bot empieza a hablar
        self._stopped = asyncio.Event()  # se activa cuando el bot deja de hablar
        self._stopped.set()  # arranca callado

    def _mark(self, speaking: bool) -> None:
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
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._mark(False)
        await self.push_frame(frame, direction)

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
