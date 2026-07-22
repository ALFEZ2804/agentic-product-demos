# demo-pilot — contexto del proyecto

Agente de voz que, dada la URL de una web tipo dashboard/CRM, se une a una llamada,
**aprende el producto en tiempo real** navegándolo y hace una **demo en vivo narrada**
con barge-in. Frontend embebido en el propio navegador.

Es la prueba técnica de Karumi (rol "AI/ML Applied Engineer"). El stack está elegido
para alinear con lo que la oferta nombra explícitamente.

## Alcance (deliberadamente acotado)

- Objetivo: **"webs tipo Mautic"** — paneles de administración de software de negocio
  open-source (CRM, marketing automation, helpdesk, BI, ERP...), **accesibles**: sin login
  fuerte, sin anti-bot, sin ToS bloqueante. NO web arbitraria (eso sería un browser-agent
  genérico, frágil e inviable en vivo).
- Por qué funciona: esa familia comparte patrones (sidebar, vistas de lista/tabla,
  formularios CRUD, dropdowns) y es HTML estándar.
- URL de pruebas: `https://mautic-demo-cbdg.onrender.com` (Mautic, entra ya autenticada).

## Stack

- **Lenguaje:** Python 3.12, async. Entorno en `.venv` (pip + `requirements.txt`).
- **Voz:** pipecat 1.5 — STT **Deepgram** · LLM **Anthropic** · TTS **ElevenLabs** ·
  VAD **Silero** (barge-in). Pinneado: la API de pipecat se mueve entre versiones.
- **Transporte:** **Daily** (sala de vídeo real por enlace, requiere `DAILY_API_KEY`) es la
  ruta principal; la pantalla del agente se publica como su CÁMARA. SmallWebRTC embebido queda
  como alternativa sin cuenta externa (sin vídeo).
- **Navegador:** Playwright self-hosted (Chromium). Decisión frente a Browserbase:
  control total y sin coste por uso; el precio es montar nosotros streaming y concurrencia.
- **Web batch:** FastAPI + uvicorn.
- **Deploy:** proceso con estado (mantiene navegadores vivos) → **Railway**, con Docker sobre
  la imagen oficial `mcr.microsoft.com/playwright/python` (trae Chromium + libs).
  **No Vercel**, no serverless.
  - Proyecto `product-demo-agent`, servicio `demo-pilot` → https://demo-pilot-production.up.railway.app
  - **Auto-deploy activo**: cada push a `main` construye y despliega. No hace falta la CLI.
  - El tag de la imagen base debe seguir a la versión de `playwright` en `requirements.txt`.
  - `--host 0.0.0.0` es obligatorio en el `CMD`: el runner de pipecat escucha en localhost por
    defecto y el contenedor daría 502 con el build en verde.
  - Secretos por variables de entorno en Railway (nunca en la imagen): las de `.env.example`
    menos `PORT`, que lo inyecta la plataforma. `auth_state.json` viaja como `AUTH_STATE_B64`.

Hardening ya hecho (todo salió de una revisión en frío que encontró los tres agujeros):
- **Código de acceso por ALLOWLIST** (`DEMO_ACCESS_CODE`, **solo** cabecera `X-Demo-Code`; se
  quitó `?code=` porque uvicorn escribe la query entera en su access log).
  Solo son públicas `PUBLIC_PATHS` (`/`, `/live`, `/config`, `/favicon.ico`); el resto exige código. Es un
  middleware **ASGI puro**, no `BaseHTTPMiddleware`: ese solo ve scopes `http` y dejaría los
  websockets del runner sin proteger. Ojo al tocarlo: filtrar por "las rutas que sé que cuestan
  dinero" ya dejó `/api/offer` abierto una vez, y ese endpoint arranca el bot entero.
  Sin la variable el servidor arranca ABIERTO y lo avisa por log.
- **Guard de RED en el navegador** (`LiveBrowser._guard_request`, un `context.route("**/*")`
  que aplica `is_safe_target` de `live/safety.py`). Es la barrera buena: por ahí pasa TODA
  petición —`open_url`, `navigate`, un `<a>` clicado, una redirección— y ve la URL ya
  normalizada por Chromium, así que atrapa disfraces (`2130706433`, `127。0。0。1`,
  `spam.localhost`) sin tener que conocerlos. **Lección: filtrar en las funciones de entrada no
  funciona.** Se intentó dos veces y las dos se coló otra puerta (`/api/offer` junto a `/start`,
  `navigate` junto a `open`). Si añades un camino nuevo al navegador, no hace falta acordarse
  de filtrarlo: ya pasa por aquí.
- **Auto-login anclado al origen y FAIL-CLOSED** (`LiveBrowser.login_origin`, de
  `LIVE_TARGET_URL`). Sin esa variable no se autocompleta NUNCA — antes la comprobación entera
  se saltaba cuando estaba vacía, que es una configuración documentada como válida. El origen se
  revalida justo antes de teclear y otra vez antes de enviar: hay ~1,5s de hueco resolviendo el
  campo, y una página que redirija en esa ventana se llevaba las credenciales (demostrado 4/4).
