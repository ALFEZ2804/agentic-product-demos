# Interfaz PROPIA del agente en vivo: sirve la página del producto (la caja de URL + botón que
# crea una sala Daily y embebe la videollamada). Se monta sobre el MISMO FastAPI que sirve el
# runner de pipecat (/start, /api/offer...), importándolo y añadiéndole rutas. `live/bot.py`
# importa este módulo antes de arrancar el servidor para que las rutas queden registradas.
#
# La pantalla del agente se ve como el VÍDEO del bot dentro de la propia llamada Daily (ver
# live/video.py), así que no hace falta un screencast aparte.

from pathlib import Path

from fastapi.responses import HTMLResponse
from pipecat.runner.run import app

STATIC = Path(__file__).parent / "static"


def _index() -> HTMLResponse:
    return HTMLResponse((STATIC / "live.html").read_text(encoding="utf-8"))


# Página principal del producto: se registra en / (y en /live como alias). Al importarse este
# módulo antes de arrancar el runner, esta ruta tiene prioridad sobre el redirect / -> /client
# que instala el runner (Starlette resuelve por orden de registro).
@app.get("/")
async def index():
    return _index()


@app.get("/live")
async def live_ui():
    return _index()
