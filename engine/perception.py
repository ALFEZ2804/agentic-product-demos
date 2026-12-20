# Capa de PERCEPCIÓN del agente en vivo. Dada una página ya abierta, construye el "conocimiento"
# de la vista actual leyendo el ÁRBOL DE ACCESIBILIDAD (roles + nombres accesibles), no
# heurísticos de CSS/innerText frágiles.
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

import contextlib
import json
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

log = logging.getLogger(__name__)

_WS = re.compile(r"\s+")
# Presupuestos de `to_prompt()`, en caracteres. Holgados a propósito: el agente debe ver la página
# entera para poder responder por cualquier fila. Las filas se recortan enteras, nunca a medias.
_TABLE_BUDGET = 4000
_TREE_BUDGET = 6000

# Roles que consideramos "navegación" (clicables que llevan a otra vista).
_NAV_ROLES = ("button", "link", "menuitem", "tab")
# Región de contenido: primer candidato visible; si ninguno, body. Los diálogos van primeros
# porque un modal abierto ES la pantalla, y suele colgar de <body>, fuera de <main>.
_CONTENT_CANDIDATES = (
    "dialog[open]",
    "[role=dialog]",
    ".modal",  # sin sufijo de estado: de `.in` (Bootstrap 3) y `.show` (4/5) se encarga el filtro
    "main",
    "[role=main]",
    "#app-content",
    ".app-content",
    "#content",
    ".content",
    ".page-content",
    "[role=region]",
)
# Chrome que NO es navegación real (logo, avatar, salir...), descartado solo en el fallback sin
# landmark. Solo nombres concretos: filtrar cualquier palabra de 1-3 letras se comía siglas de
# sección reales de un B2B (CRM, API, SEO, FAQ, Ads) y el agente no podía ni verlas ni navegarlas.
_CHROME_DENY = re.compile(
    r"^(log ?out|sign ?out|log ?in|sign ?in|profile|account|notifications?|search"
    r"|menu|toggle|options?|close|back|ok|x)$",
    re.IGNORECASE,
)
# Nombres del aria_snapshot. Admiten comillas escapadas: si no, un `<h1>Informe "Q3"</h1>` se
# percibe cortado y ese título roto acaba dicho en voz alta.
_QUOTED = r'"((?:[^"\\]|\\.)*)"'
_SNAP_ROW = re.compile(r"-\s+(\w+)\s+" + _QUOTED)
_HEADING_ROW = re.compile(r"-\s+heading\s+" + _QUOTED)

# Ruido del snapshot, que se come el presupuesto de contexto antes de llegar a los datos:
# los `/url:` (el agente actúa por texto visible, nunca por href) y el subárbol de las tablas
# (va aparte y estructurado en `columns`/`rows`). El nombre de la tabla es opcional en la
# serialización de Playwright. Ambas reglas son del FORMATO, no del idioma ni del framework.
_URL_LINE = re.compile(r"^\s*-\s+/url:")
_TABLE_LINE = re.compile(r'^(\s*)-\s+table(?:\s+"(?:[^"\\]|\\.)*")?:?\s*$')
# Nodo sin nombre accesible. Playwright los emite sin comillas (`- link:`), no como `- link ""`.
_EMPTY_NODE = re.compile(r"^\s*-\s+\w+:?\s*$")


def _denoise(snapshot: str) -> str:
    """Quita del aria_snapshot lo que no ayuda a decidir ni a narrar, conservando la estructura."""
    lines = [ln for ln in snapshot.split("\n") if not _URL_LINE.match(ln)]
    out: list[str] = []
    saltando_tabla: int | None = None  # indentación de la tabla que se está colapsando
    for i, line in enumerate(lines):
        indent = len(line) - len(line.lstrip())
        if saltando_tabla is not None:
            if line.strip() and indent <= saltando_tabla:
                saltando_tabla = None
            else:
                continue
        m = _TABLE_LINE.match(line)
        if m:
            saltando_tabla = len(m.group(1))
            out.append(
                f"{m.group(1)}- table: (columns and rows are listed above, in TABLE ON SCREEN)"
            )
            continue
        # Un nodo sin nombre que se ha quedado sin hijos (su única hija era el /url) no dice nada.
        if _EMPTY_NODE.match(line):
            nxt = next((ln for ln in lines[i + 1 :] if ln.strip()), "")
            if not nxt or (len(nxt) - len(nxt.lstrip())) <= indent:
                continue
        out.append(line)
    return "\n".join(out)


