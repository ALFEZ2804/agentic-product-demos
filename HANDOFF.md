# demo-pilot — HANDOFF (2026-07-19)

> Documento para retomar el proyecto en una sesión nueva sin perder contexto.
> (La memoria automática de Claude ya carga `project_karumi_test.md`; esto es el detalle fino del estado actual.)

## Qué es
Agente Python que, dada la URL de CUALQUIER web app, la explora con Playwright, genera con
Claude un "journey" (pasos + narración) y lo reproduce en un navegador headless con **vídeo en
vivo** (CDP screencast) + **narración por VOZ** (ElevenLabs). Entregable para la prueba de **AI
Engineer de Karumi** (contacto: Toni López <toni@karumi.ai>).
- Target real: `https://metric-master-suite505.apps.rebolt.ai/` (SaaSApp, SPA React tras login
  de Convex, **menú plano**).
- Banco de pruebas abierto: `https://mautic-demo-cbdg.onrender.com` (Mautic).

## Dónde está y cómo se ejecuta
- Proyecto en **WSL Ubuntu**: `/home/alberto/demo-pilot`. Repo privado: `github.com/ALFEZ2804/demo-pilot`.
- **Este Claude Code corre en WINDOWS.** Se accede al proyecto por UNC
  `\\wsl.localhost\Ubuntu\home\alberto\demo-pilot` (para Read/Edit/Write) o por `wsl.exe` (para ejecutar).
- `.venv` en el proyecto (Python 3.12). Instalado: playwright, anthropic, **elevenlabs**, fastapi,
  uvicorn, beautifulsoup4, python-dotenv, httpx, ruff, mypy. **pipecat NO instalado aún.**
- **Server web** (desde WSL): `cd ~/demo-pilot && .venv/bin/uvicorn web.app:app --host 127.0.0.1 --port 8000`
  → `localhost:8000` (WSL2 reenvía a Windows). Reiniciar:
  `fuser -k 8000/tcp; sleep 1.5; .venv/bin/uvicorn web.app:app --host 127.0.0.1 --port 8000`
  (NO usar `pkill -f uvicorn`: se auto-mata).
- **Diagnóstico paso a paso** (sin web): `.venv/bin/python diag.py` (usa Mautic; imprime OK/FALLO por paso).
- **Calidad**: `.venv/bin/ruff check engine web voice diag.py try_url.py` y
  `.venv/bin/mypy --ignore-missing-imports engine web voice`. Config en `ruff.toml` (stack Astral).
- **GOTCHA de quoting PowerShell→WSL**: paréntesis, comillas dobles anidadas, `|` y `$?` ROMPEN
  `wsl.exe -d Ubuntu bash -lc '...'`. Para cualquier cosa no trivial: escribir un `.sh` en el
  scratchpad y ejecutarlo con `wsl.exe -d Ubuntu bash /mnt/c/.../script.sh`.

## Estado exacto de git
- Último commit pusheado: **69cab80** ("Voz Fase 1 (TTS por paso) + narración y UI en inglés"),
  sobre 863229c. Incluye `voice/`, `web/app.py`, `web/static/index.html`, `engine/planner.py`,
  `engine/executor.py`, `requirements-web.txt`. Voz probada OK por Alberto.
- **Pasada de calidad (`fresh-eyes-review` + `python-clean-async`) COMITEADA** sobre 3 ficheros,
  encima de 69cab80 (revisada en frío por subagente y aplicada tras criba; ruff+mypy limpios):
  - `voice/tts.py`: `voice_id`/`model` con `or` (una var VACÍA en el `.env` ya no rompe la síntesis);
    `voice_settings` de karumi + `voice_id` por defecto (Rachel `21m00Tcm4TlvDq8ikWAM`).
  - `web/app.py`: `logging`; timeouts en TTS (`TTS_TIMEOUT=20s`) y en el envío al WS (`SEND_TIMEOUT=15s`
    — un cliente medio-caído no congela la demo); pre-síntesis cancelable y ESPERADA en el `finally`
    con `gather(return_exceptions=True)` (sin "Task was destroyed"); handlers de WS con `log.exception`.
  - `web/static/index.html`: playback por **Blob URL** + `stopVoice()` que revoca el blob y que corta
    la voz también al recibir `narration` (pasos sin audio ya no solapan la voz previa); `Audio.play()`
    registra el fallo real e ignora `AbortError` (interrupción normal al saltar de paso).
