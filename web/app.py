# Interfaz web en dos fases:
#   1) GENERAR: se abre la web, se explora y la IA produce un "journey" (lista de pasos:
#      cada clic + lo que narra el agente). No se retransmite el navegador; solo el progreso.
#   2) REPRODUCIR: se ejecuta ESE journey sobre un navegador headless con vídeo (CDP
#      screencast) + narración + resultado (ok/fallo) de cada paso.
# El motor es GENÉRICO: funciona con la URL que se le dé.

import asyncio
import base64
import contextlib
import logging
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from playwright.async_api import async_playwright

from engine.cursor import CURSOR_SCRIPT
from engine.executor import _origin, execute_on_page
from engine.explorer import explore_on_page
from engine.planner import plan_demo
from voice import tts

load_dotenv()  # carga ANTHROPIC/ELEVENLABS keys del .env; los clientes se crean de forma perezosa

log = logging.getLogger("demo_pilot")

app = FastAPI()
STATIC = Path(__file__).parent / "static"
AUTH = "auth_state.json" if os.path.exists("auth_state.json") else None
FRAME_MIN_INTERVAL = 0.07  # ~14 fps máx al cliente
TTS_TIMEOUT = 20.0  # s por síntesis: una conexión colgada de ElevenLabs no debe bloquear la demo
SEND_TIMEOUT = 15.0  # s por envío al WS: un cliente medio-caído no debe congelar la demo entera


@app.get("/")
async def index():
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))


def _norm(url):
    url = (url or "").strip()
    if url and not url.startswith("http"):
        url = "https://" + url
    return url


# --- Fase 1: generar el journey (explorar + planificar) ---
@app.websocket("/ws/generate")
async def ws_generate(ws: WebSocket):
    await ws.accept()
    try:
        req = await ws.receive_json()
        url = _norm(req.get("url"))
        if not url:
            await ws.send_json({"type": "error", "text": "Enter a URL."})
            return
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            ctx = await browser.new_context(
                viewport={"width": 1280, "height": 800}, storage_state=AUTH
            )
            page = await ctx.new_page()
            try:
                await ws.send_json({"type": "status", "text": "Opening and exploring the site…"})
                explored = await explore_on_page(page, url)
                await ws.send_json({"type": "status", "text": "Generating the journey with AI…"})
                plan = await plan_demo(explored["pages"], explored.get("shots"))
                await ws.send_json({
                    "type": "journey",
                    "url": url,
                    "app_name": plan.get("app_name"),
                    "app_purpose": plan.get("app_purpose"),
                    "sections": plan.get("sections", []),
                    "steps": plan.get("demo_script", []),
                })
            finally:
                await browser.close()
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        log.exception("error en el handler de WebSocket")
        with contextlib.suppress(Exception):
            await ws.send_json({"type": "error", "text": str(e)})


# --- Fase 2: reproducir el journey ya generado ---
@app.websocket("/ws/play")
async def ws_play(ws: WebSocket):
    await ws.accept()
    try:
        req = await ws.receive_json()
        url = _norm(req.get("url"))
        steps = req.get("steps") or []
        if not url or not steps:
            await ws.send_json({"type": "error", "text": "Missing the URL or the journey steps."})
            return
        await run_play(url, steps, ws)
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        log.exception("error en el handler de WebSocket")
        with contextlib.suppress(Exception):
            await ws.send_json({"type": "error", "text": str(e)})


