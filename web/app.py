# Interfaz web en dos fases:
#   1) GENERAR: se abre la web, se explora y la IA produce un "journey" (lista de pasos:
#      cada clic + lo que narra el agente). No se retransmite el navegador; solo el progreso.
#   2) REPRODUCIR: se ejecuta ESE journey sobre un navegador headless con vídeo (CDP
#      screencast) + narración + resultado (ok/fallo) de cada paso.
# El motor es GENÉRICO: funciona con la URL que se le dé.

import asyncio
import os
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # ANTHROPIC_API_KEY (y demás) antes de importar el planner

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from playwright.async_api import async_playwright

from engine.explorer import explore_on_page
from engine.executor import execute_on_page, _origin
from engine.planner import plan_demo
from engine.cursor import CURSOR_SCRIPT

app = FastAPI()
STATIC = Path(__file__).parent / "static"
AUTH = "auth_state.json" if os.path.exists("auth_state.json") else None
FRAME_MIN_INTERVAL = 0.07  # ~14 fps máx al cliente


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
            await ws.send_json({"type": "error", "text": "Escribe una URL."})
            return
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            ctx = await browser.new_context(
                viewport={"width": 1280, "height": 800}, storage_state=AUTH
            )
            page = await ctx.new_page()
            try:
                await ws.send_json({"type": "status", "text": "Abriendo y explorando la web…"})
                explored = await explore_on_page(page, url)
                await ws.send_json({"type": "status", "text": "Generando el journey con la IA…"})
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
        try:
            await ws.send_json({"type": "error", "text": str(e)})
        except Exception:
            pass


# --- Fase 2: reproducir el journey ya generado ---
@app.websocket("/ws/play")
async def ws_play(ws: WebSocket):
    await ws.accept()
    try:
        req = await ws.receive_json()
        url = _norm(req.get("url"))
        steps = req.get("steps") or []
        if not url or not steps:
            await ws.send_json({"type": "error", "text": "Falta la URL o los pasos del journey."})
            return
        await run_play(url, steps, ws)
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        try:
            await ws.send_json({"type": "error", "text": str(e)})
        except Exception:
            pass


async def run_play(url, steps, ws):
    async def send(msg):
        await ws.send_json(msg)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 800}, storage_state=AUTH
        )
        page = await ctx.new_page()
        await page.add_init_script(CURSOR_SCRIPT)

        cdp = await ctx.new_cdp_session(page)
        last = {"t": 0.0}

        async def on_frame(params):
            now = time.monotonic()
            if now - last["t"] >= FRAME_MIN_INTERVAL:
                last["t"] = now
                try:
                    await send({"type": "frame", "data": params["data"]})
                except Exception:
                    pass
            try:
                await cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})
            except Exception:
                pass

        cdp.on("Page.screencastFrame", lambda params: asyncio.create_task(on_frame(params)))

        try:
            await cdp.send("Page.startScreencast", {
                "format": "jpeg", "quality": 50, "maxWidth": 960, "maxHeight": 600,
                "everyNthFrame": 1,
            })
            await send({"type": "status", "text": "Reproduciendo la demo…"})
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(1000)
            await execute_on_page(page, {"demo_script": steps}, _origin(url), emit=send)
            await send({"type": "status", "text": "Demo terminada."})
            await send({"type": "done"})
        except Exception as e:  # noqa: BLE001
            await send({"type": "error", "text": str(e)})
        finally:
            try:
                await cdp.send("Page.stopScreencast")
            except Exception:
                pass
            await browser.close()
