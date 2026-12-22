"""Code-free access to the portfolio CRM with bounded sessions."""

import asyncio
import os
from collections import deque
from time import monotonic, time
from typing import Literal
from urllib.parse import urlparse

from aiohttp import ClientSession, ClientTimeout
from fastapi import BackgroundTasks, HTTPException, Request
from loguru import logger
from pipecat.runner.daily import configure
from pipecat.runner.types import DailyRunnerArguments
from pipecat.transports.daily.utils import DailyMeetingTokenProperties, DailyRoomProperties
from pydantic import BaseModel, Field, ValidationError

from engine.executor import _origin
from live.safety import is_safe_target

SESSION_SECONDS = 180
START_LIMIT = 8
START_WINDOW_SECONDS = 30 * 24 * 60 * 60
MAX_REQUEST_BYTES = 8192


class PublicDemoBody(BaseModel):
    layout: Literal["desktop", "portrait"] = "desktop"
    targetUrl: str | None = Field(default=None, max_length=2048)


class PublicDemoStart(BaseModel):
    body: PublicDemoBody


class PublicDemo:
    def __init__(self, target_url: str) -> None:
        if os.environ.get("DAILY_ROOM_URL"):
            raise RuntimeError("The public demo must create a short-lived Daily room per call")
        if not is_safe_target(target_url):
            raise RuntimeError("The public demo requires a valid LIVE_TARGET_URL")
        parsed = urlparse(target_url)
        if parsed.scheme != "https" or parsed.username or parsed.password:
            raise RuntimeError("The public demo target must use HTTPS without credentials")
        self.target_url = target_url
        self.origin: str = _origin(target_url)
        self._starts: deque[float] = deque()
        self._active = False

    async def start_from_request(
        self, request: Request, background_tasks: BackgroundTasks
    ) -> dict[str, str]:
        # Pipecat's generic request-validation handler logs the raw body.
        raw = bytearray()
        try:
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
                        raise HTTPException(413, "The demo request is too large.")
                    raw.extend(chunk)
            payload = PublicDemoStart.model_validate_json(raw)
        except ValidationError:
            raise HTTPException(400, "Invalid demo request.") from None
        except TimeoutError:
            raise HTTPException(408, "The demo request took too long to arrive.") from None
        return await self.start(payload, background_tasks)

    async def start(
        self, payload: PublicDemoStart, background_tasks: BackgroundTasks
    ) -> dict[str, str]:
        # Older clients still send the URL. Only accept the configured entry point.
        if payload.body.targetUrl is not None and payload.body.targetUrl != self.target_url:
            raise HTTPException(400, "The public demo opens the configured sample CRM.")
        if self._active:
            raise HTTPException(429, "A demo is already running. Try again in a few minutes.")
        now = monotonic()
        while self._starts and now - self._starts[0] >= START_WINDOW_SECONDS:
            self._starts.popleft()
        if len(self._starts) >= START_LIMIT:
            raise HTTPException(429, "The public demo has reached its session limit.")
        self._starts.append(now)
        self._active = True
        prepared = False
        expires_at = int(time()) + SESSION_SECONDS
        try:
            async with (
                asyncio.timeout(12),
                ClientSession(timeout=ClientTimeout(total=10)) as session,
            ):
                try:
                    room = await configure(
                        session,
                        room_properties=DailyRoomProperties(
                            exp=expires_at,
                            eject_at_room_exp=True,
                            max_participants=2,
                            start_video_off=True,
                        ),
                        token_properties=DailyMeetingTokenProperties(exp=expires_at),
                    )
                except Exception as error:
                    # The pinned Daily helper raises plain Exception for API failures.
                    raise RuntimeError("Daily rejected room setup") from error
            args = DailyRunnerArguments(
                room_url=room.room_url,
                token=room.token,
                # Never forward host instructions from a public client, including older UIs.
                body={"targetUrl": self.target_url, "layout": payload.body.layout},
            )
            background_tasks.add_task(self._run, args)
            prepared = True
            return {"dailyRoom": room.room_url}
        except (TimeoutError, RuntimeError) as error:
            logger.warning("Public demo room setup failed ({})", type(error).__name__)
            raise HTTPException(502, "The demo room could not be opened.") from error
        finally:
            if not prepared:
                self._active = False

    async def _run(self, args: DailyRunnerArguments) -> None:
        try:
            from live.bot import bot

            async with asyncio.timeout(SESSION_SECONDS):
                await bot(args, allowed_origin=self.origin)
        except TimeoutError:
            logger.info("Public demo session reached its time limit")
        finally:
            self._active = False