def _clean(text: str | None) -> str:
    return _WS.sub(" ", text or "").strip()


# Deshace el escapado del YAML del aria_snapshot. Solo para nombres SACADOS del snapshot: el
# texto que viene de innerText no lleva escapes y no hay que tocarlo.
def _unescape(text: str) -> str:
    return _clean(text.replace('\\"', '"').replace("\\\\", "\\"))


@dataclass(slots=True)
class ViewKnowledge:
    """Inventario consultable de UNA vista: lo que un agente percibe y puede accionar."""

    label: str  # etiqueta con que se llegó ("(inicio)" para la home)
    url: str
    title: str
    content: str  # aria_snapshot ya limpiado (_denoise) de la región de contenido
    nav: list[str] = field(default_factory=list)  # menú (solo en la home)
    fields: list[dict] = field(default_factory=list)  # campos de formulario (name/label/opciones)
    columns: list[str] = field(default_factory=list)  # cabeceras de tabla
    rows: list[list[str]] = field(default_factory=list)  # primeras filas de la tabla (datos)
    row_count: int = 0  # filas VISIBLES en esta página del listado (ojo: no es el total si pagina)
    rows_unreadable: bool = False  # hay filas pero no se pudieron leer (≠ tabla vacía)

    def __post_init__(self) -> None:
        # "ilegible" y "tengo las filas" son excluyentes: si hay filas, no puede ser ilegible.
        # Ancla la invariante en el tipo para que el agente no diga "no pude leer" con filas leídas.
        if self.rows:
            self.rows_unreadable = False

    # En INGLÉS, igual que el system prompt: esto entra entero en el contexto del modelo, y
    # mezclarle español mientras se le pide que hable el idioma del cliente lo empuja a cambiar
    # de idioma solo. Los comentarios del código siguen en español; lo que ve el modelo, no.
    def to_prompt(self, *, is_home: bool = False) -> str:
        out: list[str] = []
        if is_home:
            out.append(f"HOME PAGE ({urlparse(self.url).path})")
            out.append(
                "NAVIGATION ITEMS (clickable; use EXACTLY these texts as the target of"
                " 'navigate'):\n" + ("\n".join(f"- {n}" for n in self.nav) or "(none detected)")
            )
        if self.title:
            out.append("TITLE: " + self.title)
        # Los datos duros van antes del árbol: quien llama recorta por longitud, así que el recorte
        # tiene que morder el relleno y no el contenido.
        if self.columns or self.rows or self.rows_unreadable:
            block = []
            if self.columns:
                block.append("columns: " + " | ".join(self.columns[:12]))
            if self.rows:
                # Recorte por filas enteras: una fila partida ("- John Smith | john@exam") se lee
                # como un dato completo y acaba citada de memoria.
                usadas: list[str] = []
                gastado = 0
                for r in self.rows:
                    linea = "  - " + " | ".join(r)
                    if usadas and gastado + len(linea) > _TABLE_BUDGET:
                        break
                    usadas.append(linea)
                    gastado += len(linea)
                # "visibles en esta página" y no "en total": con paginación, el total del producto
                # está en el paginador, no en el DOM.
                block.append(
                    f"rows ({len(usadas)} of {self.row_count} visible on THIS page; if the list is"
                    " paginated this is NOT the product's total — do not present it as such):"
                )
                block += usadas
                if len(usadas) < len(self.rows):
                    block.append(f"  … and {len(self.rows) - len(usadas)} more rows not shown")
            elif self.rows_unreadable:
                block.append(
                    f"({self.row_count} rows are on screen but I could NOT read their cells:"
                    " say you can't read them, do NOT say the table is empty)"
                )
            elif self.columns:
                block.append("(the table has no rows: it is genuinely EMPTY)")
            out.append("TABLE ON SCREEN:\n" + "\n".join(block))
        if self.fields:
            lines = []
            for idx, f in enumerate(self.fields, 1):
                opts = ""
                if f.get("options"):
                    opts = " options=[" + ", ".join(f["options"][:6]) + "]"
                name = f.get("name") or ""
                label = f.get("label") or "(unlabelled)"
                if f.get("value"):
                    opts += f" value={f['value']!r}"
                if f.get("status"):
                    opts += " " + f["status"]
                lines.append(f"{idx}. {label} [name={name}, type={f.get('type')}]{opts}")
            out.append("FORM FIELDS:\n" + "\n".join(lines[:35]))
        if self.content:
            out.append("CONTENT (accessibility tree):\n" + self.content[:_TREE_BUDGET])
        return "\n\n".join(out)