- **Secretos tachados en los logs** (`_install_log_redaction` en `bot.py`): el SDK de Deepgram
  vuelca sus cabeceras —con la API key— en cada reconexión.
- **Briefing del host acotado** (`_briefing` en `bot.py`): los seis campos de la landing entran en
  el system prompt, así que son texto de fuera. Se acotan por campo y en total, se descartan las
  claves que no estén en el contrato, y se inyectan DESPUÉS de las reglas con un preámbulo que
  dice que no las anulan. El riesgo realista no es un atacante externo sino el propio host
  pidiéndole al agente que afirme algo falso al cliente.

Pendiente de implementar:
- **Concurrencia/multiusuario:** un `LiveBrowser` por sesión; falta un pool con límite de
  sesiones concurrentes (hoy la sala Daily se crea por llamada, sin límite).
- La sala Daily creada es pública: quien tenga el enlace entra. Basta para una demo.

Contexto de origen: es el sucesor en ambición de `karumi-voice-demo` (guion FIJO escrito a
mano → guion DINÁMICO sobre apps que el agente no conoce). De ahí se portó la capa de voz.

## Comandos

```bash
.venv/bin/python -m live.bot --port 3000                       # agente de voz → localhost:3000
.venv/bin/uvicorn web.app:app --host 127.0.0.1 --port 8000     # interfaz batch → localhost:8000
.venv/bin/python -m playwright install chromium                # setup inicial
.venv/bin/ruff check . && .venv/bin/ruff format .              # lint + formato
.venv/bin/mypy .                                               # tipos
```

Claves en `.env` (ver `.env.example`): `ANTHROPIC_API_KEY`, `DEEPGRAM_KEY`,
`ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`, `DAILY_API_KEY` (sala Daily), y opcionales
`DEMO_ACCESS_CODE` (código de acceso; sin él el servidor queda abierto), `LIVE_TARGET_URL`
(URL a demostrar), `TARGET_EMAIL`/`TARGET_PASSWORD` (auto-login del target) y `AUTH_STATE_B64`
(sesión pre-autenticada para el deploy). `PORT` lo inyecta Railway: no lo definas tú.

## Mapa de archivos

**`engine/`** — capa compartida por el batch y por el agente en vivo (`live/browser.py` importa
`cursor`, `executor`, `explorer` y `perception`):
- `explorer.py` — descubre la navegación y serializa el DOM a una vista compacta. Genérico.
- `perception.py` — lee la vista: árbol de accesibilidad ya limpiado (sin `/url:` y con el
  subárbol de las tablas colapsado) + tabla y campos de formulario extraídos como DATOS
  (`columns`, `rows`, `row_count`, `rows_unreadable`). El orden de `to_prompt()` es deliberado:
  los datos duros van antes del árbol porque quien llama recorta por longitud.
- `planner.py` — Claude: vistas serializadas → mapa de la app + guion accionable.
- `executor.py` — ejecuta el guion con Playwright.
- `cursor.py` — cursor human-like (capa "wow", opcional).

**`live/`** — agente de voz en vivo (la pata que puntúa):
- `bot.py` — pipeline pipecat (STT→LLM→TTS) sobre Daily/SmallWebRTC con barge-in; en Daily
  publica la pantalla del navegador como vídeo. `python -m live.bot --port 3000`.
- `browser.py` — `LiveBrowser`: posee la página Playwright; abrir/leer/navegar/click/type.
- `tools.py` — herramientas del LLM (`open_url`, `navigate`, `click`, `type_text`,
  `read_current_view`, `whats_learned`) que conducen el navegador y devuelven lo que se ve.
- `knowledge.py` — `KnowledgeState`: conocimiento que CRECE durante la llamada.
- `safety.py` — `is_safe_target`: filtro best-effort de URLs. Se aplica como guard de red
  (`context.route` en `browser.py`). No es hermético (ver "Hardening ya hecho" arriba).
- `video.py` — `BrowserVideoTrack`: publica la pantalla del navegador como cámara del bot (Daily).
- `speech_gate.py` — `SpeechGate`: observa cuándo habla el bot; los tools esperan a que termine el
  TURNO (no la frase: el TTS marca fin por segmento) antes de mover la página. Solo con vídeo. No
  es preconocimiento ni barra de carga: la espera va llena por el anuncio.
- `frontend.py` + `static/live.html` — la web del producto (`/`): caja de URL + briefing opcional
  de seis campos → crea la sala Daily (`/start`) y embebe la videollamada.

**`voice/tts.py`** · **`web/app.py`** (FastAPI + WebSocket) · **`web/static/`** (front).

## Flujo de trabajo obligatorio

No son opcionales ni hace falta que Alberto los pida.

### 1. Antes de escribir código — planificar
Si el cambio toca más de un fichero o introduce un concepto nuevo, entra en modo plan
(`EnterPlanMode`) o lanza el agente `Plan` antes de editar. Fixes obvios de una línea:
directos, sin ceremonia.

