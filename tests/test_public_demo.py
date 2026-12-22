from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import BackgroundTasks, HTTPException

from live.browser import LiveBrowser
from live.public_demo import START_LIMIT, PublicDemo, PublicDemoStart

CRM_URL = "https://crm.example.com/"


def _start_for(url: str) -> PublicDemoStart:
    return PublicDemoStart.model_validate({"body": {"targetUrl": url}})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url", ["https://another.example.com/", CRM_URL + "missing", CRM_URL + "?q=x"]
)
async def test_public_start_only_uses_the_configured_url(monkeypatch, url):
    configure = AsyncMock()
    monkeypatch.setattr("live.public_demo.configure", configure)
    demo = PublicDemo(CRM_URL)

    with pytest.raises(HTTPException) as error:
        await demo.start(_start_for(url), BackgroundTasks())

    assert error.value.status_code == 400
    configure.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [{}, {"layout": "portrait", "briefing": {"tone": "friendly"}}])
async def test_public_room_only_forwards_crm_and_caps_room_size(monkeypatch, body):
    configure = AsyncMock(
        return_value=SimpleNamespace(room_url="https://call.example.com", token="test")
    )
    monkeypatch.setattr("live.public_demo.configure", configure)
    demo = PublicDemo(CRM_URL)

    tasks = BackgroundTasks()
    request = PublicDemoStart.model_validate({"body": body})
    result = await demo.start(request, tasks)
    assert tasks.tasks[0].args[0].body == {
        "targetUrl": CRM_URL,
        "layout": body.get("layout", "desktop"),
    }
    with pytest.raises(HTTPException) as error:
        await demo.start(_start_for(CRM_URL), BackgroundTasks())

    assert result == {"dailyRoom": "https://call.example.com"}
    assert error.value.status_code == 429
    assert configure.await_count == 1
    room_properties = configure.await_args.kwargs["room_properties"]
    assert room_properties.eject_at_room_exp and room_properties.max_participants == 2


@pytest.mark.asyncio
async def test_public_start_stops_after_the_configured_quota(monkeypatch):
    configure = AsyncMock(side_effect=RuntimeError("test provider failure"))
    monkeypatch.setattr("live.public_demo.configure", configure)
    demo = PublicDemo(CRM_URL)

    for _ in range(START_LIMIT):
        with pytest.raises(HTTPException) as error:
            await demo.start(_start_for(CRM_URL), BackgroundTasks())
        assert error.value.status_code == 502

    with pytest.raises(HTTPException) as error:
        await demo.start(_start_for(CRM_URL), BackgroundTasks())
    assert error.value.status_code == 429
    assert configure.await_count == START_LIMIT


@pytest.mark.asyncio
async def test_public_browser_does_not_follow_redirects():
    browser = LiveBrowser(allowed_origin=CRM_URL.rstrip("/"))
    route = SimpleNamespace(
        request=SimpleNamespace(url=CRM_URL, method="GET"),
        fetch=AsyncMock(return_value=SimpleNamespace(status=302)),
        abort=AsyncMock(),
        fulfill=AsyncMock(),
    )

    await browser._guard_request(route)

    route.fetch.assert_awaited_once_with(max_redirects=0, timeout=8000)
    route.abort.assert_awaited_once()
    route.fulfill.assert_not_awaited()
