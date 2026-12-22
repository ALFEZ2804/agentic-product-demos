# Navegador VIVO del agente: posee una página Playwright y ofrece las acciones que el LLM usa
# como herramientas (abrir URL con auto-login si hace falta, leer la vista, navegar, clicar,
# teclear). Reutiliza la percepción (`read_view`) y la actuación (`_apply_action`) del motor.
#
# El lock serializa la apertura y las interacciones. La cámara observa en paralelo.
import asyncio
import contextlib
import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass

from playwright.async_api import (
    Browser,
    BrowserContext,
    Error,
    Page,
    Playwright,
    Route,
    StorageState,
    WebSocketRoute,
    async_playwright,
)

from engine.cursor import CURSOR_SCRIPT, place_cursor
from engine.executor import _apply_action, _origin, _resolve_field
from engine.explorer import render_html
from engine.perception import ViewKnowledge, read_view
from live.safety import is_safe_target

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class DemoDisplay:
    width: int
    height: int
    density: int = 1

    @property
    def pixels(self) -> tuple[int, int]:
        return self.width * self.density, self.height * self.density


DESKTOP = DemoDisplay(1280, 720)
PORTRAIT = DemoDisplay(360, 640, 2)


def _words(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"\w+", "".join(c for c in plain if not unicodedata.combining(c))))


def _reference(recent: str, refs: list[dict]) -> dict | None:
    matches = []
    for ref in refs:
        label = _words(ref["label"])
        if len(label) < 3 or not (" " + recent).endswith(" " + label):
            continue
        row = _words(ref.get("row") or "")
        context = len(set(row.split()) & set(recent.split()))
        matches.append(((len(label), context), ref))
    matches.sort(key=lambda pair: pair[0], reverse=True)
    if not matches or (len(matches) > 1 and matches[0][0] == matches[1][0]):
        return None
    return matches[0][1]