async def run_play(url, steps, ws):
    # Un solo WebSocket lo escriben dos productores (frames del screencast + narración/
    # resultados). Starlette NO serializa envíos concurrentes -> lock para no solaparlos.
    send_lock = asyncio.Lock()

    async def send(msg):
        # wait_for: un cliente medio-caído (socket que ni escribe ni falla) no debe bloquear el lock
        # —y con él a TODOS los productores (frames + narración)— de forma indefinida.
        async with send_lock:
            await asyncio.wait_for(ws.send_json(msg), timeout=SEND_TIMEOUT)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 800}, storage_state=AUTH
        )
        page = await ctx.new_page()
        await page.add_init_script(CURSOR_SCRIPT)

        cdp = await ctx.new_cdp_session(page)
        last = {"t": 0.0}
        frame_tasks = set()  # guardamos las tasks de frames (si no, el GC puede matarlas)

        async def on_frame(params):
            now = time.monotonic()
            if now - last["t"] >= FRAME_MIN_INTERVAL:
                last["t"] = now
                with contextlib.suppress(Exception):
                    await send({"type": "frame", "data": params["data"]})
            with contextlib.suppress(Exception):
                await cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})

        def _spawn_frame(params):
            t = asyncio.create_task(on_frame(params))
            frame_tasks.add(t)
            t.add_done_callback(frame_tasks.discard)

        cdp.on("Page.screencastFrame", lambda params: _spawn_frame(params))

        audios: dict[int, str] = {}  # {paso: mp3 base64}; se rellena antes de ejecutar

        # Pre-sintetiza en PARALELO el audio de cada narración (mientras la página carga), con
        # concurrencia acotada para no chocar con el límite del free tier de ElevenLabs.
        async def _pre_synth():
            sem = asyncio.Semaphore(3)

            async def one(i, step):
                text = step.get("narration") or ""
                if not text:
                    return i, None
                async with sem:
                    try:
                        audio = await asyncio.wait_for(tts.synth(text), timeout=TTS_TIMEOUT)
                        return i, base64.b64encode(audio).decode()
                    except asyncio.CancelledError:
                        raise  # cancelación normal (el cliente se va): no la traguemos
                    except Exception:  # noqa: BLE001
                        log.exception("fallo sintetizando la narración del paso %d", i)
                        return i, None

            return dict(await asyncio.gather(*(one(i, s) for i, s in enumerate(steps))))

        # emit: reenvía el mensaje del executor y, si es una narración, manda su audio y ESPERA
        # a que se hable antes de que se ejecute la acción (voz -> acción, sincronizado).
        async def emit(msg):
            await send(msg)
            if msg.get("type") == "narration":
                data = audios.get(msg.get("i"))
                if data:
                    await send({"type": "audio", "i": msg.get("i"), "data": data})
                await asyncio.sleep(tts.estimate_seconds(msg.get("text") or ""))

        synth_task = None
        try:
            await cdp.send("Page.startScreencast", {
                "format": "jpeg", "quality": 50, "maxWidth": 960, "maxHeight": 600,
                "everyNthFrame": 1,
            })
            await send({"type": "status", "text": "Preparing the voice and the demo…"})
            synth_task = asyncio.create_task(_pre_synth())  # TTS en paralelo con la carga
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(1000)
            try:
                audios.update(await synth_task)  # si el TTS falla, la demo sigue sin voz
            except Exception:  # noqa: BLE001
                log.exception("fallo en la pre-síntesis de audios")
            await send({"type": "status", "text": "Playing the demo…"})
            await execute_on_page(page, {"demo_script": steps}, _origin(url), emit=emit)
            await send({"type": "status", "text": "Demo finished."})
            await send({"type": "done"})
        except Exception as e:  # noqa: BLE001
            await send({"type": "error", "text": str(e)})
        finally:
            pending = [t for t in frame_tasks if not t.done()]  # envíos de frames en vuelo
            if synth_task and not synth_task.done():  # pre-síntesis aún viva
                pending.append(synth_task)
            for t in pending:
                t.cancel()
            if pending:
                # ESPERAR a que la cancelación se complete: sin esto salen "Task was destroyed
                # but it is pending" y la conexión httpx del TTS puede quedar sin cerrar.
                # return_exceptions para no propagar los CancelledError esperados.
                await asyncio.gather(*pending, return_exceptions=True)
            with contextlib.suppress(Exception):
                await cdp.send("Page.stopScreencast")
            await browser.close()
