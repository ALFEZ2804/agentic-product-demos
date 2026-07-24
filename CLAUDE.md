# demo-pilot

Agente de voz que se mete en una videollamada, recibe la URL de una web tipo dashboard o CRM, y
la va enseñando en directo: la navega y la cuenta con voz mientras la aprende, y se le puede
interrumpir para preguntarle. La pantalla del navegador se ve como su cámara.

Es la prueba técnica de Karumi (rol "AI/ML Applied Engineer").

## Para qué sirve y para qué no

Va bien con webs de HTML estándar: paneles de admin de software de negocio (CRM, marketing
automation, helpdesk, BI...) y landings. Esa familia comparte estructura —sidebar, listas y
tablas, formularios CRUD— y se lee limpia por el árbol de accesibilidad. No es un browser-agent
para cualquier URL: las apps con anti-bot, login social o captcha, o las interfaces muy dinámicas
tipo canvas se le atragantan.

El target de la prueba es `https://metric-master-suite505.apps.rebolt.ai/` (una SPA de React con
login de email y contraseña). Para reventar la lectura de tablas hay un Mautic abierto en
`https://mautic-demo-cbdg.onrender.com`.

## Stack

Python 3.12 async, entorno en `.venv`. La voz es pipecat 1.5: Deepgram para el STT, Anthropic
para el LLM, ElevenLabs para el TTS y Silero para el barge-in. Va pinneado porque la API de
pipecat se mueve entre versiones.

El transporte principal es Daily —una sala de vídeo de verdad, hace falta `DAILY_API_KEY`— y es
donde la pantalla del agente sale como su cámara. SmallWebRTC queda como alternativa sin cuenta,
pero solo con audio.

El navegador es Playwright self-hosted (Chromium), no Browserbase: más control y sin coste por
uso, a cambio de montarnos el streaming nosotros. La landing y el guard de acceso los sirve
FastAPI + uvicorn, que ya vienen con el runner de pipecat.

El deploy es Railway, con Docker sobre la imagen `mcr.microsoft.com/playwright/python` (trae
Chromium y sus librerías). Nada de Vercel ni serverless: es un proceso con estado que mantiene
navegadores vivos. Cada push a `main` despliega solo. Tres cosas que respetar:

- El tag de la imagen base tiene que seguir a la versión de `playwright` en `requirements.txt`.
- El `CMD` necesita `--host 0.0.0.0`, o el runner escucha en localhost y el contenedor da 502 con
  el build en verde.
- Los secretos van como variables de entorno de Railway, nunca en la imagen: las de `.env.example`
  menos `PORT` (lo pone la plataforma). La sesión del target viaja en `AUTH_STATE_B64`.

## Seguridad (lo que ya está cerrado)

- **Código de acceso.** `DEMO_ACCESS_CODE`, solo por la cabecera `X-Demo-Code` (nada de `?code=`,
  que uvicorn escribiría entera en su access log). Públicas solo `/`, `/live`, `/config` y
  `/favicon.ico`; el resto pide código. Es middleware ASGI puro, no `BaseHTTPMiddleware`, para que
  cubra también los websockets. Sin la variable el servidor arranca abierto y lo avisa por log.
- **Filtro de URLs en la red.** `LiveBrowser._guard_request` mete un `context.route("**/*")` que
  pasa cada petición por `is_safe_target`. Por ahí va todo —`open_url`, `navigate`, un enlace
  clicado, una redirección— con la URL ya normalizada por Chromium, así que pilla los disfraces
  (`2130706433`, `127。0。0。1`, `spam.localhost`) sin conocerlos de antemano. Filtrar en cada
  función de entrada no valió: se coló otra puerta las dos veces que se intentó. Si añades un
  camino nuevo al navegador, no hace falta acordarse: ya pasa por aquí.
- **Auto-login anclado al origen.** Solo se autocompletan `TARGET_EMAIL`/`TARGET_PASSWORD` en el
  origen de `LIVE_TARGET_URL`, y si esa variable está vacía no se rellena nada. El origen se
  revalida justo antes de teclear y otra vez antes de enviar: en el hueco de resolver el campo la
  página puede redirigir y llevarse las credenciales.
- **Secretos tachados en los logs.** El SDK de Deepgram vuelca sus cabeceras —con la API key— en
  cada reconexión; `_install_log_redaction` en `bot.py` las tacha.
