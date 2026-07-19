# Capa de PERCEPCIÓN compartida (batch y modo en vivo). Dada una página ya abierta,
# construye el "conocimiento" de la vista actual leyendo el ÁRBOL DE ACCESIBILIDAD
# (roles + nombres accesibles), no heurísticos de CSS/innerText frágiles.
#
# Por qué accesibilidad y no `<main>`/`<nav>` a pelo: las apps varían. El target real usa
# `<nav>`+`<main>` con el menú en BOTONES; Mautic usa `<nav>` SIN `<main>` con el menú en
# LINKS y submenús plegables. `aria_snapshot()` normaliza ambos: da los nombres accesibles
# (lo que casa `get_by_role(name=)`) y una serialización RICA del contenido (títulos,
# párrafos, tablas...), que además sirve como IDENTIDAD de vista para deduplicar bien.
#
# Nota de versión: en Playwright 1.61 `page.accessibility` NO existe; se usa
# `locator.aria_snapshot()` (YAML). Y `aria_snapshot()` sobre un selector inexistente se
# QUEDA COLGADO ~30 s: por eso siempre se comprueba `count()` antes de pedir el snapshot.

import base64
import contextlib
import hashlib
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

log = logging.getLogger(__name__)

_WS = re.compile(r"\s+")

# Roles que consideramos "navegación" (clicables que llevan a otra vista).
_NAV_ROLES = ("button", "link", "menuitem", "tab")
# Región de contenido principal: primer candidato que EXISTA y sea visible; si ninguno, body.
_CONTENT_CANDIDATES = (
    "main", "[role=main]", "#app-content", ".app-content",
    "#content", ".content", ".page-content", "[role=region]",
)
# Chrome típico que NO es navegación real (logo, avatar/iniciales, salir...): se descarta
# SOLO en el fallback sin landmark, donde no podemos apoyarnos en el `<nav>`.
_CHROME_DENY = re.compile(
    r"^(log ?out|sign ?out|log ?in|sign ?in|profile|account|notifications?|search"
    r"|menu|toggle|options?|[a-z]{1,3})$",
    re.IGNORECASE,
)
# Extrae `- rol "nombre"` de un aria_snapshot (YAML). El nombre puede traer espacios de
# ligaduras de iconos; se normaliza aparte.
_SNAP_ROW = re.compile(r'-\s+(\w+)\s+"([^"]*)"')
_HEADING_ROW = re.compile(r'-\s+heading\s+"([^"]+)"')


def _clean(text: str | None) -> str:
    return _WS.sub(" ", text or "").strip()


def _hash(text: str) -> str:
    return hashlib.md5((text or "").encode("utf-8", "ignore")).hexdigest()[:16]


@dataclass(slots=True)
class ViewKnowledge:
    """Inventario consultable de UNA vista: lo que un agente percibe y puede accionar."""

    label: str                 # etiqueta con que se llegó ("(inicio)" para la home)
    url: str
    title: str
    content: str               # aria_snapshot de la región de contenido (rico, LLM-friendly)
    nav: list[str] = field(default_factory=list)         # menú (solo en la home)
    fields: list[dict] = field(default_factory=list)     # campos de formulario (name/label/opciones)
    columns: list[str] = field(default_factory=list)     # cabeceras de tabla
    shot: str | None = None    # captura JPEG base64 (contexto visual para el planner)

    @property
    def signature(self) -> str:
        # IDENTIDAD de vista para deduplicar: ruta + fragmento + título + hash del contenido.
        # El hash del aria_snapshot incluye el TEXTO del cuerpo (no solo botones), así que dos
        # secciones distintas con botones parecidos NO colisionan (arregla el dedup pobre previo).
        p = urlparse(self.url)
        return f"{p.path}#{p.fragment}|{self.title}|{_hash(self.content)}"

    def to_prompt(self, *, is_home: bool = False) -> str:
        out: list[str] = []
        if is_home:
            out.append(f"PÁGINA DE INICIO ({urlparse(self.url).path})")
            out.append(
                "ELEMENTOS DE NAVEGACIÓN (clicables; usa EXACTAMENTE estos textos como target de"
                " 'navigate'):\n"
                + ("\n".join(f"- {n}" for n in self.nav) or "(ninguno detectado)")
            )
        if self.title:
            out.append("TÍTULO: " + self.title)
        if self.content:
            out.append("CONTENIDO (árbol de accesibilidad):\n" + self.content[:1800])
        if self.fields:
            lines = []
            for f in self.fields:
                opts = ""
                if f.get("options"):
                    opts = " opciones=[" + ", ".join(f["options"][:6]) + "]"
                name = f.get("name") or ""
                label = f.get("label") or "(sin etiqueta)"
                lines.append(f"{label} [name={name}, tipo={f.get('type')}]{opts}")
            out.append("CAMPOS DE FORMULARIO:\n" + "\n".join(lines[:35]))
        if self.columns:
            out.append("COLUMNAS DE TABLA: " + " | ".join(self.columns[:12]))
        return "\n\n".join(out)


