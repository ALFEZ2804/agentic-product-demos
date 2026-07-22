# Publica el navegador headless como el "vídeo" del agente: captura la pantalla y la empuja
# como OutputImageRawFrame para que el transporte (Daily) la envíe como CÁMARA del bot. Así, en
# una sala de videollamada real, VES la web que el agente conduce mientras te habla.
#
# Se coloca en el pipeline justo antes de transport.output(): reenvía el audio del TTS y, en
# paralelo, empuja fotogramas de vídeo a un ritmo bajo (no necesitamos 30 fps para una demo).

import asyncio
import io
import time

from loguru import logger
from PIL import Image
from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    OutputImageRawFrame,
    StartFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from .browser import LiveBrowser


class BrowserVideoTrack(FrameProcessor):
    def __init__(self, browser: LiveBrowser, *, size: tuple[int, int] = (1280, 720), fps: int = 4):
        super().__init__()
        self._browser = browser
        self._size = size
        self._interval = 1.0 / fps
        self._task: asyncio.Task | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame) and self._task is None:
            self._task = asyncio.create_task(self._stream())
        elif isinstance(frame, EndFrame | CancelFrame) and self._task is not None:
            self._task.cancel()
            self._task = None
        await self.push_frame(frame, direction)

    # Va en un hilo (ver `_stream`): decodificar y reescalar cuesta ~75 ms de CPU por fotograma, y
    # por el event loop sale el audio del TTS. Pillow libera el GIL, así que el hilo sirve de algo.
    # LANCZOS porque la captura viene a 2x: bajarla a 720p así es supersampling, y el texto del
    # dashboard sale nítido en vez de pixelado.
    @staticmethod
    def _to_raw_rgb(jpeg: bytes, size: tuple[int, int]) -> bytes:
        img = Image.open(io.BytesIO(jpeg)).convert("RGB")
        return img.resize(size, Image.Resampling.LANCZOS).tobytes()

    async def _stream(self) -> None:
        w, h = self._size
        fallos = 0
        while True:
            started = time.monotonic()
            try:
                jpeg = await self._browser.screenshot_jpeg()
                # `screenshot_jpeg` devuelve None en vez de lanzar, y ese es el modo de fallo
                # normal: si no cuenta como fallo, una pantalla congelada nunca se detecta.
                if not jpeg:
                    raise RuntimeError("captura vacía (página navegando, cerrada o sin responder)")
                raw = await asyncio.to_thread(self._to_raw_rgb, jpeg, (w, h))
                await self.push_frame(OutputImageRawFrame(image=raw, size=(w, h), format="RGB"))
                if fallos:
                    logger.info("el vídeo se recuperó tras {} fotogramas fallidos", fallos)
                fallos = 0
            except Exception as e:  # noqa: BLE001  la página puede navegar entre medias; se reintenta
                # Un fallo suelto es normal; uno sostenido deja al cliente mirando una pantalla
                # congelada mientras el agente narra que está navegando.
                fallos += 1
                if fallos == 2 or fallos % 12 == 0:
                    logger.warning(
                        "el vídeo lleva {} fotogramas seguidos fallando ({}): pantalla congelada",
                        fallos,
                        e,
                    )
            # Se descuenta lo que costó el fotograma para no derivar por debajo de los fps, pero
            # con suelo: si la captura se pone lenta, dormir 0 haría que el bucle compitiera con
            # las acciones del agente sobre la misma página.
            gastado = time.monotonic() - started
            await asyncio.sleep(max(self._interval * 0.25, self._interval - gastado))
