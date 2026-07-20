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

Pendiente de implementar:
- **Concurrencia/multiusuario:** un `LiveBrowser` por sesión; falta un pool con límite de
  sesiones concurrentes (hoy la sala Daily se crea por llamada, sin límite ni auth en `/start`).
- **Hardening pre-deploy:** `/start` no tiene auth y `targetUrl` es libre (riesgo SSRF/abuso);
  la sala Daily es pública. Cerrar antes de exponer el servidor.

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
`LIVE_TARGET_URL` (URL a demostrar) y `TARGET_EMAIL`/`TARGET_PASSWORD` (auto-login del target).

## Mapa de archivos

**`engine/`** — motor batch (explorar → planificar → ejecutar):
- `explorer.py` — descubre la navegación y serializa el DOM a una vista compacta. Genérico.
- `perception.py` — lectura de la página (accesibilidad + DOM).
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
- `video.py` — `BrowserVideoTrack`: publica la pantalla del navegador como cámara del bot (Daily).
- `frontend.py` + `static/live.html` — la web del producto (`/`): caja de URL → crea la sala
  Daily (`/start`) y embebe la videollamada.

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
- **Quedan `.js` de la etapa Node** (`engine/cursor.js`, `engine/reveal.js`) como referencia
  del port. No son código vivo — no los edites pensando que lo son ni los uses de fuente
  de verdad. Borrarlos cuando el port esté cerrado.
- `ruff.toml` ignora `E501` en los ficheros con JS embebido y prompts largos
  (`perception.py`, `explorer.py`, `planner.py`, `live/tools.py`). Es deliberado.
- **No hay tests todavía.** Si añades alguno: lógica pura con pytest, y Playwright contra
  un fixture HTML estático para que sea determinista y offline.

## Estado y plan

Fases del port (`PORTING.md` tiene el detalle):
1. **Voz** — agente pipecat mínimo (entra, habla, barge-in). ✅
2. **Cerebro** — herramientas que conducen el navegador: dada una URL sabe hablar del producto. ✅
3. **Aprendizaje en vivo** — el LLM abre/navega la web bajo demanda y el contexto crece. ✅
4. **Navegador embebido** — la pantalla del agente va como su cámara en la sala Daily. ✅
5. **Robustez + hardening** — pool de sesiones, auth en `/start`, acciones seguras. *Pendiente.*
