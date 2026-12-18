# Agentic Product Demos

Un agente de **voz** que se une a una llamada (WebRTC embebido en el navegador), recibe una
**URL** y **presenta el producto aprendiéndolo en directo** — sin barras de carga: empieza a
hablar de inmediato y descubre la web sobre la marcha, conduciendo un navegador real y narrando
lo que ve. Se le puede **interrumpir** y pedir "enséñame Analytics" y navega de verdad.

Stack: **Pipecat** (voz) + **Daily**
(sala de vídeo real por enlace; SmallWebRTC embebido como alternativa sin cuenta) + Deepgram
(STT) + Claude (LLM) + ElevenLabs (TTS) + Playwright (percepción/conducción del navegador por
árbol de accesibilidad).

**Alcance.** Está pensado para web apps de HTML estándar —dashboards, CRMs y paneles de
admin de software de negocio (marketing automation tipo Mautic, helpdesk, BI...)—, que comparten
patrones estables (sidebar, listas/tablas, formularios) y se perciben bien por el árbol de
accesibilidad. El login por
email+password lo resuelve la fontanería. **No** es un browser-agent genérico para cualquier URL:
apps con anti-bot, login social/OAuth o captcha, y UIs muy dinámicas tipo canvas quedan fuera y
pueden fallar en vivo.

