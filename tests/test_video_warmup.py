import asyncio
from unittest.mock import AsyncMock, Mock

from live.video import BrowserVideoTrack


async def test_static_warmup_reuses_first_image_without_faking_a_new_view():
    browser = Mock()
    cdp = Mock()
    cdp.send = AsyncMock()
    browser.page.context.new_cdp_session = AsyncMock(return_value=cdp)
    browser.screenshot_jpeg = AsyncMock(return_value=None)
    track = BrowserVideoTrack(browser, size=(2, 2), warmup_seconds=6)
    track._to_raw_rgb = Mock(return_value=bytes(12))
    track.push_frame = AsyncMock()
    await track._publish(b"first")
    first = track._last_frame

    async def stop_after_repeat(frame):
        track._stopping = True

    track.push_frame.side_effect = stop_after_repeat
    await asyncio.wait_for(track._screencast(), timeout=0.8)
    assert track.push_frame.await_count == 2
    assert track._last_frame == first
    browser.screenshot_jpeg.assert_not_awaited()
    track._to_raw_rgb.assert_called_once()
    track._warm_until = first
    await asyncio.wait_for(track.wait_for_warmup(deadline=first + 12), timeout=0.2)
    await track._publish(b"next")
    assert track._warm_image is None
