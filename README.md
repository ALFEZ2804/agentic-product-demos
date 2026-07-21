# demo-pilot — agente de demos de producto en vivo (estilo Karumi)

Un agente de **voz** que se une a una llamada (WebRTC embebido en el navegador), recibe una
**URL** y **presenta el producto aprendiéndolo en directo** — sin barras de carga: empieza a
hablar de inmediato y descubre la web sobre la marcha, conduciendo un navegador real y narrando
lo que ve. Se le puede **interrumpir** y pedir "enséñame Analytics" y navega de verdad.

Prueba técnica de AI Engineer (Karumi / Rebolt). Stack: **pipecat** (voz) + **Daily**
(sala de vídeo real por enlace; SmallWebRTC embebido como alternativa sin cuenta) + Deepgram
(STT) + Claude (LLM) + ElevenLabs (TTS) + Playwright (percepción/conducción del navegador por
árbol de accesibilidad).

Hay **dos entradas** en el repo:
1. **`live/` — el agente EN VIVO** (lo que evalúa la prueba). Se une a la call y aprende la web
   mientras habla.
2. **`web/` — generador batch** (secundario, determinista). Dada una URL, pre-genera una demo
   guiada y la reproduce con voz + vídeo. Útil como "demo enlatada" de respaldo; **no** es el
   entregable principal.

## Requisitos

- Python 3.12, un navegador Chromium de Playwright, y claves de API (Anthropic, Deepgram, ElevenLabs).
- Micrófono en el navegador para hablar con el agente.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
cp .env.example .env    # rellena ANTHROPIC_API_KEY, DEEPGRAM_KEY, ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID
```

Variables de entorno: ver `.env.example`. La clave de Deepgram puede ser `DEEPGRAM_KEY` o
`DEEPGRAM_API_KEY`. `LIVE_TARGET_URL` (opcional) hace que el agente abra esa URL nada más empezar.

## Ejecutar el agente EN VIVO (principal)

```bash
.venv/bin/python -m live.bot --port 3000
```

Abre **http://localhost:3000** y pulsa **Iniciar demo**. Se crea una sala de vídeo real (Daily)
embebida en la página; entras, permites el micrófono, y el agente entra como participante,
saluda, abre la web y te la enseña **mostrándola como su cámara** mientras la narra. Puedes
interrumpirle y pedirle que navegue a una sección o que busque algo, y lo hará en el navegador real.

Requiere `DAILY_API_KEY` en el `.env` (cuenta gratuita en daily.co) para crear la sala. El
transporte SmallWebRTC sigue disponible como alternativa sin cuenta (misma lógica, sin sala).

- **Target real de la prueba** (`https://metric-master-suite505.apps.rebolt.ai/`): está tras login
  Google/Convex. El navegador arranca logueado si existe un `auth_state.json` (formato
  `storage_state` de Playwright) en la raíz del repo. Ese fichero **no** se versiona y lo genera
  el usuario exportando su sesión con `save_auth.py` (tampoco versionado: abre un navegador,
  te logueas a mano y vuelca el estado). Se elige con `LIVE_TARGET_URL`; sin login,
  usa una URL pública (p. ej. `rebolt.ai`).

## Ejecutar el generador batch (secundario)

```bash
.venv/bin/uvicorn web.app:app --host 127.0.0.1 --port 8000
# abre http://localhost:8000  → pega una URL → Generar journey → Reproducir
```

## Deploy (Railway)

Desplegado en https://demo-pilot-production.up.railway.app — proyecto `product-demo-agent`,
servicio `demo-pilot`. **Cada push a `main` despliega solo**; no hace falta la CLI.

El `Dockerfile` parte de `mcr.microsoft.com/playwright/python`, que ya trae Chromium y sus
librerías de sistema: sin eso el build pasa pero el navegador revienta en runtime. El tag de la
imagen tiene que ir en paralelo con la versión de `playwright` de `requirements.txt`.

Las claves van como variables de entorno del servicio (las de `.env.example`), **nunca en la
imagen** — `.dockerignore` excluye `.env` y `auth_state.json`. Avisos:

- **No definas `PORT`** en Railway: lo inyecta la plataforma y el `CMD` lo lee de ahí.
- **`DEMO_ACCESS_CODE`**: protege todo salvo la propia página. `/start`, `/api/offer` y los
  websockets arrancan el bot, así que sin código cualquiera con la URL consume Daily, Anthropic,
  Deepgram y ElevenLabs contra tus claves. La web pide el código solo si el servidor lo exige.
- **`TARGET_EMAIL`/`TARGET_PASSWORD`** solo se autocompletan en el origen de `LIVE_TARGET_URL`.
  Si defines credenciales, define también `LIVE_TARGET_URL`.
- La sesión del target va en `AUTH_STATE_B64` (el `auth_state.json` en base64) si el login no es
  email+password. Con `TARGET_EMAIL`/`TARGET_PASSWORD` no hace falta.

## Arquitectura (una línea por pieza)

- **`live/bot.py`** — pipeline pipecat (STT→LLM→TTS) sobre Daily/SmallWebRTC, con barge-in (Silero VAD)
  y las herramientas registradas. Es el `python -m live.bot`.
- **`live/browser.py`** — `LiveBrowser`: posee la página Playwright; abrir/leer/navegar/click/type.
- **`live/tools.py`** — herramientas del LLM (open_url, navigate, click, type_text,
  read_current_view, whats_learned) que conducen el navegador y devuelven lo que se ve.
- **`live/knowledge.py`** — `KnowledgeState`: conocimiento que CRECE durante la llamada (gestión
  de contexto: prioriza, resume, marca huecos).
- **`live/safety.py`** — `is_safe_target`: qué URLs puede abrir el agente. Se aplica como guard
  de red (`context.route`) en `LiveBrowser`, así que cubre toda navegación: `open_url`,
  `navigate`, enlaces clicados y redirecciones.
- **`live/frontend.py`** + **`live/static/live.html`** — la web del producto y el guard de acceso
  (`AccessCodeGuard`, middleware ASGI).
- **`engine/`** — capa reutilizada: `perception.py` (percepción por árbol de accesibilidad),
  `executor.py`/`cursor.py` (acciones de navegador), `planner.py` (guion del batch).
- **`web/app.py`** — servidor del batch (FastAPI + WebSocket + screencast CDP).

## Calidad

```bash
.venv/bin/ruff check engine web voice live try_url.py
.venv/bin/mypy --ignore-missing-imports engine web live
```

## Notas

- Las acciones del navegador son **seguras/no destructivas**: no envía formularios, no borra
  datos ni manda emails. Matiz honesto: esto es una **regla del system prompt**, no una
  restricción del código — `click` clica lo que el modelo nombre. La única excepción deliberada
  es el auto-login, que sí envía el formulario, y solo en el origen de `LIVE_TARGET_URL`.
- Las URLs sí están restringidas por código (`live/safety.py`): nada de direcciones internas.
- El scaffold del bot sigue el patrón oficial de `pipecat init` para pipecat 1.5.