- **Bug "no suena en auriculares" → RESUELTO, y NO era del código.** Era de SISTEMA: el *Audio Service*
  de Chrome se quedó cacheado en un endpoint Bluetooth del Jabra (Elite 3 Active) que no emitía
  (los Jabra exponen varios endpoints: estéreo/A2DP y "Hands-Free"). Diagnóstico: Windows OK (test de
  `mmsys.cpl` suena, Spotify y Edge suenan por los Jabra), Chrome mudo incluso en incógnito y tras
  `chrome://restart`, command line limpia, sin flags de `chrome://flags`, versión al día. **Solución:
  en Chrome `Shift+Esc` → finalizar "Servicio de utilidad: Audio Service"** (Chrome lo relanza y
  re-enumera dispositivos, sin cerrar pestañas). No añadir "desbloqueos" de audio ni tocar el código
  por esto; el playback por Blob URL ya es correcto.
- Regla: **SIEMPRE pedir antes de `git commit` y `git push`.** Trailer de commit:
  `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`. Commits en español.

## Arquitectura
**engine/** (motor genérico, SIN voz):
- `explorer.py`: render Playwright + navega POR CLIC; descuenta el "chrome" repetido; serializa la
  región de contenido; captura screenshot por vista; dedup por hash. JS embebido `_NAV_JS`/`_MAIN_TEXT_JS`.
  `explore_on_page(page, url)` → `{pages, nav_labels, shots}`.
- `planner.py`: Claude `claude-opus-4-8` MULTIMODAL (texto+capturas), structured outputs (`SCHEMA`),
  `thinking=adaptive`. Prompt SYSTEM: navigate=TEXTO EXACTO del menú, datos REALES en búsquedas,
  evitar campos ocultos, y regla de COBERTURA (recorrer secciones principales en orden, sin saltarse
  una de primer nivel). `plan_demo(pages, shots)` → journey (`demo_script`).
- `executor.py`: reproduce el journey. `_apply_action` (navigate/type/select/click).
  `execute_on_page(page, plan, origin, emit, state)` emite `narration` y `step_result` por paso.
  `run_demo` = envoltorio CLI.
- `cursor.py` + `cursor.js` + `reveal.js`: cursor humano (curva Bézier). `resolve_label` (solo
  VISIBLES), `human_click` (clic robusto + plan B por JS), `resolve_or_reveal` (despliega submenús
  plegables: `reveal.js` MARCA la cabecera del grupo con `data-demo-reveal` y Python le hace `human_click`).

**voice/** (Fase 1 de voz):
- `tts.py`: ElevenLabs (Flash v2.5 por defecto), cliente perezoso, `synth(text)->mp3 bytes` con los
  `voice_settings` de karumi-voice-demo (stability 0.5 / similarity_boost 0.8 = voz natural),
  `estimate_seconds(text)`. La narración la genera el planner ya EN INGLÉS.

**web/app.py**: FastAPI + WebSocket. `/ws/generate` (explora+planifica → `journey`) y `/ws/play`
(CDP screencast con throttle + `asyncio.Lock` en el WS; PRE-SINTETIZA los audios en paralelo
mientras carga la página; `emit` manda el audio del paso y ESPERA a que se hable antes de actuar).
**web/static/index.html**: UI en dos fases (Generar journey / Reproducir); reproduce el mp3 por paso.

## Modelo y decisiones (lo importante)
- **journey = enseñar UNA feature/flujo** (terminología de Karumi), NO un tour monolítico. Por eso la
  BASE debe ser una **biblioteca de journeys editables** (cada paso editable en la web), no un guion
  gigante → menos frágil por troceado.
- El EXTRA es el **modo en vivo + voz**: aprende/actúa bajo demanda, incluido el "métete aquí" del
  cliente. NO pre-generar todo el menú/clics (explota, frágil, y aun así no cubre lo interactivo);
  la cobertura total es trabajo del modo en vivo.
- Recomendación acordada: NO ir directo al live; **base sólida (journeys editables) primero, luego
  live+voz**. Mismo motor para ambos modos.
- **Voz Fase 1** = TTS por paso, EN INGLÉS (el planner fuerza salida en inglés), probado OK. La
  sincronía voz↔acción va por ESTIMACIÓN (palabras/seg); si se adelanta o queda corta, afinar con
  la duración real del audio.
- **Voz Fase 2** = pipeline pipecat: STT (Deepgram) + LLM (`claude-opus-4-8`) + TTS
  (ElevenLabs; Cartesia si se quiere menor latencia) + transporte **SmallWebRTC** (P2P navegador↔bot,
  self-hosted, sin cuenta Daily) + *tools* que conducen el navegador. Toni exige pipecat de verdad
  + aprender EN VIVO (sin loading bars).

## Roadmap / pendientes
1. **Afinar la sincronía voz↔acción**: hoy el `emit` espera `estimate_seconds` (palabras/seg), que
   rara vez coincide con la duración real del mp3 → la acción se adelanta o corta la cola de la voz.
   Arreglo real: que el CLIENTE avise por el WS al terminar el audio (`ended`), o mandar la duración
   real desde `synth` y dormir sobre ella. (Hallazgo de diseño diferido en la revisión en frío.)
2. (según decida Alberto) **biblioteca de journeys editables** (planner devuelve N journeys por
   feature + UI de edición de pasos), O saltar directo a Fase 2.
3. **Fase 2 pipecat live** + `browser-dom-extraction` para el **menú PLANO de SaaSApp**: los landmarks
   `nav/aside/[role=navigation]` PUEDEN FALTAR en una SPA React → habría que ir al **árbol de
   accesibilidad**. (Hallazgo clave del `fresh-eyes-review` para el target real; hoy el explorer
   depende de esos landmarks y si faltan recoge basura como "menú".)
4. **Auth de SaaSApp**: `auth_state.json` (storage_state, gitignoreado, one-time con `save_auth.py`
   que hace **ALBERTO** — Claude NO debe escribir ficheros de credenciales; el clasificador lo bloquea).
5. **Deploy Railway**: `Dockerfile` + `requirements-web.txt` listos; conectar repo en el panel +
   poner `ANTHROPIC_API_KEY` (y `ELEVENLABS_*`). Railway CLI instalada pero fuera del PATH.

## Skills a medida (ya en Windows `~/.claude/skills`)
- **fresh-eyes-review** = lo que Alberto llama "phraseize" (revisión en frío vía subagente; no existe
  ninguna skill con ese nombre exacto).
- **python-clean-async** (ruff/mypy, async limpio), **browser-dom-extraction** (menú plano / árbol de
  accesibilidad), **pipecat-voice-agent**, **realtime-web-learning** (modo en vivo),
  **ai-agent-stack** (índice anti-reinventar). Consultar la que toque antes de escribir código nuevo.

## .env (nombres de variables presentes; NO tocar valores)
`ANTHROPIC_API_KEY`, `CLAUDE_MODEL`, `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`, `ELEVENLABS_MODEL`,
`PORT`, `SUPABASE_URL`, `PAT`, `DEEPGRAM_KEY`.

## Cómo trabajar con Alberto
- Responder en **español**, sin emojis. **Narrar** las acciones mientras se hacen. Explicar el "por
  qué" de decisiones de arquitectura; dar más contexto en despliegue (no es su área fuerte).
- **SIEMPRE pedir antes de commit y push.** No sobreajustar a Mautic (motor genérico para la URL dada).
- Entregables de lectura humana en `.docx` (no aplica aquí, pero es su preferencia general).
