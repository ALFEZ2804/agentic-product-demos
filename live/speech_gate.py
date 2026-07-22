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
    # `grace`: margen para que arranque el audio del anuncio (llega con latencia tras el tool
    #   call); si en ese margen el bot no empieza a hablar, es que no hay nada que decir. 1,2 s y
    #   no 0,6: la tool puede dispararse ANTES de que el TTS emita la primera muestra del turno, y
    #   con el margen corto el gate daba por hecho que no había nada que esperar y movía la
    #   pantalla justo antes de que el bot empezara a hablar.
    # `settle`: el TTS emite un TTSStopped por SEGMENTO, no por turno, así que entre dos frases
    #   del mismo turno ("Aquí está el dashboard." / "Tiene tres pestañas.") hay un silencio real
    #   que parece el final. Se exige que el silencio AGUANTE este margen: si el bot rearranca,
    #   era un hueco entre frases y se sigue esperando. 0,7 s y no 0,35: en un turno largo las
    #   pausas naturales entre frases se acercan a medio segundo, y con el margen corto el gate
    #   confundía una pausa con el final del turno y cambiaba de pantalla a media explicación.
    # `playout`: BotStoppedSpeaking se emite cuando el audio se ENCOLA hacia el transporte, no
    #   cuando el oyente lo oye; el jitter buffer de WebRTC va por detrás. Este margen evita que
    #   la página se mueva encima de las últimas palabras.
    # `timeout`: tope de SEGURIDAD (evitar cuelgue si el estado se quedara pegado), NO un límite
    #   funcional. Tiene que superar la narración más larga de una vista: el modelo describe la
    #   vista actual (30-40s con datos) y suelda al final el anuncio+navegación a la siguiente
    #   ("...y ahora vamos a Goals" + click). El gate debe retener el cambio de pantalla hasta ESE
    #   anuncio, o la página salta a mitad de la descripción. Con 15s cortaba a mitad (medido).
    async def wait_until_idle(
        self,
        grace: float = 1.2,
        settle: float = 0.7,
        playout: float = 0.25,
        timeout: float = 50.0,  # noqa: ASYNC109
    ) -> None:
        # Los cuatro márgenes de este método deciden si la pantalla acompaña a la voz o se le
        # adelanta, y ya se han ajustado dos veces a ciegas por no poder ver cuál de los caminos
        # se tomó. Cada salida deja rastro: con `grep "gate:"` sobre una demo se sabe en segundos
        # si se salió por `grace`, por el tope de seguridad o por fin de turno.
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
