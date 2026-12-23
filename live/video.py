import asyncio
import base64
import io
import os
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
from .knowledge import KnowledgeState


class BrowserVideoTrack(FrameProcessor):
    def __init__(
        self,
        browser: LiveBrowser,
        *,
        state: KnowledgeState | None = None,
        size: tuple[int, int] = (1280, 720),
        fps: int | None = None,
        warmup_seconds: float = 0,
    ):
        super().__init__()
        self._browser = browser
        self._state = state
        self._size = size
        raw_fps = (os.getenv("DEMO_VIDEO_FPS") or "").strip()
        if fps is not None:
            rate = fps
        elif raw_fps:
            try:
                rate = int(raw_fps)
            except ValueError:
                logger.warning("DEMO_VIDEO_FPS={!r} no es un entero válido; se usa 30", raw_fps)
                rate = 30
        else:
            rate = 30
        self._interval = 1.0 / max(4, min(30, rate))
        self._latest: str | None = None
        self._available = asyncio.Event()
        self._published = asyncio.Condition()
        self._last_frame = 0.0
        self._warmup_seconds = warmup_seconds
        self._warm_until = 0.0
        self._warm_image: bytes | None = None
        self._first_frame = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._stopping = False
        self._publishing = asyncio.Lock()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame) and self._task is None:
            self._task = asyncio.create_task(self._stream())
        elif isinstance(frame, EndFrame | CancelFrame) and self._task is not None:
            await self.stop_stream()
        await self.push_frame(frame, direction)

    async def stop_stream(self) -> None:
        self._stopping = True
        task, self._task = self._task, None
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    @staticmethod
    def _to_raw_rgb(jpeg: bytes, size: tuple[int, int]) -> bytes:
        with Image.open(io.BytesIO(jpeg)) as image:
            frame = image.resize(size) if image.size != size else image
            return frame.convert("RGB").tobytes()

    async def wait_for_view(self, since: float) -> bool:
        """Espera la publicación en el servidor. El cliente mide la recepción real."""
        if self._last_frame < since:
            # Una vista estática puede no emitir más eventos tras el último cambio.
            jpeg = await self._browser.screenshot_jpeg()
            if jpeg and self._last_frame < since:
                await self._publish(jpeg)
        try:
            async with asyncio.timeout(0.65), self._published:
                await self._published.wait_for(lambda: self._last_frame >= since)
            return True
        except TimeoutError:
            return False

    async def wait_for_warmup(self, *, deadline: float) -> None:
        # La primera captura puede retrasarse si Chromium tarda en abrir la web.
        try:
            await asyncio.wait_for(self._first_frame.wait(), timeout=deadline - time.monotonic())
        except TimeoutError:
            return
        await asyncio.sleep(max(0, min(deadline, self._warm_until) - time.monotonic()))

    async def _stream(self) -> None:
        await self._browser.ready.wait()
        try:
            await self._screencast()
        except Exception as exc:
            if self._stopping:
                return
            logger.warning("screencast unavailable ({}), using JPEG", type(exc).__name__)
            while not self._stopping and self._browser.is_alive:
                if not self._browser.video_ready:
                    await asyncio.sleep(0.2)
                    continue
                jpeg = await self._browser.screenshot_jpeg()
                if jpeg:
                    await self._publish(jpeg)
                else:
                    logger.warning("video capture lost")
                    await asyncio.sleep(0.5)
                await asyncio.sleep(self._interval)

    async def _screencast(self) -> None:
        page = self._browser.page
        cdp = await page.context.new_cdp_session(page)

        async def receive(event: dict) -> None:
            # Una única imagen pendiente incluso si el compositor produce a 60 Hz.
            self._latest = event["data"]
            self._available.set()
            try:
                await asyncio.wait_for(
                    cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]}), 1
                )
            except Exception as exc:
                logger.debug("video ack {}", type(exc).__name__)

        cdp.on("Page.screencastFrame", receive)
        try:
            await asyncio.wait_for(
                cdp.send(
                    "Page.startScreencast",
                    {
                        "format": "jpeg",
                        "quality": 90 if self._warmup_seconds else 80,
                        "maxWidth": self._size[0],
                        "maxHeight": self._size[1],
                        "everyNthFrame": 1,
                    },
                ),
                3,
            )
            deadline = 0.0
            while not self._stopping and self._browser.is_alive:
                try:
                    interval = max(0.1, self._interval) if self._warm_image else 1
                    await asyncio.wait_for(self._available.wait(), interval)
                except TimeoutError:
                    if self._warm_image and time.monotonic() < self._warm_until:
                        # Reutilizar RGB sin volver a capturar ni marcar una vista como nueva.
                        await self._send_rgb(self._warm_image)
                        continue
                    self._warm_image = None
                    # Cuando la vista queda estática, mantener viva la cámara.
                    jpeg = await self._browser.screenshot_jpeg()
                    if jpeg:
                        await self._publish(jpeg)
                    continue
                await asyncio.sleep(max(0, deadline - time.monotonic()))
                deadline = time.monotonic() + self._interval
                self._available.clear()
                if self._latest:
                    await self._publish(base64.b64decode(self._latest))
        finally:
            cdp.remove_listener("Page.screencastFrame", receive)
            try:
                await asyncio.wait_for(cdp.detach(), 2)
            except Exception as exc:
                logger.debug("video detach {}", type(exc).__name__)

    async def _publish(self, jpeg: bytes) -> None:
        async with self._publishing:
            await self._send_image(jpeg)

    async def _send_rgb(self, raw: bytes) -> None:
        await self.push_frame(OutputImageRawFrame(image=raw, size=self._size, format="RGB"))

    async def _send_image(self, jpeg: bytes) -> None:
        raw = await asyncio.to_thread(self._to_raw_rgb, jpeg, self._size)
        await self._send_rgb(raw)
        async with self._published:
            if not self._last_frame:
                self._warm_until = time.monotonic() + self._warmup_seconds
                self._first_frame.set()
                turn = self._state.turn if self._state else 0
                logger.info("turn={} first_video_frame", turn)
            self._last_frame = time.monotonic()
            self._warm_image = raw if self._last_frame < self._warm_until else None
            self._published.notify_all()
