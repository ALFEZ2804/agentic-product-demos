from pathlib import Path

import pytest
from playwright.async_api import Page, Route, expect

LANDING = Path(__file__).parents[1] / "live/static/live.html"
MIC_SETTINGS = {
    "echoCancellation": True,
    "noiseSuppression": True,
    "autoGainControl": True,
    "voiceIsolation": False,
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
    await page.add_init_script("""
        Object.defineProperty(navigator, 'userAgent', {value:'Android Chrome/140.0 Mobile'});
        window.Daily = {};
    """)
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
    payload = (await submitted.value).post_data_json
    assert isinstance(payload, dict)
    body = payload["body"]
    if public:
        assert body == {"layout": "desktop"}
    else:
        assert body["briefing"]["tone"] == "Friendly"
        assert body["targetUrl"] == await page.locator("#url").input_value()
        await expect(page.locator("#bf-tone")).to_have_value("Friendly")
    await expect(page.locator("#status")).to_contain_text("Session limit reached")
    await expect(start).to_be_enabled()
    await expect(page.locator("#startMuted")).to_be_enabled()


async def test_unsupported_browser_does_not_create_room(page: Page) -> None:
    await page.route("**/*", lambda route: route.abort())
    await page.route("https://demo.test/", lambda route: route.fulfill(path=LANDING))
    await page.route("**/config", lambda route: route.fulfill(json={"publicDemo": True}))
    await page.add_init_script("window.Daily = {supportedBrowser: () => ({supported:false})}")
    await page.goto("https://demo.test/")
    starts: list[str] = []
    page.on("request", lambda r: starts.append(r.url) if r.url.endswith("/start") else None)
    await page.locator("#start").click()
    await expect(page.locator("#status")).to_contain_text("WebRTC")
    await expect(page.locator("#start")).to_be_enabled()
    assert not starts


@pytest.mark.parametrize(
    ("width", "muted", "denied"), [(640, True, False), (1280, False, False), (1280, False, True)]
)
async def test_public_call_rotation_and_exit(
    page: Page, width: int, muted: bool, denied: bool
) -> None:
    await page.route("**/*", lambda route: route.abort())
    await page.route("https://demo.test/", lambda route: route.fulfill(path=LANDING))
    await page.route("**/config", lambda route: route.fulfill(json={"publicDemo": True}))
    await page.route(
        "**/start", lambda route: route.fulfill(json={"dailyRoom": "https://room.test/"})
    )
    await page.add_init_script("""
        Object.defineProperty(navigator, 'userAgent', {value:'Android Chrome/140.0 Mobile'});
        window.events = {};
        window.Daily = { createCallObject(options) {
            window.options = options;
            const canvas = document.createElement('canvas');
            canvas.width = window.testWidth;
            canvas.height = window.testWidth * 9 / 16;
            const ctx = canvas.getContext('2d');
            const [track] = canvas.captureStream(10).getVideoTracks();
            window.draw = () => ctx.fillRect(0,0,canvas.width,canvas.height);
            window.sendHD = () => {
                canvas.width = 1280;
                canvas.height = 720;
                window.draw();
            };
            window.messages = [];
            const output = new AudioContext().createMediaStreamDestination();
            const [audioTrack] = output.stream.getAudioTracks();
            const ended = audioTrack.clone();
            ended.stop();
            let audio = !options.startAudioOff;
            return {
                localAudio() { return audio },
                setLocalAudio(value, opts) {
                    if (!value) window.released = opts?.forceDiscardTrack;
                    audio = value;
                },
                participants() { return {bot:{tracks:{
                    video:{persistentTrack:track},
                    audio:{persistentTrack:ended,track:audioTrack}
                }}} },
                on(name, fn) { window.events[name] = fn },
                sendAppMessage(data) { messages.push(data) },
                join(opts) {
                    window.joinOptions = opts;
                    if (window.denyMic) {
                        audio = false;
                        window.events['camera-error']();
                    }
                    return new Promise(resolve => window.connected = resolve);
                },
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
    await page.evaluate("deny => window.denyMic = deny", denied)
    await page.locator("#startMuted").set_checked(muted)
    await page.locator("#start").click()
    await expect(page.locator("#rotateGate")).to_be_visible()
    assert requests == []
    await page.set_viewport_size({"width": 844, "height": 390})
    await expect(page.locator("#callState")).to_have_text("Connecting…")
    assert await page.evaluate("window.options.videoSource") is False
    assert await page.evaluate("window.options.startAudioOff") is muted
    assert await page.evaluate("window.joinOptions.startAudioOff") is muted
    assert await page.evaluate("window.options.inputSettings.audio.settings") == MIC_SETTINGS
    await page.evaluate("window.connected()")
    await expect(page.locator("#callState")).to_have_text("Connected")
    await expect(page.locator("#mic")).to_have_text("Unmute" if muted or denied else "Mute")
    if muted or denied:
        await expect(page.locator(".welcome p")).to_contain_text("mic is off")
        if denied:
            await expect(page.locator("#voiceNotice")).to_contain_text("Mic unavailable")
        await page.locator("#mic").click()
        await expect(page.locator("#voiceNotice")).to_be_empty()
        await expect(page.locator(".welcome p")).to_contain_text("You can speak")
    await page.evaluate(
        "window.streamBeforeRotation = document.querySelector('#speaker').srcObject"
    )
    assert await page.evaluate(
        "window.streamBeforeRotation.getAudioTracks()[0].readyState === 'live'"
    )
    await page.evaluate("window.draw()")
    await expect(page.locator("#viewer.ready")).to_be_visible()
    await expect(page.locator(".welcome strong")).to_have_text("Sharing my screen")
    await expect(page.locator(".welcome button:visible")).to_have_count(0)
    await expect(page.locator(".welcome")).to_be_visible()
    assert await page.evaluate("messages") == []
    await page.evaluate("window.events['app-message']({data:{demo:'show_crm'}})")
    if width == 640:
        await expect(page.locator(".preview")).to_be_visible()
        assert await page.evaluate("messages") == []
        await page.evaluate("sendHD()")
    await expect(page.locator(".welcome")).to_have_count(0)
    assert await page.evaluate("messages") == [{"demo": "screen_visible"}]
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
    assert await page.evaluate("window.released") is True
    await page.evaluate("""() => {
        const notice = document.querySelector('#voiceNotice');
        notice.textContent = 'Screen unavailable. Leave the call and try again.';
        window.events['camera-error']();
        document.querySelector('#screen').dispatchEvent(new Event('playing'));
    }""")
    await expect(page.locator("#voiceNotice")).to_contain_text("Mic unavailable")
    await page.locator("#mic").click()
    await expect(page.locator("#mic")).to_have_text("Mute")
    await expect(page.locator("#voiceNotice")).to_be_empty()
    assert await page.evaluate(
        "document.querySelector('#speaker').srcObject === window.streamBeforeRotation"
    )
    await expect(page.locator("#hangup")).to_be_visible()
    await page.set_viewport_size({"width": 844, "height": 390})
    await expect(page.locator("#rotateGate")).to_be_hidden()
    await page.wait_for_function("document.querySelector('#screen').clientHeight === 390")
    assert requests == ["https://demo.test/start"]
    await page.evaluate("window.events['app-message']({data:{demo:'voice_failed'}})")
    await page.evaluate("window.events['camera-error']()")
    await expect(page.locator("#voiceNotice")).to_contain_text("Voice unavailable")
    await page.locator("#hangup").click()
    await expect(page.locator("#start")).to_be_enabled()
    assert await page.evaluate("document.querySelector('#screen').srcObject === null")
    assert await page.evaluate("document.querySelector('#speaker').srcObject === null")


@pytest.mark.parametrize(
    ("debug", "user_agent"),
    [
        ("off", "Firefox/140.0"),
        ("on", "Version/18.0 Safari/605.1.15"),
        ("unavailable", "Android 15 Chrome/140.0"),
        ("remote", "Chrome/109.0"),
    ],
)
async def test_prebuilt_microphone_constraints(page: Page, debug: str, user_agent: str) -> None:
    await page.route("**/*", lambda route: route.abort())
    host = "demo.test" if debug == "remote" else "localhost"
    url = f"https://{host}/" + ("?audioDebug=1" if debug != "off" else "")
    await page.route(url, lambda route: route.fulfill(path=LANDING))
    await page.route("**/config", lambda route: route.fulfill(json={"publicDemo": True}))
    await page.route(
        "**/start", lambda route: route.fulfill(json={"dailyRoom": "https://room.test/"})
    )
    await page.add_init_script(
        f"Object.defineProperty(navigator, 'userAgent', {{value:'{user_agent}'}})"
    )
    if user_agent == "Chrome/109.0":
        await page.add_init_script("delete AudioContext.prototype.setSinkId")
    await page.add_init_script("""
        window.Daily = { createFrame(holder, options) {
            window.options = options;
            window.cameraState = 'loading';
            window.reports = [];
            window.events = {};
            window.muteCalls = [];
            return {on(name, fn) { window.events[name] = fn },
                async join(opts) {
                    window.joinOptions = opts;
                    window.audioOn = !opts.startAudioOff;
                    window.events['joined-meeting']();
                },
                localAudio() { return window.audioOn },
                participants() {
                    return {bot:{tracks:{video:{state:window.cameraState}}}};
                },
                setLocalAudio(value, opts) { window.muteCalls.push([value, opts]) },
                async destroy() {},
                async getNetworkStats() {
                    if (window.unavailable) throw Error();
                    return {stats:{latest:{audioRecvPacketLoss:0, audioRecvJitter:0.03, extra:1}}};
                },
                sendAppMessage(data) { window.reports.push(data) }
            };
        }};
    """)
    await page.set_viewport_size({"width": 600 if "Firefox" in user_agent else 1440, "height": 900})
    await page.goto(url)
    if debug == "unavailable":
        await page.evaluate("window.unavailable = true")
    muted = debug == "off"
    await page.locator("#startMuted").set_checked(muted)
    await page.locator("#start").click()
    await expect(page.locator("#callState")).to_have_text("Connected")
    assert await page.evaluate("window.options.startAudioOff") is muted
    assert await page.evaluate("window.joinOptions.startAudioOff") is muted
    assert await page.evaluate("window.options.inputSettings.audio.settings") == MIC_SETTINGS
    expected = []
    if debug == "on":
        expected = [{"demo": "audio_diagnostics", "loss": 0, "jitter": 0.03}]
    elif debug == "unavailable":
        expected = [{"demo": "audio_diagnostics", "loss": None, "jitter": None}]
    assert await page.evaluate("window.reports") == expected
    await expect(page.locator(".welcome")).to_be_visible()
    await expect(page.locator(".welcome button:visible")).to_have_text(["Leave"])
    await page.evaluate("window.events['app-message']({data:{demo:'show_crm'}})")
    await expect(page.locator(".welcome")).to_be_visible()
    assert not await page.evaluate("reports.some(r => r.demo === 'screen_visible')")
    await page.evaluate("""() => {
        window.cameraState = 'playable';
        events['participant-updated']({participant:{local:false}});
    }""")
    await expect(page.locator(".welcome")).to_have_count(0)
    assert await page.evaluate("reports.at(-1)") == {"demo": "screen_visible"}
    await page.evaluate("""() => {
        const update = local => window.events['participant-updated']({participant: {local}});
        update(true);
        window.audioOn = true;
        update(true);
        window.audioOn = false;
        update(false);
    }""")
    assert await page.evaluate("window.muteCalls") == []
    await page.evaluate("""() => {
        for (const active of [false, false, true, false]) {
            window.audioOn = active;
            window.events['participant-updated']({participant: {local:true}});
        }
    }""")
    assert await page.evaluate("window.muteCalls") == [[False, {"forceDiscardTrack": True}]] * 2


async def open_chromium_call(page: Page, *, public: bool = True) -> None:
    await page.route("**/*", lambda route: route.abort())
    await page.route("https://demo.test/", lambda route: route.fulfill(path=LANDING))
    await page.route("**/config", lambda route: route.fulfill(json={"publicDemo": public}))
    await page.route(
        "**/start", lambda route: route.fulfill(json={"dailyRoom": "https://room.test/"})
    )
    await page.add_init_script("""
        Object.defineProperty(navigator, 'userAgent', {value: 'Windows NT 10.0 Chrome/140.0'});
        const NativeContext = window.AudioContext;
        const sender = new NativeContext().createMediaStreamDestination();
        window.nextTrack = () => sender.stream.getAudioTracks()[0].clone();
        window.remote = {audio:{track:nextTrack()}};
        window.messages = [];
        window.historyLog = [];
        const request = window.fetch;
        window.fetch = (...args) => {
            if (args[0] === '/start') historyLog.push('start');
            return request(...args);
        };
        window.AudioContext = class extends NativeContext {
            constructor(options) {
                super(options);
                historyLog.push(options.latencyHint);
                window.output = this;
            }
            resume() {
                historyLog.push('resume');
                return super.resume();
            }
            createMediaStreamSource(stream) {
                if (window.failSource) throw Error('unavailable');
                const node = super.createMediaStreamSource(stream);
                const connect = node.connect.bind(node);
                node.connect = target => {
                    if (target === this.destination) historyLog.push('output');
                    return connect(target);
                };
                const disconnect = node.disconnect.bind(node);
                node.disconnect = () => { historyLog.push('disconnect'); disconnect() };
                historyLog.push('source');
                return node;
            }
            close() { historyLog.push('close'); return super.close() }
        };
        window.Daily = {createCallObject(options) {
            window.options = options;
            window.events = {};
            let audio = !options.startAudioOff;
            return {
                on(name, fn) { events[name] = fn },
                sendAppMessage(data) { messages.push(data) },
                participants() { return {bot: {tracks:remote}} },
                localAudio() { return audio },
                setLocalAudio(value, opts) { audio = value; window.released = opts },
                async join() {
                    if (window.waitForJoin) await new Promise(r => window.joined = r);
                },
                async destroy() {
                    historyLog.push('destroy');
                    if (window.waitForDestroy) await new Promise(r => window.destroyed = r);
                }
            };
        }};
    """)
    await page.goto("https://demo.test/")


@pytest.mark.parametrize(("width", "public"), [(1440, True), (1024, False)])
async def test_chromium_playback_lifecycle(page: Page, width: int, public: bool) -> None:
    await page.set_viewport_size({"width": width, "height": 800})
    await open_chromium_call(page, public=public)
    await page.locator("#start").click()
    await expect(page.locator("#callState")).to_have_text("Connected")
    await expect(page.locator("#viewer")).to_be_visible()
    await expect(page.locator("#fullscreen")).to_be_in_viewport()
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert await page.evaluate("window.options.inputSettings.audio.settings") == MIC_SETTINGS
    assert await page.evaluate("historyLog") == ["playback", "resume", "start", "source", "output"]
    await page.wait_for_function("output.state === 'running' && !speaker.paused")
    assert await page.evaluate("speaker.muted && speaker.volume === 0")
    assert await page.evaluate(
        "document.getAnimations().every(a => a.playState !== 'running' || "
        "a.effect.getTiming().iterations !== Infinity)"
    )
    await page.locator("#mic").click()
    assert await page.evaluate("window.released") == {"forceDiscardTrack": True}
    await page.evaluate("output.suspend()")
    listen = page.locator("#listen")
    await expect(listen).to_be_visible()
    await page.evaluate("""() => {
        output.resume = () => new Promise(() => historyLog.push('blocked'));
    }""")
    await listen.click()
    assert await page.evaluate("historyLog.at(-1)") == "blocked"
    await expect(listen).to_be_disabled()
    await expect(listen).to_be_enabled(timeout=3000)
    await expect(listen).to_be_visible()
    await page.evaluate("delete output.resume")
    await listen.click()
    await expect(listen).to_be_hidden()
    assert await page.evaluate("output.state") == "running"
    await page.evaluate("""() => {
        remote.audio.track = nextTrack();
        events['track-started']();
        events['participant-updated']();
        remote.audio.state = 'off';
        events['track-stopped']();
    }""")
    assert await page.evaluate("historyLog.slice(-4)") == [
        "disconnect",
        "source",
        "output",
        "disconnect",
    ]
    assert await page.evaluate("!speaker.srcObject && !speaker.muted && speaker.volume === 1")
    await page.evaluate("window.waitForDestroy = true")
    await page.locator("#hangup").click()
    await expect(page.locator("#start")).to_be_disabled()
    assert await page.evaluate("output.state") == "running"
    await page.evaluate("window.destroyed()")
    await expect(page.locator("#start")).to_be_enabled()
    assert await page.evaluate("historyLog.slice(-2)") == ["destroy", "close"]
    assert await page.evaluate("output.state") == "closed"


async def test_chromium_start_failure_closes_context(page: Page) -> None:
    await open_chromium_call(page)
    await page.route("**/start", lambda route: route.fulfill(status=429, json={"detail": "Busy"}))
    await page.locator("#start").click()
    await expect(page.locator("#status")).to_contain_text("Busy")
    await expect(page.locator("#start")).to_be_enabled()
    assert await page.evaluate("historyLog") == ["playback", "resume", "start", "close"]


async def test_chromium_cancel_join_then_native_fallback(page: Page) -> None:
    await page.set_viewport_size({"width": 375, "height": 667})
    await open_chromium_call(page)
    await page.evaluate("window.waitForJoin = true")
    await page.locator("#start").click()
    await page.locator("#hangup").click()
    await expect(page.locator("#start")).to_be_enabled()
    assert await page.evaluate("output.state") == "closed"
    await page.evaluate("""() => {
        window.staleEvents = events;
        window.waitForJoin = false;
        window.failSource = true;
    }""")
    await page.locator("#start").click()
    await expect(page.locator("#callState")).to_have_text("Connected")
    await page.evaluate("window.joined(); staleEvents['left-meeting']()")
    await expect(page.locator(".welcome")).to_have_count(1)
    await page.wait_for_function("!speaker.paused && output.state === 'closed'")
    assert await page.evaluate("!speaker.muted && speaker.volume === 1")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await expect(page.locator("#listen")).to_be_hidden()
    await page.evaluate("""() => {
        speaker.pause();
        speaker.play = () => new Promise(() => {});
    }""")
    listen = page.locator("#listen")
    await listen.click()
    await expect(listen).to_be_disabled()
    await expect(listen).to_be_enabled(timeout=3000)
    await page.evaluate("delete speaker.play")
    await listen.click()
    await expect(listen).to_be_hidden()
    assert await page.evaluate("!speaker.paused")
    await page.locator("#hangup").click()
    await expect(page.locator("#start")).to_be_enabled()


async def test_chromium_stuck_destroy_prevents_second_room(page: Page) -> None:
    await open_chromium_call(page)
    await page.clock.install()
    await page.locator("#start").click()
    await expect(page.locator("#callState")).to_have_text("Connected")
    await page.evaluate("window.waitForDestroy = true")
    await page.locator("#hangup").click()
    await page.clock.fast_forward(5100)
    await expect(page.locator("#status")).to_contain_text("Refresh")
    await expect(page.locator("#start")).to_be_disabled()
    assert await page.evaluate("output.state") == "closed"


@pytest.mark.parametrize("preview", [False, True])
async def test_private_screen_waits_for_hd_or_explicit_preview(page: Page, preview: bool) -> None:
    await open_chromium_call(page, public=False)
    await page.clock.install()
    await page.evaluate("""() => {
        const canvas = document.createElement('canvas');
        const context = canvas.getContext('2d');
        window.drawScreen = width => {
            canvas.width = width;
            canvas.height = width * 9 / 16;
            context.fillRect(0, 0, canvas.width, canvas.height);
        };
        drawScreen(320);
        remote.video = {track: canvas.captureStream(30).getVideoTracks()[0]};
    }""")
    await page.locator("#start").click()
    await expect(page.locator(".welcome")).to_be_visible()
    await page.evaluate("drawScreen(320)")
    await expect(page.locator("#viewer.ready")).to_be_visible()
    await page.evaluate("events['app-message']({data:{demo:'show_crm'}})")
    await page.clock.fast_forward(13000)
    await expect(page.locator(".preview")).to_be_visible()
    assert await page.evaluate("messages") == []
    if preview:
        await page.evaluate("events['app-message']({data:{demo:'voice_failed'}})")
        await expect(page.locator("#voiceNotice")).to_contain_text("Voice unavailable")
        await page.locator(".preview").click()
    else:
        await page.evaluate("drawScreen(1280)")
        await page.wait_for_function("document.querySelector('#screen').videoWidth === 1280")
    await expect(page.locator(".welcome")).to_have_count(0)
    assert await page.evaluate("messages") == [{"demo": "screen_visible"}]
    if preview:
        for _ in range(3):
            await page.clock.fast_forward(1600)
        await expect(page.locator("#retryScreen")).to_be_visible()
        await page.locator("#retryScreen").click()
        assert await page.evaluate("messages.length") == 4
    await page.evaluate("events['app-message']({data:{demo:'screen_confirmed'}})")
    await page.clock.fast_forward(2000)
    await expect(page.locator("#retryScreen")).to_be_hidden()
    assert await page.evaluate("messages.length") == (4 if preview else 1)
    await page.evaluate("""() => {
        remote.video.state = 'off';
        events['track-stopped']();
        events['camera-error']();
    }""")
    assert await page.evaluate("messages.at(-1)") == {"demo": "screen_hidden"}
    assert await page.evaluate("!document.querySelector('#screen').srcObject")
    await page.clock.fast_forward(21000)
    await expect(page.locator(".welcome strong")).to_contain_text("Screen unavailable")
    await expect(page.locator("#voiceNotice")).to_contain_text(
        "Voice unavailable" if preview else "Mic unavailable"
    )
    await page.locator("#hangup").click()
