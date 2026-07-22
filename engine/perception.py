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
import json
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

log = logging.getLogger(__name__)

_WS = re.compile(r"\s+")
# Presupuesto del bloque de filas dentro de `to_prompt()`, aplicado por filas ENTERAS. Da para
# ~50 filas de listado: la idea es que el agente vea la PÁGINA COMPLETA que hay en pantalla y
# pueda responder sobre cualquier fila, no una muestra. Cabe porque `_denoise` quitó el ruido que
# antes dominaba la percepción (medido en Mautic: el árbol pasa de 17.917 a 864 caracteres).
# Sigue habiendo tope porque una tabla sin paginar puede traer miles de filas.
_TABLE_BUDGET = 4000
# Recorte del árbol de accesibilidad dentro de `to_prompt()`. Holgado por el mismo motivo: ya
# limpio, una vista de listado ocupa menos de 1 KB, así que esto casi nunca llega a morder.
_TREE_BUDGET = 6000

# Roles que consideramos "navegación" (clicables que llevan a otra vista).
_NAV_ROLES = ("button", "link", "menuitem", "tab")
# Región de contenido principal: primer candidato que EXISTA y sea visible; si ninguno, body.
# Los DIÁLOGOS van PRIMEROS a propósito: si hay un modal abierto, el modal ES la pantalla, y
# suele montarse como hermano de `<main>` (en `<body>`), así que percibir la región de siempre
# devolvía la vista de detrás y el agente decía no ver el formulario que estaba delante.
_CONTENT_CANDIDATES = (
    "dialog[open]",
    "[role=dialog]",
    ".modal",  # sin sufijo de estado: `.in` (Bootstrap 3) y `.show` (4/5) los cubre la visibilidad
    "main",
    "[role=main]",
    "#app-content",
    ".app-content",
    "#content",
    ".content",
    ".page-content",
    "[role=region]",
)
# Chrome típico que NO es navegación real (logo, avatar/iniciales, salir...): se descarta
# SOLO en el fallback sin landmark, donde no podemos apoyarnos en el `<nav>`.
_CHROME_DENY = re.compile(
    r"^(log ?out|sign ?out|log ?in|sign ?in|profile|account|notifications?|search"
    r"|menu|toggle|options?|[a-z]{1,3})$",
    re.IGNORECASE,
)
# Extrae `- rol "nombre"` de un aria_snapshot (YAML). El nombre puede traer espacios de
# ligaduras de iconos; se normaliza aparte. El cuerpo admite comillas ESCAPADAS (`\"`): con
# `[^"]*` un `<h1>Informe "Q3" de ventas</h1>` se percibía como `Informe \` y ese título roto
# llegaba a la voz y al conocimiento acumulado.
_QUOTED = r'"((?:[^"\\]|\\.)*)"'
_SNAP_ROW = re.compile(r"-\s+(\w+)\s+" + _QUOTED)
_HEADING_ROW = re.compile(r"-\s+heading\s+" + _QUOTED)

# RUIDO del aria_snapshot: gasta presupuesto de contexto sin aportar nada al agente.
# - `/url:`: el agente actúa por TEXTO visible (get_by_role(name=)), nunca por href.
# - el subárbol de una `- table:`: en un listado es la mayor parte del snapshot, y va aparte y
#   estructurado en `columns`/`rows`, así que aquí solo estorba. Se colapsa a una línea.
# Medido en Mautic: entre las dos cosas se comían el recorte ENTERO antes de llegar a la primera
# fila de datos, y el agente veía tablas con cabecera y sin contenido y decía que estaban vacías.
#
# Ambas reglas son ESTRUCTURALES (formato del snapshot de Playwright), no dependen del idioma de
# la app ni de su framework: se probó antes reescribiendo la fórmula inglesa "Click to sort rows
# by X" que usan las cabeceras ordenables, y eso sí era arreglar UNA app en vez del problema.
_URL_LINE = re.compile(r"^\s*-\s+/url:")
# El nombre accesible es OPCIONAL: Playwright serializa `- table "Contact list":` cuando la tabla
# tiene <caption> o aria-label. Exigiendo `- table:` a secas, esas tablas se libraban del colapso y
# su subárbol entero (celda a celda) sobrevivía, duplicando en el árbol las filas que ya van
# estructuradas aparte. La regla dejaba de ser estructural y pasaba a depender de si la app pone
# caption, que es justo el tipo de dependencia que se quería quitar.
_TABLE_LINE = re.compile(r'^(\s*)-\s+table(?:\s+"(?:[^"\\]|\\.)*")?:?\s*$')
# Nodo SIN nombre accesible. Playwright los serializa sin comillas (`- link:`), no como `- link ""`:
# con el patrón entrecomillado esta regla no casaba NUNCA y la rama entera era código muerto.
_EMPTY_NODE = re.compile(r"^\s*-\s+\w+:?\s*$")


