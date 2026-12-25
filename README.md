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
[CRM con datos ficticios](https://agentic-demo-crm.vercel.app/) sin código. La llamada dura
hasta tres minutos y puedes entrar con el micrófono apagado. En público, el agente abre la URL
configurada en `LIVE_TARGET_URL`. En modo privado puedes introducir otra aplicación.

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
de Deepgram vale como `DEEPGRAM_KEY` o `DEEPGRAM_API_KEY`. `LIVE_TARGET_URL` es obligatoria
en modo público. En privado sirve de respaldo si el cliente no envía otra URL.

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
real (Daily) embebida en la página. Por defecto, el navegador pide acceso al micrófono. El agente entra como
participante, saluda, abre la web y te la enseña **mostrándola como su cámara** mientras la narra.
Puedes interrumpirle y pedirle que navegue a una sección o que busque algo, y lo hará en el
navegador real.

La demo pública abre el CRM de muestra e ignora cualquier briefing enviado por el visitante.
En llamadas públicas y privadas, el visor propio espera a recibir 1280 × 720 antes de
mostrar la pantalla automáticamente. Si la resolución tarda en subir, puedes elegir
**Show lower-quality preview**. El agente espera a que el visor confirme que la imagen
está en pantalla antes de empezar la explicación automática. Si la espera se alarga
tras el saludo, te pregunta una vez por tu trabajo. Puedes interrumpirlo en cualquier
momento. Si ves **Retry screen sync**, púlsalo para reenviar la confirmación.

En la demo pública en móvil, pulsa **Start the call** y gira el teléfono a horizontal. La sala se crea al
girar y el agente muestra el CRM de escritorio. Durante la llamada, el visor y los
controles conservan la disposición horizontal aunque gires el teléfono. Usa **Fit**
para recuperar el encuadre completo después de ampliar.

Si la voz suena metálica o con interferencias, pulsa **Mute** mientras habla el agente.
La demo pide a Daily que libere el micrófono para que el dispositivo pueda salir del modo
de comunicaciones. También puedes marcar **Start with mic off** antes de iniciar la llamada.
Para hablar, pulsa **Unmute**, permite el acceso si el navegador lo pide y espera a que se
active el micrófono. El cambio de perfil de audio depende del dispositivo y de si otras
aplicaciones siguen usando el micrófono.

Si también ocurre con el micro apagado en Windows, compara la misma voz con las
[mejoras de audio desactivadas](https://support.microsoft.com/es-es/windows/hardware/audio/fix-distorted-or-crackling-audio-in-windows)
en Configuración → Sistema → Sonido → Altavoces. Si el sonido no cambia, recupera el ajuste
anterior. La página no modifica la configuración de Windows.

El cliente pide a Daily cancelación de eco, ganancia automática y supresión de ruido
con el aislamiento de voz del sistema desactivado. RNNoise sigue filtrando la entrada
en el servidor.

En Chromium de escritorio con `AudioContext.setSinkId`, la llamada usa el visor propio
y reproduce la pista remota con `latencyHint: "playback"`. Si se suspende la salida
al cambiar de dispositivo, pulsa **Play audio**. El visor móvil conserva el audio
nativo y los demás navegadores de escritorio usan Daily Prebuilt.

Para interrumpir al agente mientras habla, di al menos dos palabras que duren en conjunto
750 ms o más, por ejemplo «espera un momento». Cuando termine, basta una palabra.

Solo el modo privado ofrece un **briefing opcional** bajo "Brief the agent". Sus seis campos —quién es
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
`ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` y `DAILY_API_KEY` antes de desplegar.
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

- **`live/bot.py`** inicia la apertura y la bienvenida, enlaza Pipecat y controla los turnos.
  El modelo recibe la vista observada y decide qué tarea demostrar. Puede encadenar acciones.
  La entrada del visitante cancela el trabajo anterior. Con un destino configurado, la herramienta
  de apertura queda fuera del catálogo para evitar que se vuelva a abrir al empezar.
- **`live/voice.py`** usa síntesis HTTP en streaming de ElevenLabs. Reintenta una respuesta vacía
  o un fallo transitorio una vez si sigue vigente. Si falla, la interfaz de Daily avisa al visitante.
- **`live/browser.py`** gestiona la página de Playwright y serializa las acciones.
- **`live/tools.py`** permite leer, navegar, pulsar, señalar, escribir, seleccionar opciones
  nativas y consultar lo aprendido. Los menús personalizados se resuelven desde la vista actual.
- **`live/knowledge.py`** guarda el objetivo, el progreso y las vistas actualizadas por llamada.
- El navegador rellena los campos de `fill_form` por posición en pantalla y comprueba
  los valores al terminar. Antes de cambiar de sección intenta cerrar menús y diálogos
  de dentro hacia fuera. Recuerda durante la llamada qué método funcionó para cada capa.
- Con vídeo, las palabras reproducidas se comparan con etiquetas y celdas visibles.
  El puntero sigue las coincidencias sin hacer clic. Ante un empate se queda quieto.
- **`live/frontend.py`** sirve la página y aplica el control de acceso.
- **`live/speech_gate.py`** observa el habla del transporte y espera a que termine antes de
  devolver la iniciativa tras una bienvenida sin acción. Las acciones que cambian la vista
  esperan la última palabra y el fin del audio en el transporte. El puntero puede señalar
  mientras habla y los pasos silenciosos no añaden una espera fija.
- **`live/video.py`** publica la cámara de Daily a 720p. Conserva el último fotograma de Chromium
  y usa JPEG cuando el compositor deja de emitir. `DEMO_VIDEO_FPS` limita la frecuencia objetivo
  entre 4 y 30 fps. El valor inicial es 30. Medir recepción y CPU antes de ajustarlo.
- **`live/static/live.html`** intenta mostrar la pantalla al recibir `show_crm` tras el
  saludo o a los 12 segundos de entrar en la sala. El visor propio comprueba la resolución
  y Daily Prebuilt comprueba que la pista está lista para reproducirse, ya que el iframe
  no expone las dimensiones del vídeo. Al retirar la bienvenida, la página envía
  `screen_visible` y espera `screen_confirmed`. El plazo de 12 segundos por sí solo
  nunca dispara la explicación. Si falta vídeo a los 20 segundos, se muestra un aviso.
- **`engine/`** — motor de percepción/actuación del navegador que usa `live/`: `perception.py`
  (lee la vista: árbol de accesibilidad limpiado + tabla y campos extraídos como datos),
  `executor.py` (aplica las acciones), `explorer.py` (`render_html`), `cursor.py` (cursor visible).

## Calidad

**Linux / Mac / WSL:**

```bash
.venv/bin/pip install -r requirements-dev.txt     # ruff, mypy, pytest
.venv/bin/python -m pytest                        # sin llamadas externas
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

Las pruebas automáticas sin red cubren también la selección, la detección de cambios,
las interrupciones y el fallo de síntesis. Para comprobar el producto completo hacen falta
llamadas reales. Consulta [el diagnóstico inicial](DIAGNOSIS.md) y [el plan de validación](PLAN.md).

Para comprobar los microcortes en Windows, abre `chrome://webrtc-internals` antes de
la llamada en Chrome. Conversa al menos dos turnos con micrófono y altavoces, sin cascos.
Comprueba que se oye la voz continua y que el agente entiende las preguntas sin
interrumpirse con su propio eco. Si hay cortes, compara los incrementos de
`removedSamplesForAcceleration`, `concealedSamples` y `packetsLost` en la pista
`inbound-rtp` de audio con los momentos en que los oyes. Un contador aislado no
identifica la causa.

## Límites de las acciones

Usa cuentas de prueba y datos ficticios. El agente tiene instrucciones de evitar efectos
persistentes. El ejecutor rechaza botones de envío, controles deshabilitados y ciertas etiquetas
sensibles. Una aplicación puede ejecutar código arbitrario tras cualquier interacción. Estas
comprobaciones no garantizan la ausencia de efectos secundarios. El auto-login solo se permite
en el origen configurado. La demo pública restringe el tráfico del navegador al origen de
muestra y peticiones GET. Para evaluar otros sitios utiliza una instancia aislada y autorizada.
