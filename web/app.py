# Interfaz web "pega una URL y míralo": servidor FastAPI con un WebSocket que abre la web,
# la explora, pide el guion a Claude y ejecuta la demo en un navegador headless mientras
# hace STREAMING de sus frames (screenshots JPEG) y de la narración a la página.

import asyncio
import base64
import os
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
# Si existe una sesión guardada, el navegador arranca logueado (apps con login).
AUTH = "auth_state.json" if os.path.exists("auth_state.json") else None


@app.get("/")
async def index():
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await websocket.accept()
    try:
        req = await websocket.receive_json()
        url = (req.get("url") or "").strip()
        if not url:
            await websocket.send_json({"type": "error", "text": "Escribe una URL."})
            return
        if not url.startswith("http"):
            url = "https://" + url
        await run_live(url, websocket)
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        try:
            await websocket.send_json({"type": "error", "text": str(e)})
        except Exception:
            pass


async def run_live(url, websocket):
    async def send(msg):
        await websocket.send_json(msg)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 800}, storage_state=AUTH
        )
        page = await ctx.new_page()
        await page.add_init_script(CURSOR_SCRIPT)

        streaming = {"on": True}

        async def frame_loop():
            # "screencast" sencillo: una captura JPEG cada ~0.4 s a la página.
            while streaming["on"]:
                try:
                    buf = await page.screenshot(type="jpeg", quality=55)
                    await send({"type": "frame", "data": base64.b64encode(buf).decode()})
                except Exception:
                    pass
                await asyncio.sleep(0.4)

        loop_task = asyncio.create_task(frame_loop())
        try:
            await send({"type": "status", "text": "Abriendo y explorando la web…"})
            explored = await explore_on_page(page, url)
            await send({"type": "nav", "labels": explored.get("nav_labels", [])})

            await send({"type": "status", "text": "Pensando el guion de demo…"})
            plan = await plan_demo(explored["pages"])
            await send({
                "type": "plan",
                "app_name": plan.get("app_name"),
                "app_purpose": plan.get("app_purpose"),
            })

            await send({"type": "status", "text": "Ejecutando la demo…"})
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(1000)
            await execute_on_page(page, plan, _origin(url), emit=send)

            await send({"type": "status", "text": "Demo terminada."})
            await send({"type": "done"})
        except Exception as e:  # noqa: BLE001
            await send({"type": "error", "text": str(e)})
        finally:
            streaming["on"] = False
            try:
                await loop_task
            except Exception:
                pass
            await browser.close()