def _denoise(snapshot: str) -> str:
    """Quita del aria_snapshot lo que no ayuda a decidir ni a narrar, conservando la estructura."""
    lines = [ln for ln in snapshot.split("\n") if not _URL_LINE.match(ln)]
    out: list[str] = []
    saltando_tabla: int | None = None  # indentación de la tabla cuyo contenido se está colapsando
    for i, line in enumerate(lines):
        indent = len(line) - len(line.lstrip())
        # Dentro de una tabla: se descartan sus descendientes hasta volver a un nivel superior.
        if saltando_tabla is not None:
            if line.strip() and indent <= saltando_tabla:
                saltando_tabla = None
            else:
                continue
        m = _TABLE_LINE.match(line)
        if m:
            saltando_tabla = len(m.group(1))
            out.append(f"{m.group(1)}- table: (columnas y filas van aparte, en TABLA EN PANTALLA)")
            continue
        # Un nodo sin nombre que además se ha quedado sin hijos (su única hija era el /url) no
        # dice nada: se cae. Si conserva hijos, se mantiene para no dejarlos huérfanos.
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


def _hash(text: str) -> str:
    return hashlib.md5((text or "").encode("utf-8", "ignore")).hexdigest()[:16]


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
    shot: str | None = None  # captura JPEG base64 (contexto visual para el planner)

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
                " 'navigate'):\n" + ("\n".join(f"- {n}" for n in self.nav) or "(ninguno detectado)")
            )
        if self.title:
            out.append("TÍTULO: " + self.title)
        # ORDEN DELIBERADO: los datos duros (tabla, campos) van ANTES del árbol de accesibilidad,
        # porque el llamador recorta por longitud. Con el árbol delante, el recorte se comía justo
        # lo que el agente necesita para narrar con verdad y dejaba el relleno.
        if self.columns or self.rows or self.rows_unreadable:
            block = []
            if self.columns:
                block.append("columnas: " + " | ".join(self.columns[:12]))
            if self.rows:
                # Presupuesto PROPIO y recorte por filas ENTERAS. Sin él, el recorte por caracteres
                # del llamador parte una fila por la mitad y "- John Smith | john@exam" se lee como
                # un dato completo: el agente acaba citando de memoria un correo que no existe.
                usadas: list[str] = []
                gastado = 0
                for r in self.rows:
                    linea = "  - " + " | ".join(r)
                    if usadas and gastado + len(linea) > _TABLE_BUDGET:
                        break
                    usadas.append(linea)
                    gastado += len(linea)
                # "visibles en esta página" y no "en total": son los <tr> de ESTE DOM. En un listado
                # paginado, decir "de 30 en total" llevaba al agente a soltar "tienes 30 contactos"
                # cuando el paginador de la pantalla pone "1-30 of 4231".
                block.append(
                    f"filas ({len(usadas)} de {self.row_count} visibles en esta página; si hay"
                    " paginación NO es el total del producto, no lo presentes como tal):"
                )
                block += usadas
                if len(usadas) < len(self.rows):
                    block.append(f"  … y {len(self.rows) - len(usadas)} filas más sin mostrar")
            elif self.rows_unreadable:
                block.append(
                    f"(hay {self.row_count} filas en pantalla pero NO he podido leer sus celdas:"
                    " di que no puedes leerlas, NO digas que la tabla está vacía)"
                )
            elif self.columns:
                block.append("(la tabla no tiene filas: está VACÍA de verdad)")
            out.append("TABLA EN PANTALLA:\n" + "\n".join(block))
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
        if self.content:
            out.append("CONTENIDO (árbol de accesibilidad):\n" + self.content[:_TREE_BUDGET])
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
  // TABLA de la región, como DATOS: el aria_snapshot las trae, pero tan abajo y tan verbosas que
  // el recorte de contexto se las comía siempre. Aquí van compactas y arriba.
  //
  // Todo se acota a la MISMA tabla y se indexa por número de COLUMNA (expandiendo colspan), no por
  // posición del <th>. Indexar por posición desalinea fila y cabecera en tres formas de tabla muy
  // corrientes: dos tablas en la vista, un <thead> de varias filas, y una primera columna hecha
  // con <th scope="row">. Desalineada, la narración atribuye cada valor a la columna de al lado:
  // el agente llega a decir que un contacto se llama "alice@x.com".
  // La tabla con MÁS filas de datos, no la primera del DOM: un panel puede abrir con una tabla de
  // filtros o de totales antes del listado, y narrar esa es narrar la pantalla equivocada mientras
  // el listado real queda invisible.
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
    // Sin <thead>, una primera fila de <th> dentro del <tbody> es cabecera igual: es una forma
    // corriente de marcarla, y sin contemplarla la tabla entera se declaraba ILEGIBLE (verificado)
    // y el agente decía en voz alta que no podía leer unas celdas perfectamente visibles.
    if (!hrow) {
      const primera = table.querySelector(':scope > tbody > tr');
      if (primera && primera.querySelector(':scope > th')) { hrow = primera; cabecera = primera; }
    }
    let col = 0;
    for (const th of (hrow ? hrow.querySelectorAll(':scope > th, :scope > td') : [])) {
      const name = clean(th.innerText);
      if (name && heads.length < 12) heads.push({ i: col, name });
      col += th.colSpan || 1;
    }
    // Solo filas VISIBLES y solo las hijas directas de este tbody: las ocultas (detalle plegado)
    // no están en pantalla, y las de una tabla anidada dentro de una celda no son de esta tabla.
    const trs = [...table.querySelectorAll(':scope > tbody > tr')]
      .filter((tr) => tr !== cabecera && tr.offsetParent !== null);
    total = trs.length;
    // TODAS las filas de la página, no una muestra: el agente tiene que poder responder "¿quién
    // es el contacto de Madrid?" sin volver a mirar. El tope de 50 es solo una red de seguridad
    // ante una tabla enorme sin paginar; el presupuesto real lo aplica `to_prompt`.
    rows = trs.slice(0, 50).map((tr) => {
      const cells = [...tr.querySelectorAll(':scope > th, :scope > td')];   // th de fila incluido
      return heads.map((h) => (cells[h.i] ? clean(cells[h.i].innerText).slice(0, 60) : '') || '—');
    }).filter((r) => r.some((c) => c !== '—'));
    // "Ilegible" SOLO si había cabeceras y aun así no salió ninguna fila. Sin cabeceras el fallo
    // es nuestro (no supimos mapear), no de la pantalla, y hacerle decir que no puede leer lo que
    // sí se ve sería una mentira nueva creada por el mecanismo que existe para evitar mentiras.
    unreadable = total > 0 && rows.length === 0 && heads.length > 0;
  }
  const columns = heads.map((h) => h.name);
  return { fields: fields.slice(0, 35), columns, rows, total, unreadable };
}
"""


# Devuelve un locator EXISTENTE y visible para la región de contenido, o el body si ninguno
# de los candidatos aparece. Nunca pide aria_snapshot de algo inexistente (evita el cuelgue).
async def _content_region(page):
    for sel in _CONTENT_CANDIDATES:
        # El filtro de visibilidad va DENTRO del selector, no en un is_visible() posterior: con
        # `.first` + is_visible() bastaba que el primer nodo que casara estuviera oculto para
        # descartar el candidato entero, aunque hubiera otro visible detrás. Las apps con Bootstrap
        # dejan varios contenedores de modal ocultos y permanentes en el DOM (en el Mautic de
        # pruebas hay cinco), así que el modal abierto se perdía y se percibía la vista de detrás.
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


# Captura la vista actual como JPEG base64 (contexto visual para el planner). Nunca lanza.
async def _shot(page) -> str | None:
    try:
        buf = await page.screenshot(type="jpeg", quality=55)
        return base64.b64encode(buf).decode()
    except Exception:
        return None


# PERCEPCIÓN: lee la vista actual y devuelve su conocimiento. Es el primitivo que comparten el
# explorador batch y el agente en vivo ("analiza y guarda la vista").
async def read_view(
    page, *, label: str = "(vista)", want_nav: bool = False, want_shot: bool = True
) -> ViewKnowledge:
    region, _sel = await _content_region(page)
    raw = ""
    with contextlib.suppress(Exception):
        raw = await region.aria_snapshot()
    # `_denoise` va FUERA del suppress de la E/S: es una transformación pura, y si algún día
    # fallara, tragarlo dejaría `content` vacío. Eso no solo pierde la vista: colapsa `signature`
    # (dos vistas distintas comparten identidad) y el explorador marca la segunda como redundante,
    # con lo que un fallo de percepción acaba narrado como un hecho sobre el producto.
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
    except Exception as e:  # noqa: BLE001
        # Sin esto el bloque de tabla desaparecía del prompt sin dejar rastro, y una percepción
        # fallida es indistinguible de una vista que de verdad no tiene tabla.
        log.warning("no se pudieron leer campos/tabla de %s: %s", page.url, e)

    nav = await discover_nav(page) if want_nav else []
    shot = await _shot(page) if want_shot else None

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
        shot=shot,
    )


# Tras un clic, espera a que el TEXTO de la región de contenido cambie (la SPA/servidor pinta la
# vista nueva). DEVUELVE si cambió: True = cambió, False = se agotó el tope, None = no se pudo
# determinar. El llamador DEBE mirarlo: un False silenciado significa leer y narrar la vista vieja.
#
# La lista de candidatos se genera desde `_CONTENT_CANDIDATES` en vez de repetirse a mano aquí.
# Estaba duplicada y se desincronizó: el que ESPERA vigilaba una región distinta de la que luego se
# PERCIBE, así que un clic que abría un modal o agotaba el tope entero en silencio (~3 s sin voz en
# una demo) o daba por cambiada una vista que no lo estaba.
async def wait_for_content_change(page, before: str | None, timeout: float = 4000) -> bool | None:  # noqa: ASYNC109
    if before is None:
        # Sin línea base no se puede comparar. Y NO vale usar "": el predicado `t !== prev` es
        # cierto en la primera evaluación con prev vacío, así que la espera volvería en ~0 ms y
        # se leería la pantalla anterior — justo el fallo que esta espera existe para evitar.
        log.warning("sin línea base para esperar el cambio de contenido; se espera a ciegas")
        await page.wait_for_timeout(min(timeout, 1200))
        return None
    changed = False
    try:
        await page.wait_for_function(
            "(prev) => {"
            f" const cands = {json.dumps(list(_CONTENT_CANDIDATES))};"
            # Primer nodo VISIBLE de cada selector, no el primero del DOM: es la misma semántica
            # que `_content_region` en Python (`.locator('visible=true').first`). Con
            # `querySelector` bastaba que el primer `.modal` del documento estuviera oculto para
            # saltar al selector siguiente y acabar vigilando `main`; entonces, al abrirse un
            # modal, este predicado no veía cambio ninguno, agotaba el tope entero (medido: 2,76 s
            # de silencio) y encima informaba de que la vista no había cambiado cuando sí lo hizo.
            " let el = null;"
            " for (const s of cands) {"
            "   for (const c of document.querySelectorAll(s)) {"
            "     if (c.getClientRects().length) { el = c; break; } }"
            "   if (el) break; }"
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
