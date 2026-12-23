# Interfaz PROPIA del agente en vivo: sirve la página del producto (la caja de URL + botón que
# crea una sala Daily y embebe la videollamada). Se monta sobre el MISMO FastAPI que sirve el
# runner de pipecat (/start, /api/offer...), importándolo y añadiéndole rutas. `live/bot.py`
# importa este módulo antes de arrancar el servidor para que las rutas queden registradas.
#
# La pantalla del agente se ve como el VÍDEO del bot dentro de la propia llamada Daily (ver
# live/video.py), así que no hace falta un screencast aparte.

import os
import secrets
from pathlib import Path

from fastapi.responses import HTMLResponse, JSONResponse
from loguru import logger
from pipecat.runner.run import app
from starlette.types import ASGIApp, Receive, Scope, Send

from live.public_demo import PublicDemo

STATIC = Path(__file__).parent / "static"

# En Railway protegemos los endpoints que consumen APIs incluso si falta la configuración.
ACCESS_CODE = os.environ.get("DEMO_ACCESS_CODE", "").strip()
PUBLIC_DEMO = os.environ.get("DEMO_PUBLIC_ACCESS") == "1"
if os.environ.get("RAILWAY_ENVIRONMENT_ID") and not (ACCESS_CODE or PUBLIC_DEMO):
    raise RuntimeError("Railway requires DEMO_ACCESS_CODE or DEMO_PUBLIC_ACCESS=1")

if not (ACCESS_CODE or PUBLIC_DEMO):
    logger.warning(
        "DEMO_ACCESS_CODE no definido: /start queda ABIERTO (vale en local, no en el deploy)"
    )


# Rutas que se sirven SIN código: solo lo justo para pintar la página y preguntar si hace falta
# código. Todo lo demás va protegido por defecto (allowlist, no blocklist): el runner registra
# varios endpoints que arrancan el bot — /api/offer, /sessions/{id}/api/offer, los websockets —
# y filtrar por "los que sé que cuestan dinero" ya dejó fuera a /api/offer una vez.
PUBLIC_PATHS = frozenset({"/", "/live", "/config", "/favicon.ico"})


class AccessCodeGuard:
    """Exige el código de acceso en todo lo que no esté en PUBLIC_PATHS.

    Middleware ASGI puro, no `BaseHTTPMiddleware`: ese solo recibe scopes `http`, así que es
    estructuralmente incapaz de proteger los websockets del runner (`/ws`, `/ws-client`).
    """

    def __init__(self, app: ASGIApp, code: str, *, public_demo: bool = False) -> None:
        self.app = app
        # En bytes: `compare_digest` con str lanza TypeError si hay un carácter no ASCII, y las
        # cabeceras llegan decodificadas en latin-1. Con un código acentuado, o con un byte raro
        # en la cabecera, el endpoint devolvía 500 a todo el mundo.
        self.code = code.encode("utf-8")
        self.public_demo = public_demo

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or self._allowed(scope):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})  # 1008 = policy violation
        else:
            await JSONResponse({"error": "invalid access code"}, status_code=401)(
                scope, receive, send
            )

    def _allowed(self, scope: Scope) -> bool:
        if scope.get("path", "") in PUBLIC_PATHS:
            return True
        if self.public_demo:
            return (
                scope["type"] == "http"
                and scope.get("path") == "/start"
                and scope.get("method") == "POST"
            )
        # SOLO por cabecera. Se probó aceptar `?code=` (los websockets del navegador no pueden
        # mandar cabeceras propias), pero uvicorn escribe la query entera en su access log y el
        # código acababa en claro en el recolector de logs. Esta web usa Daily, no los websockets
        # del runner, así que no se pierde nada: quedan cerrados, que es lo que queremos.
        for name, value in scope.get("headers", []):
            if name == b"x-demo-code":
                return secrets.compare_digest(value, self.code)
        return False


if PUBLIC_DEMO:
    public_demo = PublicDemo(os.environ.get("LIVE_TARGET_URL", "").strip())
    app.add_api_route("/start", public_demo.start_from_request, methods=["POST"])
    app.add_middleware(AccessCodeGuard, code="", public_demo=True)
elif ACCESS_CODE:
    app.add_middleware(AccessCodeGuard, code=ACCESS_CODE)


# La página pregunta si hace falta código para enseñar el campo solo cuando toca.
@app.get("/config")
async def config() -> JSONResponse:
    return JSONResponse(
        {"requiresCode": bool(ACCESS_CODE and not PUBLIC_DEMO), "publicDemo": PUBLIC_DEMO}
    )


def _index() -> HTMLResponse:
    # The call's JS and CSS are inline. Revalidate the document on each visit.
    return HTMLResponse(
        (STATIC / "live.html").read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-cache"},
    )


# Página principal del producto: se registra en / (y en /live como alias). Al importarse este
# módulo antes de arrancar el runner, esta ruta tiene prioridad sobre el redirect / -> /client
# que instala el runner (Starlette resuelve por orden de registro).
@app.get("/")
async def index():
    return _index()


@app.get("/live")
async def live_ui():
    return _index()