# JS que, dado el elemento raíz de la región de contenido, devuelve campos de formulario
# (con el value real de los <select>) y cabeceras de tabla. Se ejecuta sobre el locator de
# la región para que quede acotado al contenido, no al chrome.
_FIELDS_JS = r"""
(root) => {
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const fields = [];
  const controls = [...root.querySelectorAll('input,select,textarea,button[aria-haspopup=listbox]')];
  for (const el of controls) {
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    if (type === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(el).visibility === 'hidden') continue;
    const name = el.getAttribute('name') || '';
    let label = '';
    const id = el.getAttribute('id');
    if (id) { const l = root.querySelector('label[for="' + CSS.escape(id) + '"]'); if (l) label = clean(l.innerText); }
    if (!label) label = el.getAttribute('aria-label') || el.labels?.[0]?.innerText ||
      el.getAttribute('placeholder') || '';
    if (!label && el.tagName === 'BUTTON')
      label = el.parentElement.parentElement?.querySelector(':scope > label')?.innerText || el.innerText;
    let options = [];
    if (el.tagName.toLowerCase() === 'select') {
      options = [...el.options].slice(0, 8).map((o) => clean(o.textContent) + ' (value=' + o.value + ')');
    }
    const val = (
      type !== 'password' && type !== 'checkbox' && type !== 'radio' && el.tagName !== 'SELECT'
    ) ? clean(el.value).slice(0, 80) : '';
    const status = [
      el.required && "required", el.disabled && "disabled", el.readOnly && "readonly",
      el.validity && !el.validity.valid && "invalid",
      el.getAttribute("aria-invalid") === "true" && "invalid",
      el.tagName === "SELECT" && "selected=" + clean(el.selectedOptions[0]?.textContent),
    ].filter(Boolean).join(" ");
    fields.push({ name, label: clean(label), type: el.tagName === 'BUTTON' ? 'popup' : type,
      options, value: val, status, top: r.top, left: r.left });
  }
  fields.sort((a,b) => Math.abs(a.top-b.top) < 5 ? a.left-b.left : a.top-b.top);
  for (const f of fields) {
    delete f.top;
    delete f.left;
  }
  // La TABLA de la vista, como datos: el snapshot la trae, pero tan abajo y tan verbosa que el
  // recorte se la comía siempre. Se coge la que MÁS filas tiene, no la primera del DOM: un panel
  // puede abrir con una tabla de filtros y narrar esa deja el listado real invisible.
  let table = null, mejor = -1;
  for (const t of root.querySelectorAll('table')) {
    const n = t.querySelectorAll(':scope > tbody > tr').length;
    if (n > mejor) { mejor = n; table = t; }
  }
  const heads = [];
  let rows = [], total = 0, unreadable = false;
  if (table) {
    let hrow = table.querySelector('thead tr:last-of-type');   // la fila fina, no la de grupos
    let cabecera = null;
    // Sin <thead>, una primera fila de <th> en el <tbody> también es cabecera.
    if (!hrow) {
      const primera = table.querySelector(':scope > tbody > tr');
      if (primera && primera.querySelector(':scope > th')) { hrow = primera; cabecera = primera; }
    }
    // Se indexa por número de COLUMNA expandiendo colspan, no por posición del <th>: con dos
    // tablas, un thead de varias filas o un <th scope="row">, indexar por posición desplaza los
    // valores una columna y el agente acaba diciendo que el contacto se llama "alice@x.com".
    let col = 0;
    for (const th of (hrow ? hrow.querySelectorAll(':scope > th, :scope > td') : [])) {
      const name = clean(th.innerText);
      if (name && heads.length < 12) heads.push({ i: col, name });
      col += th.colSpan || 1;
    }
    // Solo filas visibles e hijas directas: las plegadas no están en pantalla y una tabla anidada
    // en una celda no es esta tabla. El tope de 50 es una red ante un listado sin paginar.
    const trs = [...table.querySelectorAll(':scope > tbody > tr')]
      .filter((tr) => tr !== cabecera && tr.offsetParent !== null);
    total = trs.length;
    rows = trs.slice(0, 50).map((tr) => {
      const cells = [...tr.querySelectorAll(':scope > th, :scope > td')];   // th de fila incluido
      return heads.map((h) => (cells[h.i] ? clean(cells[h.i].innerText).slice(0, 60) : '') || '—');
    }).filter((r) => r.some((c) => c !== '—'));
    // Solo es "ilegible" si había cabeceras: sin ellas el fallo es nuestro, y hacerle decir que
    // no puede leer lo que sí se ve sería otra mentira.
    unreadable = total > 0 && rows.length === 0 && heads.length > 0;
  }
  const columns = heads.map((h) => h.name);
  const secrets = [...root.querySelectorAll('input[type="password"]')]
    .map((el) => el.value)
    .filter((v) => v && v.length > 0);
  return { fields: fields.slice(0, 35), columns, rows, total, unreadable, secrets };
}
"""