La [demo alojada en Railway](https://demo-pilot-production.up.railway.app/) permite probar el
[CRM con datos ficticios](https://agentic-demo-crm.vercel.app/) sin código. La llamada usa el
micrófono y dura hasta tres minutos. La URL es editable dentro del dominio del CRM.

## Requisitos

- Python 3.12 y un navegador Chromium de Playwright (ambos los prepara el Setup; las librerías de
  `requirements.txt` también, no hace falta instalarlas a mano).
- Claves de API: Anthropic (LLM), Deepgram (STT), ElevenLabs (TTS) y Daily (la sala de vídeo del
  modo principal; cuenta gratuita en daily.co).
- Micrófono en el navegador para hablar con el agente.

## Setup

```bash
git clone https://github.com/ALFEZ2804/agentic-product-demos.git
cd agentic-product-demos
```

**Linux / Mac / WSL:**

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install chromium   # en Linux: `install --with-deps chromium` (trae las libs de sistema)
cp .env.example .env    # copia la plantilla VACÍA; luego rellena tus claves (no van en el repo)
```

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium
copy .env.example .env
```

Playwright descarga su propio Chromium (~150 MB), no usa el Chrome del sistema. Las claves de API
son tuyas y se ponen en el `.env` local — el repo no las trae. `.env.example` documenta todas; la
de Deepgram vale como `DEEPGRAM_KEY` o `DEEPGRAM_API_KEY`. `LIVE_TARGET_URL` (opcional) es la URL
**por defecto**: se usa cuando la landing no manda otra, y el agente decide en qué momento de la
conversación abrirla.

### Conseguir las claves de API

Cada una se saca de su propio panel. Todas tienen plan gratuito para probar salvo Anthropic, que
va por crédito prepago. Pega cada valor en el `.env`:

- **Anthropic** — `ANTHROPIC_API_KEY`. En https://console.anthropic.com → *Settings → API Keys →
  Create Key*. Ojo: la API se paga con crédito prepago (menú *Billing*) y es aparte de la
  suscripción de Claude.ai; tener Claude Pro no da acceso a la API.
- **Deepgram** (voz→texto) — `DEEPGRAM_KEY`. En https://console.deepgram.com; al registrarte
  regala crédito gratis. *API Keys → Create a New API Key*.
- **ElevenLabs** (texto→voz) — `ELEVENLABS_API_KEY` y `ELEVENLABS_VOICE_ID`. En
  https://elevenlabs.io, tu avatar (arriba a la derecha) → *API Keys* para la clave. El `VOICE_ID`
  lo copias de una voz en *Voices* (menú "⋮" de la voz → *Copy Voice ID*).
- **Daily** (sala de vídeo) — `DAILY_API_KEY`. En https://dashboard.daily.co → *Developers → API
  key*. El plan gratuito sobra para la demo.

## Ejecutar el agente EN VIVO.

```bash
python -m live.bot --host 127.0.0.1 --port 3000
```

Ejecuta el comando con el intérprete de `.venv` activo. Abre **http://localhost:3000**, pega la URL
y pulsa **Start the call**. Se crea una sala de vídeo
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

- Para una aplicación autorizada con login de **email y contraseña**, crea una cuenta de prueba
  con datos ficticios y pon las credenciales en
  `TARGET_EMAIL`/`TARGET_PASSWORD` junto con `LIVE_TARGET_URL`: el login lo hace la fontanería
  antes de que el agente perciba nada, así que las credenciales no llegan nunca al modelo ni a la
  voz. Solo se autocompletan en el origen de `LIVE_TARGET_URL`, y se revalida el origen justo antes
  de teclear y otra vez antes de enviar.
- Como alternativa, el navegador arranca logueado si existe un `auth_state.json` (formato
  `storage_state` de Playwright) en la raíz, o `AUTH_STATE_B64` en el entorno. Esa vía es para
  logins que no son email+password; ojo con que la sesión guardada caduca.

## Deploy (Railway)

Railway construye el proyecto con el `Dockerfile` de la raíz y ejecuta
`python3 -m live.bot --host 0.0.0.0 --port <PORT>` con el puerto que le asigna al servicio.

El `Dockerfile` parte de `mcr.microsoft.com/playwright/python`, que ya trae Chromium y sus
librerías de sistema: sin eso el build pasa pero el navegador revienta en runtime. El tag de la
imagen tiene que ir en paralelo con la versión de `playwright` de `requirements.txt`.

Configura en el servicio `ANTHROPIC_API_KEY`, `DEEPGRAM_KEY` (o `DEEPGRAM_API_KEY`),
`ELEVENLABS_API_KEY` y `DAILY_API_KEY` antes de desplegar.
`.env.example` documenta los ajustes opcionales. Usa claves exclusivas de la demo, con cuotas
o límites por proveedor cuando estén disponibles. `.dockerignore` excluye los ficheros de entorno
y la sesión local del navegador.

- **No definas `PORT`** en Railway: lo inyecta la plataforma y el `CMD` lo lee de ahí.
- **Modo público**. Activa `DEMO_PUBLIC_ACCESS=1` junto con `LIVE_TARGET_URL`. Solo se abre
  el inicio de llamadas Daily para el origen HTTPS configurado, con una sesión simultánea,
  hasta ocho inicios por 30 días por instancia y un máximo de tres minutos por llamada.
  Reiniciar la instancia reinicia el contador. `GET /config` indica `requiresCode: false`.
- **Modo con código**. Define `DEMO_ACCESS_CODE` con el modo público desactivado.
  `POST /start` devuelve HTTP 401 si falta la cabecera `X-Demo-Code`.
- Usa `https://agentic-demo-crm.vercel.app/` como `LIVE_TARGET_URL` para el CRM de ejemplo.
  Ese CRM es público y funciona sin credenciales ni sesión de navegador.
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
- **`engine/`** — motor de percepción/actuación del navegador que usa `live/`: `perception.py`
  (lee la vista: árbol de accesibilidad limpiado + tabla y campos extraídos como datos),
  `executor.py` (aplica las acciones), `explorer.py` (`render_html`), `cursor.py` (cursor visible).

## Calidad

**Linux / Mac / WSL:**

```bash
.venv/bin/pip install -r requirements-dev.txt     # ruff, mypy, pytest
.venv/bin/python -m pytest                        # 105 tests, ~25 s, sin red
.venv/bin/ruff check .
.venv/bin/mypy --ignore-missing-imports engine live
```

**Windows (PowerShell):** lo mismo cambiando `.venv/bin/` por `.venv\Scripts\`:

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
.venv\Scripts\mypy --ignore-missing-imports engine live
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