- **Briefing acotado.** Los seis campos del briefing de la landing entran en el system prompt, o
  sea que son texto de fuera. Se limitan por campo y en total, se descartan las claves que no
  tocan, y van después de las reglas con un aviso de que no las anulan. El riesgo real no es un
  atacante externo, es el propio host pidiéndole al agente que le mienta al cliente.

## Los ficheros

`engine/` es el motor del navegador que usa el agente:

- `perception.py` — lee la vista. Limpia el árbol de accesibilidad y saca la tabla y los campos
  como datos (`columns`, `rows`, `row_count`, `rows_unreadable`). En `to_prompt()` los datos van
  antes que el árbol a propósito, porque quien llama recorta por longitud.
- `executor.py` — `_apply_action`: traduce una acción a Playwright y espera a que la vista cambie.
- `explorer.py` — `render_html`: abre una URL y espera a que el JS pinte contenido.
- `cursor.py` — el cursor human-like que se ve moverse en el vídeo del bot.

`live/` es el agente de voz:

- `bot.py` — el pipeline de pipecat (STT→LLM→TTS) y el arranque de la llamada. Es el
  `python -m live.bot`.
- `browser.py` — `LiveBrowser`: la página de Playwright, el auto-login, y abrir/leer/actuar.
- `tools.py` — las herramientas del LLM: `open_url`, `navigate`, `click`, `type_text`,
  `read_current_view`, `whats_learned`.
- `knowledge.py` — `KnowledgeState`, la memoria de la llamada.
- `safety.py` — `is_safe_target`.
- `video.py` — publica la pantalla del navegador como la cámara del bot.
- `speech_gate.py` — retiene el cambio de pantalla hasta que el agente termina de hablar, para que
  el vídeo no se adelante a la voz.
- `frontend.py` + `static/live.html` — la landing y el guard de acceso.

`tests/` — 105 tests, offline y deterministas (Playwright con `set_content`, sin red).

## Cómo trabajar en esto

Planifica antes de tocar si el cambio pasa de un fichero. Antes de escribir una utilidad genérica
(retries, parseo, concurrencia) mira si ya existe un paquete; aquí en concreto `tenacity` para los
retries de LLM/STT/TTS y `asyncio.Semaphore` contra el rate limit. La API de pipecat está pinneada
a 1.5, así que su documentación mírala con context7, no de memoria.

Al escribir: nada de I/O bloqueante en el path async, timeout en todos los `await` (una demo de
voz no puede colgarse en silencio), deja propagar `CancelledError` (el barge-in cancela tareas), y
nada de `except: pass` —un timeout tragado acaba siendo una demo que narra cosas falsas.

Antes de commit: `ruff check .` y `mypy --ignore-missing-imports engine live` limpios (con `mypy .`
a secas engancha `save_auth.py`, que está gitignoreado), los tests en verde, y una revisión del
diff en frío. Si moviste ficheros o cambiaste el stack, actualiza este fichero en el mismo commit.
Y pregunta siempre antes de hacer commit y antes de push.

## Detalles que ya han costado tiempo

- Filtrar el ruido del DOM es media batalla: un día un modal de ayuda metió columnas falsas y
  confundió al modelo hasta que se filtró.
- Las acciones son no destructivas: nunca enviar formularios, borrar datos ni mandar correos (son
  instancias ajenas). Está en el `SYSTEM_PROMPT` de `bot.py`. La única excepción es el auto-login.
- En los `<select>`, quédate con el `value` del `<option>`, no con el texto visible: es lo que
  Playwright necesita para seleccionar de verdad.
- `engine/cursor.js` y `engine/reveal.js` parecen restos pero están vivos: `cursor.py` los lee al
  importar. Borrarlos rompe el import de `engine`, y con él `live/`.
- `ruff.toml` ignora `E501` en `perception.py` y `live/tools.py` (JS embebido y prompts largos). A
  propósito.

## Lo que queda

El hardening está hecho. Falta lo de escala, que para la demo no hace falta: un límite de sesiones
concurrentes (ahora cada llamada abre su propio Chromium sin tope, y varias a la vez tumbarían el
contenedor por memoria) y salas Daily privadas con token (hoy la sala es pública, quien tenga el
enlace entra — sobra para una demo de un solo usuario).
