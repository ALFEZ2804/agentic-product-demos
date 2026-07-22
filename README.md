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
`DEEPGRAM_API_KEY`. `LIVE_TARGET_URL` (opcional) es la URL **por defecto**: se usa cuando la
landing no manda otra, y el agente decide en qué momento de la conversación abrirla.

## Ejecutar el agente EN VIVO (principal)

```bash
.venv/bin/python -m live.bot --port 3000
```

Abre **http://localhost:3000**, pega la URL y pulsa **Start the call**. Se crea una sala de vídeo
real (Daily) embebida en la página; entras, permites el micrófono, y el agente entra como
participante, saluda, abre la web y te la enseña **mostrándola como su cámara** mientras la narra.
Puedes interrumpirle y pedirle que navegue a una sección o que busque algo, y lo hará en el
navegador real.

La landing tiene un **briefing opcional** (plegado bajo "Brief the agent"): seis campos —quién es
el agente, a quién presenta, objetivo, tono, qué recalcar y vocabulario— que se inyectan en su
system prompt al arrancar la llamada. Vienen rellenos con un brief de ventas genérico y se pueden
editar o vaciar; orientan el ángulo y el tono, pero no anulan las reglas de honestidad ni de
seguridad.

Requiere `DAILY_API_KEY` en el `.env` (cuenta gratuita en daily.co) para crear la sala. El
transporte SmallWebRTC queda como alternativa sin cuenta externa, pero **solo con audio**: sin
sala Daily no se publica la pantalla como vídeo, así que tampoco actúa la sincronización
voz/pantalla.

- **Target real de la prueba** (`https://metric-master-suite505.apps.rebolt.ai/`): está tras un
  login de **email y contraseña**. Crea la cuenta a mano en la web y pon las credenciales en
  `TARGET_EMAIL`/`TARGET_PASSWORD` junto con `LIVE_TARGET_URL`: el login lo hace la fontanería
  antes de que el agente perciba nada, así que las credenciales no llegan nunca al modelo ni a la
  voz. Solo se autocompletan en el origen de `LIVE_TARGET_URL`, y se revalida el origen justo antes
  de teclear y otra vez antes de enviar.
- Como alternativa, el navegador arranca logueado si existe un `auth_state.json` (formato
  `storage_state` de Playwright) en la raíz, o `AUTH_STATE_B64` en el entorno. Esa vía es para
  logins que no son email+password; ojo con que la sesión guardada caduca.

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
- **`live/speech_gate.py`** — retiene el cambio de pantalla hasta que el agente termina de hablar,
  para que el visual no se adelante a la voz.
- **`live/video.py`** — publica la pantalla del navegador como cámara del bot.
- **`engine/`** — capa reutilizada por el agente en vivo y por el batch: `perception.py` (lee la
  vista: árbol de accesibilidad limpiado + tabla y campos extraídos como datos),
  `explorer.py` (descubre la navegación), `executor.py`/`cursor.py` (acciones de navegador con
  cursor visible), `planner.py` (guion del batch).
- **`web/app.py`** — servidor del batch (FastAPI + WebSocket + screencast CDP).

## Calidad

```bash
.venv/bin/pip install -r requirements-dev.txt     # ruff, mypy, pytest
.venv/bin/python -m pytest                        # 81 tests, ~13 s, sin red
.venv/bin/ruff check .
.venv/bin/mypy --ignore-missing-imports engine web live
```

Los tests cubren lo determinista y de fallo silencioso, que aquí es lo que hace que el agente
narre algo falso: la percepción de la vista (alineación de columnas, qué tabla se lee, filas
ocultas, distinguir "tabla vacía" de "no pude leerla", modales que tapan la vista), el filtro de
URLs de `live/safety.py`, las invariantes de lo que se le manda al LLM (una acción sin confirmar
nunca llega como un hecho), la memoria de la llamada y la mecánica del gate de voz.

No se testea el comportamiento del modelo —si vende bien o si decide moverse en el momento
correcto—: eso necesita *evals* contra el LLM real, y queda fuera del alcance de esta entrega.

## Notas

- Las acciones del navegador son **seguras/no destructivas**: no envía formularios, no borra
  datos ni manda emails. Matiz honesto: esto es una **regla del system prompt**, no una
  restricción del código — `click` clica lo que el modelo nombre. La única excepción deliberada
  es el auto-login, que sí envía el formulario, y solo en el origen de `LIVE_TARGET_URL`.
- Las URLs sí están restringidas por código (`live/safety.py`): nada de direcciones internas.
- El scaffold del bot sigue el patrón oficial de `pipecat init` para pipecat 1.5.