# Devuelve un locator EXISTENTE y visible para la región de contenido, o el body si ninguno
# de los candidatos aparece. Nunca pide aria_snapshot de algo inexistente (evita el cuelgue).
async def _content_region(page):
    for sel in _CONTENT_CANDIDATES:
        # El filtro de visibilidad va dentro del selector: con `.first` + `is_visible()` bastaba
        # que el primer nodo estuviera oculto para descartar el candidato, y las apps con Bootstrap
        # dejan varios contenedores de modal ocultos y permanentes en el DOM.
        loc = page.locator(sel).locator("visible=true").first
        with contextlib.suppress(Exception):
            if await loc.count():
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
        name = _unescape(raw)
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


# PERCEPCIÓN: lee la vista actual y devuelve su conocimiento ("analiza y guarda la vista").
async def read_view(page, *, label: str = "(vista)", want_nav: bool = False) -> ViewKnowledge:
    region, _sel = await _content_region(page)
    raw = ""
    with contextlib.suppress(Exception):
        raw = await region.aria_snapshot()
    # `_denoise` queda fuera del suppress: es transformación pura, y tragarse un fallo suyo dejaría
    # `content` vacío, y una vista sin contenido se percibe como una pantalla en blanco.
    # Los portales de menús y diálogos pueden ser hermanos de main.
    if _sel != "body":
        overlays = page.locator(
            "[role=listbox]:visible,[role=dialog]:visible,[role=alert]:visible,[role=menu]:visible"
        )
        for overlay in (await overlays.all())[:4]:
            try:
                extra = await overlay.aria_snapshot(timeout=350)
                if extra and extra.strip() not in raw:
                    raw = extra + "\n" + raw
            except Exception as exc:
                log.debug("overlay disappeared: %s", type(exc).__name__)
    content = _denoise(raw)

    # Título: primer heading del contenido; si no hay, el <title> de la página.
    m = _HEADING_ROW.search(content)
    title = _unescape(m.group(1)) if m else ""
    if not title:
        with contextlib.suppress(Exception):
            title = _clean(await page.title())

    fields: list[dict] = []
    columns: list[str] = []
    rows: list[list[str]] = []
    row_count = 0
    unreadable = False
    try:
        data = await region.evaluate(_FIELDS_JS)
        fields = data.get("fields", [])
        columns = data.get("columns", [])
        rows = data.get("rows", [])
        row_count = data.get("total", 0)
        unreadable = bool(data.get("unreadable"))
        for secret in data.get("secrets") or ():
            if secret and secret in content:
                content = content.replace(secret, "•••")
    except Exception as e:  # noqa: BLE001
        # Sin log, una percepción fallida es indistinguible de una vista que no tiene tabla.
        log.warning("no se pudieron leer campos/tabla de %s: %s", page.url, e)

    nav = await discover_nav(page) if want_nav else []

    return ViewKnowledge(
        label=label,
        url=page.url,
        title=title,
        content=content,
        nav=nav,
        fields=fields,
        columns=columns,
        rows=rows,
        row_count=row_count,
        rows_unreadable=unreadable,
    )