class LiveBrowser:
    # storage_state: ruta a un auth_state.json o el propio JSON ya parseado (en el deploy
    # llega por variable de entorno, ver `_auth_state` en bot.py). Playwright admite ambos.
    # login_origin: único origen donde se permite autocompletar TARGET_EMAIL/TARGET_PASSWORD.
    def __init__(
        self,
        storage_state: str | StorageState | None = None,
        headless: bool = True,
        login_origin: str | None = None,
        allowed_origin: str | None = None,
        display: DemoDisplay = DESKTOP,
    ):
        self.display = display
        self.storage_state = storage_state
        self.headless = headless
        self.login_origin = login_origin
        self.allowed_origin = allowed_origin
        # Se rellenan en start(); tipados como concretos para no comprobar None en cada método
        # (ensure_started garantiza que existen antes de usarse; close() invalida el navegador).
        self._pw: Playwright = None  # type: ignore[assignment]
        self.browser: Browser = None  # type: ignore[assignment]
        self.ctx: BrowserContext = None  # type: ignore[assignment]
        self.page: Page = None  # type: ignore[assignment]
        self.origin: str | None = None
        self._cursor = {"x": min(520, display.width // 2), "y": 320}
        self._recent = ""
        self._last_point = 0.0
        self._pointer: asyncio.Task | None = None
        self.ready = asyncio.Event()
        self._started = False
        self._start_lock = asyncio.Lock()  # arranque idempotente (una sola instancia de Chromium)
        self._lock = asyncio.Lock()  # serializa las acciones sobre la única página
        self.observed_at: float = 0.0
        self.login_ok: bool | None = None  # None=sin muro; True/False=resultado del auto-login

    async def start(self) -> None:
        # Si algo falla a medio arrancar (launch OK pero new_context/new_page no), se cierra lo ya
        # abierto antes de propagar: sin esto quedaba un Chromium huérfano y el siguiente intento
        # lanzaba otro encima, acumulándolos en el proceso de larga vida del deploy.
        try:
            self._pw = await async_playwright().start()
            self.browser = await self._pw.chromium.launch(headless=self.headless)
            # Una sola resolución para el compositor, la captura y la cámara de Daily.
            self.ctx = await self.browser.new_context(
                viewport={"width": self.display.width, "height": self.display.height},
                device_scale_factor=self.display.density,
                is_mobile=self.display == PORTRAIT,
                has_touch=self.display == PORTRAIT,
                storage_state=self.storage_state,
                service_workers="block" if self.allowed_origin else "allow",
            )
            # Guard de RED, best-effort. Cubre la navegación directa y los subrecursos sin filtrar
            # en cada entrada (open, navigate...). NO es hermético: `context.route` no ve las 3xx ni
            # el handshake de los WebSockets, e `is_safe_target` no resuelve DNS, así que un
            # `nip.io` o un redirect a IP interna se cuelan. La barrera real es aislar la red del
            # contenedor; aquí el target es de confianza.
            await self.ctx.route("**/*", self._guard_request)
            if self.allowed_origin:
                await self.ctx.route_web_socket("**/*", self._close_web_socket)
            # Cursor human-like: cursor.js dibuja el cursor en la página y expone
            # window.__moveCursor/__placeCursor. En el contexto (no en la página) para que sobreviva
            # a cada navegación.
            await self.ctx.add_init_script(CURSOR_SCRIPT)
            self.page = await self.ctx.new_page()
            self._started = True
        except BaseException:
            # BaseException (no solo Exception) para cubrir también una cancelación a mitad de
            # arranque: si no, el timeout de una tool dejaría el Chromium a medias sin cerrar.
            await self.close()
            raise

    async def _guard_request(self, route: Route) -> None:
        url = route.request.url
        # data:/blob:/about: no salen a la red; is_safe_target los rechazaría por esquema.
        allowed = url.startswith(("data:", "blob:", "about:")) or is_safe_target(url)
        try:
            if self.allowed_origin:
                await self._route_public_request(route)
                return
            if allowed:
                await route.continue_()
            else:
                log.warning("guard de red: petición bloqueada -> %s", url)
                await route.abort()
        except Error:
            # La petición ya no existe (página navegada/cerrada). No es un fallo del guard.
            pass

    async def _route_public_request(self, route: Route) -> None:
        # Fetch through Playwright so a redirect cannot leave the sample CRM origin.
        if _origin(route.request.url) != self.allowed_origin or route.request.method != "GET":
            await route.abort()
            return
        try:
            response = await route.fetch(max_redirects=0, timeout=8000)
        except Error:
            await route.abort()
            return
        if 300 <= response.status < 400:
            await route.abort()
            return
        await route.fulfill(response=response)

    async def _close_web_socket(self, socket: WebSocketRoute) -> None:
        await socket.close()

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
        if not is_safe_target(url) or (self.allowed_origin and _origin(url) != self.allowed_origin):
            raise ValueError(f"URL no permitida (no es una dirección pública): {url}")
        async with self._lock:
            await self.ensure_started()
            self.origin = _origin(url)
            await render_html(self.page, url, settle_ms=350)
            self.login_ok = await self._maybe_login()  # None=sin muro; False=no se pudo entrar
            await place_cursor(self.page, self._cursor)
            self.ready.set()
            return await read_view(self.page, label="(inicio)", want_nav=True)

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
        # Pesimista ante excepción: si no se puede verificar (el check corre justo tras enviar, con
        # la página navegando), NO se declara login OK. Optimista, el agente narraría "aquí está tu
        # dashboard" sobre una pantalla de error de login.
        still = self.page.locator('input[type="password"]').first
        ok = False
        verificado = False
        try:
            ok = not (await still.count() > 0 and await still.is_visible())
            verificado = True
        except Exception as e:  # noqa: BLE001
            log.warning("no se pudo verificar el login (¿página navegando?): %s", e)
        if verificado:
            log.info("login: %s", "OK" if ok else "no cuajó (¿credenciales?)")
        return ok

    def stop_pointing(self) -> None:
        self._recent = ""
        if self._pointer:
            self._pointer.cancel()
            self._pointer = None

    def spoken(self, word: str) -> None:
        if not self.video_ready or self._lock.locked():
            return
        self._recent = " ".join(_words(self._recent + " " + word).split()[-14:])
        if len(_words(word)) < 2:
            return
        self._pending_reference = self._recent
        if not self._pointer or self._pointer.done():
            self._pointer = asyncio.create_task(self._follow_words())

    async def _follow_words(self) -> None:
        while self._pending_reference:
            recent, self._pending_reference = self._pending_reference, ""
            await self._follow(recent)

    async def _follow(self, recent: str) -> None:
        page = self.page
        try:
            async with asyncio.timeout(0.8):
                refs = await page.evaluate("() => window.__visibleReferences?.() || []")
                target = _reference(recent, refs)
                if not target or self._lock.locked():
                    return
                if target.get("heading") and time.monotonic() - self._last_point < 1.5:
                    return
                x, y = target["x"], target["y"]
                if abs(x - self._cursor["x"]) + abs(y - self._cursor["y"]) < 12:
                    return
                await page.evaluate("([x,y]) => window.__moveCursor(x,y,true)", [x, y])
                if not self._lock.locked():
                    await page.mouse.move(x, y)
                    self._cursor.update(x=x, y=y)
                    self._last_point = time.monotonic()
        except (Error, TimeoutError, KeyError, TypeError, AttributeError):
            log.debug("Referencia visual caducada", exc_info=True)

    async def read_current(self) -> ViewKnowledge:
        async with self._lock:
            await self.ensure_started()
            return await read_view(self.page, label=self.page.url)

    # Ejecuta una acción (navigate/click/type/select) y devuelve la percepción resultante junto
    # con si la vista cambió. Si es False, lo percibido puede ser la pantalla anterior y quien
    # llama debe avisar al agente en vez de dar la acción por buena.
    async def act(
        self, action_type: str, target: str, value: str = ""
    ) -> tuple[ViewKnowledge, bool | None]:
        async with self._lock:
            await self.ensure_started()
            self.stop_pointing()
            step = {"action_type": action_type, "target": target, "value": value}
            origin = self.origin or _origin(self.page.url)
            changed = await _apply_action(self.page, step, origin, self._cursor)
            self.observed_at = time.monotonic()
            # `_apply_action` ya esperó al cambio; esto solo cubre el último render. Corto cuando
            # el cambio está confirmado y más largo cuando no, que es cuando puede faltar pintura.
            # Es silencio entre la pantalla nueva y la narración, así que no conviene pasarse.
            await self.page.wait_for_timeout(150 if changed else 350)
            view = await read_view(self.page, label=target or self.page.url)
            return view, changed

    # Captura la pantalla actual (para el vídeo del agente). Best-effort y SIN lock: no
    # debe competir con las acciones; si la página está navegando o ya cerrada, devuelve None.
    @property
    def is_alive(self) -> bool:
        return self._started and self.page is not None and not self.page.is_closed()

    @property
    def video_ready(self) -> bool:
        return self.is_alive and self.page.url != "about:blank"

    async def screenshot_jpeg(self) -> bytes | None:
        try:
            # timeout corto: no lo cubre ningún `timeout_secs` de tool (lo llama el bucle de vídeo,
            # no el LLM), así que sin esto un frame lento colgaría hasta el default de 30s de
            # Playwright y congelaría la cámara. El presupuesto por frame es ~250 ms.
            # quality alto: Daily lo recomprime; una fuente limpia evita apilar pérdidas.
            return await self.page.screenshot(type="jpeg", quality=90, timeout=2000)
        except Exception:
            return None

    # Idempotente: seguro llamarlo más de una vez (p. ej. on_client_disconnected + un finally).
    async def close(self) -> None:
        self.stop_pointing()
        browser, pw = self.browser, self._pw
        self.browser = None  # type: ignore[assignment]
        self._pw = None  # type: ignore[assignment]
        self.ctx = None  # type: ignore[assignment]
        self.page = None  # type: ignore[assignment]
        self._started = False
        if browser is not None:
            with contextlib.suppress(Exception):
                await browser.close()
        if pw is not None:
            with contextlib.suppress(Exception):
                await pw.stop()
