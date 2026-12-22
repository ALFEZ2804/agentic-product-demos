from pathlib import Path

import pytest
from playwright.async_api import Page, Route, expect

LANDING = Path(__file__).parents[1] / "live/static/live.html"


@pytest.mark.parametrize("public", [True, False])
async def test_mobile_landing(page: Page, public: bool) -> None:
    async def serve(route: Route) -> None:
        match route.request.url:
            case "https://demo.test/":
                await route.fulfill(path=LANDING)
            case "https://demo.test/config":
                await route.fulfill(json={"publicDemo": public, "requiresCode": not public})
            case "https://demo.test/start":
                await route.fulfill(status=429, json={"detail": "Session limit reached"})
            case _:
                await route.abort()

    await page.route("**/*", serve)
    await page.add_init_script("window.Daily = {}")
    await page.set_viewport_size({"width": 375, "height": 667})
    await page.goto("https://demo.test/")
    start = page.locator("#start")
    await expect(start).to_be_enabled()
    if public:
        await expect(page.locator("#brief")).to_have_count(0)
        await expect(page.locator("#url")).to_be_hidden()
        await expect(start).to_be_in_viewport()
    else:
        await page.locator("summary").click()
        await expect(page.locator("h1")).to_be_in_viewport()
        await page.locator("#bf-tone").fill("Friendly")
        await page.locator("#code").fill("test")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    async with page.expect_request("https://demo.test/start") as submitted:
        await start.click()
    body = (await submitted.value).post_data_json["body"]
    if public:
        assert body == {"layout": "portrait"}
    else:
        assert body["briefing"]["tone"] == "Friendly"
        assert body["targetUrl"] == await page.locator("#url").input_value()
        await expect(page.locator("#bf-tone")).to_have_value("Friendly")
    await expect(page.locator("#status")).to_contain_text("Session limit reached")
    await expect(start).to_be_enabled()


@pytest.mark.parametrize("portrait", [True, False])
async def test_public_call_rotation_and_exit(page: Page, portrait: bool) -> None:
    await page.route("**/*", lambda route: route.abort())
    await page.route("https://demo.test/", lambda route: route.fulfill(path=LANDING))
    await page.route("**/config", lambda route: route.fulfill(json={"publicDemo": True}))
    await page.route(
        "**/start", lambda route: route.fulfill(json={"dailyRoom": "https://room.test/"})
    )
    await page.add_init_script("""
        window.events = {};
        window.Daily = { createCallObject(options) {
            window.options = options;
            const canvas = document.createElement('canvas');
            canvas.width = window.portrait ? 720 : 1280;
            canvas.height = window.portrait ? 1280 : 720;
            const ctx = canvas.getContext('2d');
            const [track] = canvas.captureStream(10).getVideoTracks();
            window.draw = () => ctx.fillRect(0,0,canvas.width,canvas.height);
            let audio = true;
            return {
                localAudio() { return audio },
                setLocalAudio(value) { audio = value },
                participants() { return {bot:{tracks:{video:{persistentTrack:track}}}} },
                on(name, fn) { window.events[name] = fn },
                join() { return new Promise(resolve => window.connected = resolve) },
                async destroy() {}
            };
        }};
    """)
    await page.set_viewport_size({"width": 375, "height": 667})
    await page.goto("https://demo.test/")
    await page.evaluate("value => window.portrait = value", portrait)
    await page.locator("#start").click()
    await expect(page.locator("#callState")).to_have_text("Connecting…")
    assert await page.evaluate("window.options.videoSource") is False
    await page.evaluate("window.connected()")
    await expect(page.locator("#callState")).to_have_text("Connected")
    await page.evaluate("window.draw()")
    if portrait:
        await expect(page.locator("#viewer.ready.portrait")).to_be_visible()
        await expect(page.locator("#overview")).to_be_hidden()
        await page.wait_for_function(
            "document.querySelector('#screen').clientHeight === pan.clientHeight"
        )
        assert await page.locator("#pan").evaluate("el => el.scrollWidth === el.clientWidth")
        await page.locator("#more").click()
        assert await page.locator("#pan").evaluate("el => el.scrollWidth > el.clientWidth")
        await page.locator("#fit").click()
    else:
        await expect(page.locator("#overview")).to_be_visible()
        await page.locator("#fit").click()
        await expect(page.locator("#screen")).to_have_css("width", "375px")
        await page.locator("#overview").click()
        await expect(page.locator("#screen")).to_have_css("width", "1280px")
    await page.locator("#mic").click()
    await expect(page.locator("#mic")).to_have_text("Unmute")
    await page.set_viewport_size({"width": 844, "height": 390})
    await expect(page.locator("#overview")).to_be_hidden()
    await page.wait_for_function("document.querySelector('#screen').clientHeight === 390")
    await page.evaluate("window.events['app-message']({data:{demo:'voice_failed'}})")
    await expect(page.locator("#voiceNotice")).to_be_visible()
    await page.locator("#hangup").click()
    await expect(page.locator("#start")).to_be_enabled()
    assert await page.evaluate("document.querySelector('#screen').srcObject === null")
