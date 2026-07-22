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

    # Decodificar el JPEG y reescalarlo es CPU pura de Pillow: medido ~75 ms por fotograma (la
    # captura llega a 2560x1440 por el device_scale_factor=2 de browser.py). Hacerlo en el event
    # loop lo dejaba bloqueado ~300 ms de cada segundo a 4 fps, y por ese MISMO loop se alimenta el
    # audio del TTS hacia el transporte: se oía entrecortado. Pillow libera el GIL en decode y
    # resize, así que llevarlo a un hilo lo quita de en medio de verdad, no solo de sitio.
    @staticmethod
    def _to_raw_rgb(jpeg: bytes, size: tuple[int, int]) -> bytes:
        # LANCZOS: la captura viene a 2x; bajarla a 720p con un buen filtro es supersampling ->
        # texto nítido, no pixelado.
        img = Image.open(io.BytesIO(jpeg)).convert("RGB")
        return img.resize(size, Image.Resampling.LANCZOS).tobytes()

    async def _stream(self) -> None:
        w, h = self._size
        fallos = 0
        while True:
            started = time.monotonic()
            try:
                jpeg = await self._browser.screenshot_jpeg()
                # `screenshot_jpeg` es best-effort y devuelve None en vez de lanzar, así que ESTE
                # es el modo de fallo normal (página navegando, pestaña cerrada, navegador muerto).
                # Contarlo solo en el `except` dejaba el aviso cubriendo únicamente el caso raro
                # —un JPEG corrupto— mientras el frecuente reseteaba el contador y el vídeo se
                # quedaba congelado para siempre sin una línea de log.
                if not jpeg:
                    raise RuntimeError("captura vacía (página navegando, cerrada o sin responder)")
                raw = await asyncio.to_thread(self._to_raw_rgb, jpeg, (w, h))
                await self.push_frame(OutputImageRawFrame(image=raw, size=(w, h), format="RGB"))
                if fallos:
                    logger.info("el vídeo se recuperó tras {} fotogramas fallidos", fallos)
                fallos = 0
            except Exception as e:  # noqa: BLE001  la página puede navegar entre medias; se reintenta
                # Un fallo suelto es normal y no merece ruido, pero uno SOSTENIDO congela el vídeo
                # en el último fotograma: el cliente ve una pantalla parada mientras el agente narra
                # que está navegando. Mudo era indistinguible de que todo fuera bien.
                fallos += 1
                if fallos == 2 or fallos % 12 == 0:
                    logger.warning(
                        "el vídeo lleva {} fotogramas seguidos fallando ({}): pantalla congelada",
                        fallos,
                        e,
                    )
            # Descontar lo que ha costado el fotograma en vez de dormir el intervalo entero: así el
            # ritmo real se acerca a los fps pedidos en vez de derivar por debajo. Con un SUELO: si
            # un fotograma tarda más que el intervalo (captura lenta bajo carga, justo cuando el
            # audio ya sufre), dormir 0 dispararía la siguiente captura de inmediato y el bucle
            # competiría con las acciones del agente sobre la misma página.
            gastado = time.monotonic() - started
            await asyncio.sleep(max(self._interval * 0.25, self._interval - gastado))