### 2. Antes de implementar una utilidad — comprobar que no existe ya
Antes de escribir retries, backoff, parseo, validación o manejo de concurrencia: aplica
la skill `managing-dependencies`. Orden: ¿stdlib? → ¿coste transitivo? → ¿paquete más
pequeño? → ¿20-50 líneas inline?

En este proyecto concretamente: **`tenacity` para retries** (las llamadas a LLM/STT/TTS y
Playwright fallan de forma intermitente — no escribas el bucle a mano) y
**`asyncio.Semaphore`** para limitar concurrencia contra APIs con rate limit.

La API de pipecat cambia entre versiones y está pinneada a 1.5.0: **consulta la
documentación real con `context7` antes de usar cualquier símbolo suyo**, no la recordada.

### 3. Al escribir — el estándar de calidad
Aplica la skill **`python-clean-async`**. Lo que más muerde aquí:
- Nada de I/O bloqueante en el path async (`asyncio.to_thread` para lo que bloquee).
- **Timeouts en todo** (`asyncio.wait_for`): una demo de voz no puede colgarse en silencio.
- La cancelación es normal — el barge-in cancela tareas. Limpia en `finally` y deja
  propagar `asyncio.CancelledError`.
- Nada de `except Exception: pass`. Un timeout tragado en el explorer se convierte en una
  demo que narra cosas falsas.
- `async with` para contextos de navegador, clientes HTTP y streams de audio.

### 4. Antes de cada commit — revisión con contexto frío
- Lanza `/review-pr` sobre el `git diff`. Funciona sin PR de GitHub.
- Obligatorios: `silent-failure-hunter` y `code-reviewer`. Si tocaste tipos o tests,
  añade `type-design-analyzer` y `pr-test-analyzer`.
- `.venv/bin/ruff check .` y `.venv/bin/mypy .` limpios.
- Si algo "debería funcionar y no funciona", usa `fresh-eyes-review` en vez de seguir
  dando vueltas: la sesión que escribió el código no puede verlo con objetividad.
- **Si el cambio movió ficheros, cambió el stack, añadió comandos o dejó código muerto:
  actualiza este CLAUDE.md en el MISMO commit.** Este fichero ya se quedó una vez en la
  etapa Node mientras el proyecto era Python; no debe repetirse. Especialmente al cerrar
  el port (borrar los `.js`) y al terminar cada fase.
- **Pregunta siempre antes de `git commit` y antes de `git push`.** Sin excepción.

## Gotchas (esto ya ha costado tiempo antes)

- **La serialización es la palanca de calidad.** Filtrar el ruido del DOM importa: en un
  spike, un modal de ayuda metió columnas falsas y confundió a Claude hasta que se filtró.
- **Acciones seguras por defecto:** NUNCA enviar formularios, borrar datos ni mandar emails
  (son instancias compartidas/ajenas). Está fijado en el system prompt de `planner.py`.
- En los `<select>`, capturar el atributo **`value`** del `<option>`, no solo el texto
  visible: es lo que Playwright necesita para seleccionar de verdad.
- **`engine/cursor.js` y `engine/reveal.js` SÍ están vivos.** Parecen restos de la etapa Node,
  pero `engine/cursor.py` los lee EN TIEMPO DE IMPORT (`CURSOR_SCRIPT`, `_REVEAL_JS`): se
  inyectan en la página con `add_init_script`/`evaluate`. Borrarlos rompe el batch al importar.
  (Este fichero afirmó durante semanas que eran borrables; lo cazó una revisión de coherencia.)
- `ruff.toml` ignora `E501` en los ficheros con JS embebido y prompts largos
  (`perception.py`, `explorer.py`, `planner.py`, `live/tools.py`). Es deliberado.
- **Los tests van en `tests/`** (`pytest`, config en `pytest.ini`, herramientas en
  `requirements-dev.txt`). Criterio: se testea lo determinista y de fallo SILENCIOSO, porque aquí
  un fallo de percepción no revienta, sale por la voz como una afirmación falsa. Playwright contra
  HTML servido con `set_content`: determinista y sin red. El comportamiento del modelo no se
  testea con pytest — eso son evals y están fuera de alcance.

## Estado y plan

Fases (el port desde la versión Node terminó; `PORTING.md` se borró al quedarse obsoleto):
1. **Voz** — agente pipecat mínimo (entra, habla, barge-in). ✅
2. **Cerebro** — herramientas que conducen el navegador: dada una URL sabe hablar del producto. ✅
3. **Aprendizaje en vivo** — el LLM abre/navega la web bajo demanda y el contexto crece. ✅
4. **Navegador embebido** — la pantalla del agente va como su cámara en la sala Daily. ✅
5. **Robustez + hardening** — código de acceso, filtro de URLs y anclaje del auto-login: ✅
   (ver "Hardening ya hecho" arriba). Queda el pool de sesiones concurrentes. *Parcial.*