# JS que, dado el elemento raíz de la región de contenido, devuelve campos de formulario
# (con el value real de los <select>) y cabeceras de tabla. Se ejecuta sobre el locator de
# la región para que quede acotado al contenido, no al chrome.
_FIELDS_JS = r"""
(root) => {
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const fields = [];
  for (const el of root.querySelectorAll('input, select, textarea')) {
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    if (type === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;              // invisible
    const name = el.getAttribute('name') || '';
    let label = '';
    const id = el.getAttribute('id');
    if (id) { const l = root.querySelector('label[for="' + CSS.escape(id) + '"]'); if (l) label = clean(l.innerText); }
    if (!label) label = el.getAttribute('aria-label') || el.getAttribute('placeholder') || '';
    let options = [];
    if (el.tagName.toLowerCase() === 'select') {
      options = [...el.options].slice(0, 8).map((o) => clean(o.textContent) + ' (value=' + o.value + ')');
    }
    fields.push({ name, label: clean(label), type, options });
  }
  const columns = [...root.querySelectorAll('table thead th')]
    .map((th) => clean(th.innerText)).filter(Boolean).slice(0, 12);
  return { fields: fields.slice(0, 35), columns };
}
"""


# Devuelve un locator EXISTENTE y visible para la región de contenido, o el body si ninguno
# de los candidatos aparece. Nunca pide aria_snapshot de algo inexistente (evita el cuelgue).
async def _content_region(page):
    for sel in _CONTENT_CANDIDATES:
        loc = page.locator(sel).first
        with contextlib.suppress(Exception):
            if await loc.count() and await loc.is_visible():
                return loc, sel
    return page.locator("body").first, "body"


# Locator del landmark de navegación (nav / role=navigation), o None si la app no lo marca.
async def _nav_region(page):
    for sel in ("nav", "[role=navigation]"):
        loc = page.locator(sel).first
        with contextlib.suppress(Exception):
            if await loc.count() and await loc.is_visible():
                return loc
    return None


def _names_from_snapshot(snapshot: str, roles=_NAV_ROLES) -> list[str]:
    # Extrae nombres accesibles de los ítems clicables, normalizados, deduplicados y EN ORDEN.
    seen: set[str] = set()
    out: list[str] = []
    for role, raw in _SNAP_ROW.findall(snapshot):
        if role not in roles:
            continue
        name = _clean(raw)
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


# Descubre los ítems del menú (SIN tope). Preferimos el landmark de navegación; si la app no
# lo tiene, caemos a roles navegables de toda la página descartando chrome evidente.
async def discover_nav(page) -> list[str]:
    region = await _nav_region(page)
    if region is not None:
        with contextlib.suppress(Exception):
            return _names_from_snapshot(await region.aria_snapshot())
    # Fallback sin landmark: links/menuitems/tabs de toda la página (los `button` sueltos se
    # omiten por seguridad: pueden ser acciones destructivas del contenido), sin chrome.
    with contextlib.suppress(Exception):
        body_snap = await page.locator("body").aria_snapshot()
        names = _names_from_snapshot(body_snap, roles=("link", "menuitem", "tab"))
        return [n for n in names if not _CHROME_DENY.match(n)]
    return []


# Captura la vista actual como JPEG base64 (contexto visual para el planner). Nunca lanza.
async def _shot(page) -> str | None:
    try:
        buf = await page.screenshot(type="jpeg", quality=55)
        return base64.b64encode(buf).decode()
    except Exception:
        return None


# PERCEPCIÓN: lee la vista actual y devuelve su conocimiento. Es el primitivo que comparten el
# explorador batch y el agente en vivo ("analiza y guarda la vista").
async def read_view(page, *, label: str = "(vista)", want_nav: bool = False,
                    want_shot: bool = True) -> ViewKnowledge:
    region, _sel = await _content_region(page)
    content = ""
    with contextlib.suppress(Exception):
        content = await region.aria_snapshot()

    # Título: primer heading del contenido; si no hay, el <title> de la página.
    m = _HEADING_ROW.search(content)
    title = _clean(m.group(1)) if m else ""
    if not title:
        with contextlib.suppress(Exception):
            title = _clean(await page.title())

    fields: list[dict] = []
    columns: list[str] = []
    with contextlib.suppress(Exception):
        data = await region.evaluate(_FIELDS_JS)
        fields = data.get("fields", [])
        columns = data.get("columns", [])

    nav = await discover_nav(page) if want_nav else []
    shot = await _shot(page) if want_shot else None

    return ViewKnowledge(
        label=label, url=page.url, title=title, content=content,
        nav=nav, fields=fields, columns=columns, shot=shot,
    )


# Tras un clic, espera a que el TEXTO de la región de contenido cambie (la SPA/servidor pinta
# la vista nueva). DEVUELVE si cambió de verdad: el llamador registra el hueco de cobertura en
# vez de tragarse un timeout y leer una vista vieja.
async def wait_for_content_change(page, before: str, timeout: float = 4000) -> bool:  # noqa: ASYNC109
    changed = False
    try:
        await page.wait_for_function(
            "(prev) => {"
            " const cands = ['main','[role=main]','#app-content','.app-content','#content','.content'];"
            " let el = null; for (const s of cands) { el = document.querySelector(s); if (el) break; }"
            " el = el || document.body;"
            " const t = (el.innerText || '').replace(/\\s+/g, ' ').trim();"
            " return t.length > 0 && t !== prev;"
            " }",
            arg=before,
            timeout=timeout,
        )
        changed = True
    except Exception:
        changed = False  # timeout real: se devuelve para que el llamador lo anote
    await page.wait_for_timeout(250)  # margen para renders tardíos
    return changed


# Texto plano de la región de contenido (para el "antes" de wait_for_content_change).
async def content_text(page) -> str:
    region, _ = await _content_region(page)
    with contextlib.suppress(Exception):
        return _clean(await region.inner_text())
    return ""
