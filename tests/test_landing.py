from pathlib import Path

import pytest
from playwright.async_api import Page, Route, expect

LANDING = Path(__file__).parents[1] / "live/static/live.html"
MIC_SETTINGS = {
    "echoCancellation": True,
    "noiseSuppression": False,
    "autoGainControl": False,
}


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
        if public:
            await expect(page.locator("#rotateGate")).to_be_visible()
            await page.set_viewport_size({"width": 667, "height": 375})
    body = (await submitted.value).post_data_json["body"]
    if public:
        assert body == {"layout": "desktop"}
    else:
        assert body["briefing"]["tone"] == "Friendly"
        assert body["targetUrl"] == await page.locator("#url").input_value()
        await expect(page.locator("#bf-tone")).to_have_value("Friendly")
    await expect(page.locator("#status")).to_contain_text("Session limit reached")
    await expect(start).to_be_enabled()


@pytest.mark.parametrize("width", [640, 1280])
async def test_public_call_rotation_and_exit(page: Page, width: int) -> None:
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
            canvas.width = window.testWidth;
            canvas.height = window.testWidth * 9 / 16;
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
    requests = []
    await page.evaluate("width => window.testWidth = width", width)
    page.on("request", lambda r: requests.append(r.url) if r.url.endswith("/start") else None)
    await page.locator("#start").click()
    await page.locator("#cancelRotate").click()
    await page.set_viewport_size({"width": 844, "height": 390})
    await expect(page.locator("#start")).to_be_enabled()
    await page.set_viewport_size({"width": 375, "height": 667})
    await page.locator("#start").click()
    await expect(page.locator("#rotateGate")).to_be_visible()
    assert requests == []
    await page.set_viewport_size({"width": 844, "height": 390})
    await expect(page.locator("#callState")).to_have_text("Connecting…")
    assert await page.evaluate("window.options.videoSource") is False
    assert await page.evaluate("window.options.inputSettings.audio.settings") == MIC_SETTINGS
    await page.evaluate("window.connected()")
    await expect(page.locator("#callState")).to_have_text("Connected")
    await page.evaluate("window.draw()")
    await expect(page.locator("#viewer.ready")).to_be_visible()
    await expect(page.locator(".welcome strong")).to_have_text("Sharing my screen")
    await expect(page.locator(".welcome button:visible")).to_have_count(0)
    await expect(page.locator(".welcome")).to_be_visible()
    await page.evaluate("window.events['app-message']({data:{demo:'show_crm'}})")
    if width == 640:
        await expect(page.locator(".welcome")).to_be_visible()
    await expect(page.locator(".welcome")).to_have_count(0)
    await page.wait_for_function("document.querySelector('#screen').clientHeight === 390")
    await page.locator("#more").click()
    assert await page.locator("#pan").evaluate("el => el.scrollWidth > el.clientWidth")
    await page.locator("#fit").click()
    await page.set_viewport_size({"width": 375, "height": 667})
    await expect(page.locator("#rotateGate")).to_be_hidden()
    await expect(page.locator("#screen")).to_be_in_viewport(ratio=0.99)
    await page.wait_for_function(
        """() => {
        const video = document.querySelector('#screen');
        const viewport = video.parentElement;
        return viewport.clientHeight === 375 &&
            video.clientWidth === viewport.clientWidth &&
            Math.abs(video.clientHeight - video.clientWidth * 9 / 16) < 1;
    }""",
        timeout=3000,
    )
    assert await page.locator("#screen").evaluate(
        "el => !el.paused && el.clientWidth > el.clientHeight"
    )
    await page.locator("#mic").click()
    await expect(page.locator("#mic")).to_have_text("Unmute")
    await expect(page.locator("#hangup")).to_be_visible()
    await page.set_viewport_size({"width": 844, "height": 390})
    await expect(page.locator("#rotateGate")).to_be_hidden()
    await page.wait_for_function("document.querySelector('#screen').clientHeight === 390")
    assert requests == ["https://demo.test/start"]
    await page.evaluate("window.events['app-message']({data:{demo:'voice_failed'}})")
    await expect(page.locator("#voiceNotice")).to_be_visible()
    await page.locator("#hangup").click()
    await expect(page.locator("#start")).to_be_enabled()
    assert await page.evaluate("document.querySelector('#screen').srcObject === null")


async def test_desktop_microphone_constraints(page: Page) -> None:
    await page.route("**/*", lambda route: route.abort())
    await page.route("https://demo.test/", lambda route: route.fulfill(path=LANDING))
    await page.route("**/config", lambda route: route.fulfill(json={"publicDemo": True}))
    await page.route(
        "**/start", lambda route: route.fulfill(json={"dailyRoom": "https://room.test/"})
    )
    await page.add_init_script("""
        window.Daily = { createFrame(holder, options) {
            window.options = options;
            window.events = {};
            return {on(name, fn) { window.events[name] = fn }, async join() {}, async destroy() {}};
        }};
    """)
    await page.set_viewport_size({"width": 1440, "height": 900})
    await page.goto("https://demo.test/")
    await page.locator("#start").click()
    await expect(page.locator("#callState")).to_have_text("Connected")
    assert await page.evaluate("window.options.inputSettings.audio.settings") == MIC_SETTINGS
    await expect(page.locator(".welcome")).to_be_visible()
    await expect(page.locator(".welcome button")).to_have_text(["Leave"])
    await page.evaluate("window.events['app-message']({data:{demo:'show_crm'}})")
    await expect(page.locator(".welcome")).to_have_count(0)
