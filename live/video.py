# Publica el navegador headless como el "vídeo" del agente: captura la pantalla y la empuja
# como OutputImageRawFrame para que el transporte (Daily) la envíe como CÁMARA del bot. Así, en
# una sala de videollamada real, VES la web que el agente conduce mientras te habla.
#
# Se coloca en el pipeline justo antes de transport.output(): reenvía el audio del TTS y, en
# paralelo, empuja fotogramas de vídeo a un ritmo bajo (no necesitamos 30 fps para una demo).

import asyncio
import io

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

    async def _stream(self) -> None:
        w, h = self._size
        while True:
            try:
                jpeg = await self._browser.screenshot_jpeg()
                if jpeg:
                    # LANCZOS: la captura viene a 2x (device_scale_factor en browser.py); bajarla a
                    # 720p con un buen filtro es supersampling -> texto nítido, no pixelado.
                    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
                    img = img.resize((w, h), Image.Resampling.LANCZOS)
                    await self.push_frame(
                        OutputImageRawFrame(image=img.tobytes(), size=(w, h), format="RGB")
                    )
            except Exception:  # noqa: BLE001  la página puede estar navegando; reintenta al siguiente ciclo
                pass
            await asyncio.sleep(self._interval)
