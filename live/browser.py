# Navegador VIVO del agente: posee una página Playwright y ofrece las acciones que el LLM usa
# como herramientas (abrir URL con auto-login si hace falta, leer la vista, navegar, clicar,
# teclear). Reutiliza la percepción (`read_view`) y la actuación (`_apply_action`) del motor.
#
# Una sola página por sesión: `_lock` serializa las acciones para que dos tools no cancelables
# (p. ej. un open_url largo con login y un navigate) no se pisen sobre la misma página.
# `_start_lock` hace idempotente el arranque (evita lanzar dos Chromium en la carrera entre el
# pre-calentado al conectar y la primera tool).

import asyncio
import contextlib
import logging
import os

from playwright.async_api import (
    Browser,
    BrowserContext,
    Error,
    Page,
    Playwright,
    Route,
    StorageState,
    async_playwright,
)

from engine.cursor import CURSOR_SCRIPT
from engine.executor import _apply_action, _origin, _resolve_field
from engine.explorer import render_html
from engine.perception import ViewKnowledge, read_view
from live.safety import is_safe_target

log = logging.getLogger(__name__)


class LiveBrowser:
    # storage_state: ruta a un auth_state.json o el propio JSON ya parseado (en el deploy
    # llega por variable de entorno, ver `_auth_state` en bot.py). Playwright admite ambos.
    # login_origin: único origen donde se permite autocompletar TARGET_EMAIL/TARGET_PASSWORD.
    def __init__(
        self,
        storage_state: str | StorageState | None = None,
        headless: bool = True,
        login_origin: str | None = None,
    ):
        self.storage_state = storage_state
        self.headless = headless
        self.login_origin = login_origin
        # Se rellenan en start(); tipados como concretos para no comprobar None en cada método
        # (ensure_started garantiza que existen antes de usarse; close() los vuelve a None).
        self._pw: Playwright = None  # type: ignore[assignment]
        self.browser: Browser = None  # type: ignore[assignment]
        self.ctx: BrowserContext = None  # type: ignore[assignment]
        self.page: Page = None  # type: ignore[assignment]
        self.origin: str | None = None
        self._cursor = {"x": None, "y": None}  # estado que espera _apply_action (inerte sin cursor)
        self._started = False
        self._start_lock = asyncio.Lock()  # arranque idempotente (una sola instancia de Chromium)
        self._lock = asyncio.Lock()  # serializa las acciones sobre la única página
        self.login_ok: bool | None = None  # None=sin muro; True/False=resultado del auto-login

    async def start(self) -> None:
        self._pw = await async_playwright().start()
        self.browser = await self._pw.chromium.launch(headless=self.headless)
        # 1280x720 = misma resolución que el vídeo que se publica (ver live/video.py), para que el
        # frame NO se reescale ni se deforme al capturarlo. device_scale_factor=2 renderiza a 2x y
        # se reduce a 720p (supersampling): el texto del dashboard sale nítido en vez de pixelado.
        self.ctx = await self.browser.new_context(
            viewport={"width": 1280, "height": 720},
            device_scale_factor=2,
            storage_state=self.storage_state,
        )
        # Guard de RED, best-effort. Cubre la navegación directa y los subrecursos de una sola
        # función, sin depender de filtrar en cada entrada (open, navigate...). Pero NO es
        # hermético y no se pretende que lo sea: `context.route` no ve las redirecciones 3xx del
        # servidor ni el handshake de los WebSockets, y `is_safe_target` no resuelve DNS, así que
        # un `nip.io` o un redirect a una IP interna se cuelan. La barrera real contra una URL
        # HOSTIL es aislar la red del contenedor. Aquí el target es de confianza, así que esto
        # sobra de facto; se deja como defensa en profundidad barata.
        await self.ctx.route("**/*", self._guard_request)
        # Cursor human-like: cursor.js dibuja un cursor en la propia página y expone
        # window.__moveCursor/__placeCursor, que usan glide_to/human_click para que se VEAN los
        # clics en el vídeo del bot. En el contexto (no en la página) para que sobreviva a cada
        # navegación. Sin esto, glide_to no encontraba window.__moveCursor y no pintaba nada.
        await self.ctx.add_init_script(CURSOR_SCRIPT)
        self.page = await self.ctx.new_page()
        self._started = True

    async def _guard_request(self, route: Route) -> None:
        url = route.request.url
        # data:/blob:/about: no salen a la red; is_safe_target los rechazaría por esquema.
        allowed = url.startswith(("data:", "blob:", "about:")) or is_safe_target(url)
        try:
            if allowed:
                await route.continue_()
            else:
                log.warning("guard de red: petición bloqueada -> %s", url)
                await route.abort()
        except Error:
            # La petición ya no existe (página navegada/cerrada). No es un fallo del guard.
            pass

    # Arranca el navegador si aún no lo está. El lock evita que dos llamadas concurrentes
    # (pre-calentado al conectar + primera tool) lancen dos Chromium.
    async def ensure_started(self) -> None:
        async with self._start_lock:
            if not self._started:
                await self.start()

    # Abre la URL, entra si hay muro de login, y percibe la primera vista (con su menú).
    # La comprobación de aquí es solo para dar un error claro y temprano ("no puedo abrir eso")
    # en vez de una página en blanco. La barrera de seguridad es `_guard_request`, en la red:
    # este método NO es la única puerta —`navigate` llega por `act()`— y creer que lo era fue
    # exactamente el agujero que encontró la revisión.
    async def open(self, url: str) -> ViewKnowledge:
        if not is_safe_target(url):
            raise ValueError(f"URL no permitida (no es una dirección pública): {url}")
        async with self._lock:
            await self.ensure_started()
            self.origin = _origin(url)
            await render_html(self.page, url)
            self.login_ok = await self._maybe_login()  # None=sin muro; False=no se pudo entrar
            return await read_view(self.page, label="(inicio)", want_nav=True, want_shot=False)

    # ¿La página está AHORA MISMO en el origen donde se permite autocompletar? Se consulta varias
    # veces durante el login porque la página puede navegar entre medias.
    def _on_login_origin(self) -> bool:
        # En minúsculas los dos: Chromium devuelve el host normalizado, pero LIVE_TARGET_URL la
        # escribe una persona y un `https://App.example.com` no casaría nunca.
        here = _origin(self.page.url).lower()
        if here == (self.login_origin or "").lower():
            return True
        log.warning(
            "la página está en %s, no en el target (%s): no se autocompleta",
            here,
            self.login_origin,
        )
        return False

    # Si la vista es un muro de login y hay credenciales en el entorno (TARGET_EMAIL/PASSWORD),
    # entra ANTES de que el agente perciba nada: el login lo hace la fontanería, no el LLM, así
    # que las credenciales NUNCA llegan al contexto ni a la voz. Devuelve None si no hay muro,
    # True si entró, False si hay muro pero no se pudo pasar (sin credenciales o login fallido).
    async def _maybe_login(self) -> bool | None:
        pw = self.page.locator('input[type="password"]').first
        has_pw = False
        with contextlib.suppress(Exception):
            has_pw = await pw.count() > 0 and await pw.is_visible()
        if not has_pw:
            return None  # no hay muro de login

        # SOLO en el origen del target. Sin esto, cualquier página con un campo de contraseña
        # (p. ej. una URL que nos pasen apuntando a un login falso) recibiría las credenciales
        # reales rellenadas y enviadas por nosotros: robo de credenciales en un paso.
        # FAIL-CLOSED: sin origen configurado no se autocompleta nunca. Antes, `if self.login_origin
        # and ...` desactivaba la comprobación entera cuando LIVE_TARGET_URL estaba vacío — que es
        # una configuración documentada como válida.
        if not self.login_origin:
            log.warning("hay un login pero no hay LIVE_TARGET_URL: no se autocompleta nada")
            return False
        if not self._on_login_origin():
            return False

        email = os.environ.get("TARGET_EMAIL")
        password = os.environ.get("TARGET_PASSWORD")
        if not (email and password):
            log.info("hay un login pero faltan TARGET_EMAIL/TARGET_PASSWORD; se deja al agente")
            return False

        # Campo email: por placeholder/label (reutiliza la resolución del motor) o por tipo.
        em = await _resolve_field(self.page, "Email")
        if em is None:
            em = self.page.locator('input[type="email"], input[name="email"]').first

        # Revalidar JUSTO ANTES de teclear. Entre la comprobación de arriba y este punto pasan
        # ~1,5s resolviendo el campo, y una página puede redirigir en esa ventana (probado: un
        # `setTimeout(() => location.href = evil, 1800)` se llevaba las credenciales).
        if not self._on_login_origin():
            return False
        with contextlib.suppress(Exception):
            await em.fill(email)
        await pw.fill(password)  # fill() emite eventos input -> React habilita el botón Sign In
        await self.page.wait_for_timeout(300)  # deja que React habilite el botón

        # Y otra vez antes de ENVIAR, que es el paso que entrega las credenciales.
        if not self._on_login_origin():
            return False

        btn = self.page.get_by_role("button", name="Sign In")
        try:
            if await btn.count() and await btn.first.is_enabled():
                await btn.first.click()
            else:
                await pw.press("Enter")  # fallback si el botón sigue deshabilitado o no existe
        except Exception:  # noqa: BLE001
            with contextlib.suppress(Exception):
                await pw.press("Enter")

        # Espera a que el login se procese (desaparece el campo password) y la SPA pinte la app.
        with contextlib.suppress(Exception):
            await self.page.wait_for_selector(
                'input[type="password"]', state="detached", timeout=12000
            )
        with contextlib.suppress(Exception):
            await self.page.wait_for_load_state("networkidle", timeout=8000)
        await self.page.wait_for_timeout(1500)

        # ¿Sigue el campo de contraseña? -> el login no cuajó (credenciales malas o timing).
        still = self.page.locator('input[type="password"]').first
        ok = True
        with contextlib.suppress(Exception):
            ok = not (await still.count() > 0 and await still.is_visible())
        log.info("login: %s", "OK" if ok else "no cuajó (¿credenciales?)")
        return ok

    async def read_current(self) -> ViewKnowledge:
        async with self._lock:
            await self.ensure_started()
            return await read_view(self.page, label=self.page.url, want_shot=False)

    # Ejecuta una acción (navigate/click/type/select) reutilizando el ejecutor del motor y
    # devuelve (percepción de la vista resultante, si la vista cambió).
    # El segundo elemento no es cosmético: si es False, lo que se percibió puede ser la pantalla
    # ANTERIOR, y quien llama tiene que decírselo al agente en vez de dar la acción por buena.
    async def act(
        self, action_type: str, target: str, value: str = ""
    ) -> tuple[ViewKnowledge, bool | None]:
        async with self._lock:
            await self.ensure_started()
            step = {"action_type": action_type, "target": target, "value": value}
            origin = self.origin or _origin(self.page.url)
            changed = await _apply_action(self.page, step, origin, self._cursor)
            # Asentamiento antes de leer la vista. `_apply_action` ya espera al cambio de contenido
            # en navigate y en click, así que esto solo cubre el último render (y, en `type`, el
            # filtrado que dispara lo tecleado). 150 ms se quedaba corto para ese segundo render y
            # devolvía la vista a medio pintar; no es el sitio donde recortar latencia.
            await self.page.wait_for_timeout(350)
            view = await read_view(self.page, label=target or self.page.url, want_shot=False)
            return view, changed

    # Captura la pantalla actual (para el vídeo del agente). Best-effort y SIN lock: a ~4 fps no
    # debe competir con las acciones; si la página está navegando o ya cerrada, devuelve None.
    async def screenshot_jpeg(self) -> bytes | None:
        try:
            # quality alto: la captura la vuelve a comprimir Daily con su códec, así que una fuente
            # con pocos artefactos evita apilar dos pérdidas sobre el texto. A 4 fps el coste sobra.
            return await self.page.screenshot(type="jpeg", quality=90)
        except Exception:
            return None

    # Idempotente: seguro llamarlo más de una vez (p. ej. on_client_disconnected + un finally).
    async def close(self) -> None:
        browser, pw = self.browser, self._pw
        self.browser = None  # type: ignore[assignment]
        self._pw = None  # type: ignore[assignment]
        self.page = None  # type: ignore[assignment]
        self._started = False
        if browser is not None:
            with contextlib.suppress(Exception):
                await browser.close()
        if pw is not None:
            with contextlib.suppress(Exception):
                await pw.stop()
