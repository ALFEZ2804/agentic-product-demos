# Capa Python del cursor. El "motor" (dibujar y mover el cursor DENTRO de la página) vive
# en cursor.js. Aquí lo cargamos e inyectamos, y ofrecemos los ayudantes que lo orquestan:
# localizar elementos por texto (solo VISIBLES) y hacer un clic robusto (con plan B por JS).

import contextlib
from pathlib import Path

# Contenido de cursor.js: se inyecta con page.add_init_script(CURSOR_SCRIPT).
CURSOR_SCRIPT = (Path(__file__).parent / "cursor.js").read_text(encoding="utf-8")

# reveal.js: expresión (una función flecha) que se pasa a page.evaluate(_REVEAL_JS, label)
# para desplegar el grupo plegable que contiene un ítem oculto del menú (ver el propio .js).
_REVEAL_JS = (Path(__file__).parent / "reveal.js").read_text(encoding="utf-8")


# Localiza un elemento clicable por su TEXTO, probando por rol accesible y por texto exacto,
# y devolviendo la primera coincidencia VISIBLE (clave: evita coger duplicados ocultos, que
# hacían que el clic esperara 8 s a algo que nunca era clicable). Devuelve un locator o None.
async def resolve_label(page, label):
    getters = [
        lambda: page.get_by_role("link", name=label, exact=True),
        lambda: page.get_by_role("button", name=label, exact=True),
        lambda: page.get_by_role("menuitem", name=label, exact=True),
        lambda: page.get_by_role("tab", name=label, exact=True),
        lambda: page.get_by_text(label, exact=True),
    ]
    for get in getters:
        try:
            loc = get()
            n = await loc.count()
            for i in range(min(n, 6)):  # tope para no barrer listas enormes de homónimos
                item = loc.nth(i)
                try:
                    if await item.is_visible():
                        return item
                except Exception:
                    continue
        except Exception:
            pass
    return None


# Intenta DESPLEGAR el grupo plegable que contiene 'label' con un clic HUMANO: _REVEAL_JS
# marca la cabecera del grupo (sin clicarla) y aquí deslizamos el cursor hasta ella y la
# clicamos de verdad, para que se vea el ratón abrir el submenú. Devuelve True si desplegó.
async def reveal(page, label, state=None):
    try:
        marked = bool(await page.evaluate(_REVEAL_JS, label))
    except Exception:
        return False
    if not marked:
        return False
    header = page.locator('[data-demo-reveal="1"]').first
    try:
        await human_click(page, header, state)  # cursor -> cabecera -> clic visible
        await page.wait_for_timeout(500)  # deja que la animación de despliegue termine
        return True
    except Exception:
        return False
    finally:
        with contextlib.suppress(Exception):
            await page.evaluate(
                "document.querySelectorAll('[data-demo-reveal]')"
                ".forEach((e) => e.removeAttribute('data-demo-reveal'))"
            )


# Localiza por texto; si no está visible, intenta desplegar su grupo (con cursor) y reintenta.
# Es lo que hace que entren ítems anidados (p.ej. Assets/Forms bajo "Components").
async def resolve_or_reveal(page, label, state=None):
    loc = await resolve_label(page, label)
    if loc:
        return loc
    # ¿Ítem dentro de un grupo plegable? Desplegar y reintentar, SIN espera fija (lo oculto
    # no es que vaya tarde: hay que abrir su grupo). Si reveal no aplica, devuelve False.
    if await reveal(page, label, state):
        loc = await resolve_label(page, label)
        if loc:
            return loc
    # No era anidado: quizá la vista aún se estaba pintando tras navegar. Reintento breve.
    await page.wait_for_timeout(400)
    return await resolve_label(page, label)


# Clic "humano": desliza el cursor hasta el elemento y clica. Si el clic normal falla por
# accionabilidad (algo encima, no estable...), cae a un clic por JavaScript (el.click()),
# que dispara el evento igualmente. Así entran secciones que antes daban timeout.
async def human_click(page, locator, state=None):
    with contextlib.suppress(Exception):
        await locator.scroll_into_view_if_needed(timeout=3000)
    await glide_to(page, locator, state)
    try:
        await locator.click(timeout=4000)
    except Exception:
        await locator.evaluate("el => el.click()")  # plan B: clic por JS
    # Pulso visible del clic (el "tap" de cursor.js), para que el clic se perciba en el vídeo.
    with contextlib.suppress(Exception):
        await page.evaluate("window.__clickCursor && window.__clickCursor()")


# Desliza el cursor hasta el centro de un elemento y espera a que la animación termine.
# __moveCursor devuelve una Promesa; page.evaluate la await-ea.
async def glide_to(page, locator, state):
    try:
        box = await locator.bounding_box()
        if not box:
            return
        x = box["x"] + box["width"] / 2
        y = box["y"] + box["height"] / 2
        await page.evaluate("([x, y]) => window.__moveCursor && window.__moveCursor(x, y)", [x, y])
        if state is not None:
            state["x"], state["y"] = x, y
    except Exception:
        pass  # la página puede estar navegando o no tener cursor inyectado: ignoramos


# Recoloca el cursor (al instante) donde estaba antes de navegar, para que no "salte".
async def place_cursor(page, state):
    if not state or state.get("x") is None:
        return
    with contextlib.suppress(Exception):
        await page.evaluate(
            "([x, y]) => window.__placeCursor && window.__placeCursor(x, y)",
            [state["x"], state["y"]],
        )