# Espera a que el texto de la región cambie tras una acción. Devuelve True si cambió, False si se
# agotó el tope y None si no se pudo determinar; el llamador DEBE mirarlo, porque un False
# silenciado significa leer y narrar la vista anterior.
#
# Los candidatos salen de `_CONTENT_CANDIDATES` en vez de repetirse aquí: cuando las dos listas se
# desincronizaron, el que espera vigilaba una región distinta de la que luego se percibe.
_CONTROL_STATE = """() => JSON.stringify([...document.querySelectorAll(
  'input:not([type=password]):not([type=hidden]),textarea,select,[aria-expanded],[aria-selected],[aria-invalid],[role=alert],[role=listbox],[role=dialog],[role=menu],button'
)].filter(e => e.getClientRects().length).slice(0,120).map(e => [
  e.value, e.checked, e.disabled, e.validity?.valid, e.getAttribute('aria-expanded'),
  e.getAttribute('aria-selected'), e.getAttribute('aria-invalid'),
  e.matches('[role=alert],[role=listbox],[role=dialog],[role=menu]') ? e.innerText : ''
]))"""


async def control_state(page) -> str:
    return await page.evaluate(_CONTROL_STATE)


async def wait_for_content_change(
    page,
    before: str | None,
    timeout: float = 4000,  # noqa: ASYNC109
    *,
    controls: str | None = None,
) -> bool | None:
    if before is None:
        # Sin línea base no hay con qué comparar, y usar "" haría que el predicado fuera cierto en
        # la primera evaluación: la espera volvería al instante sin haber esperado nada.
        log.warning("sin línea base para esperar el cambio de contenido; se espera a ciegas")
        await page.wait_for_timeout(min(timeout, 1200))
        return None
    changed = False
    try:
        await page.wait_for_function(
            "([prev, controls]) => {"
            f" if (controls !== null && ({_CONTROL_STATE})() !== controls) return true;"
            f" const cands = {json.dumps(list(_CONTENT_CANDIDATES))};"
            # Primer nodo VISIBLE de cada selector, igual que `_content_region`. Se comprueba
            # `visibility` además de los rects: un elemento con `visibility:hidden` tiene rects pero
            # Playwright lo da por oculto, así que sin esto el que espera y el que percibe divergen.
            " const visible = (c) => c.getClientRects().length"
            "   && getComputedStyle(c).visibility !== 'hidden';"
            " let el = null;"
            " for (const s of cands) {"
            "   for (const c of document.querySelectorAll(s)) {"
            "     if (visible(c)) { el = c; break; } }"
            "   if (el) break; }"
            " el = el || document.body;"
            " const t = (el.innerText || '').replace(/\\s+/g, ' ').trim();"
            " return t.length > 0 && t !== prev;"
            " }",
            arg=[before, controls],
            timeout=timeout,
        )
        changed = True
    except Exception:
        changed = False  # timeout real: se devuelve para que el llamador lo anote
    # Margen para renders tardíos, más corto si el cambio ya está confirmado: ahí solo falta el
    # último repintado, y cada milisegundo aquí es silencio entre la pantalla nueva y la voz.
    await page.wait_for_timeout(120 if changed else 250)
    return changed


# Texto plano de la región de contenido (para el "antes" de wait_for_content_change). Devuelve None
# si NO se pudo leer (región desmontándose, que es lo normal justo al abrirse un modal): "" mentía,
# porque es indistinguible de una región legítimamente vacía y anulaba la espera del llamador.
async def content_text(page) -> str | None:
    region, _ = await _content_region(page)
    try:
        return _clean(await region.inner_text())
    except Exception as e:  # noqa: BLE001
        log.warning("no se pudo leer el texto de la región (base de la espera): %s", e)
        return None
