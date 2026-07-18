# Capa Python del cursor. El "motor" (dibujar y mover el cursor DENTRO de la página) vive
# en cursor.js. Aquí lo cargamos e inyectamos, y ofrecemos los ayudantes que lo orquestan:
# localizar elementos por texto (solo VISIBLES) y hacer un clic robusto (con plan B por JS).

from pathlib import Path

# Contenido de cursor.js: se inyecta con page.add_init_script(CURSOR_SCRIPT).
CURSOR_SCRIPT = (Path(__file__).parent / "cursor.js").read_text(encoding="utf-8")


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
            for i in range(min(n, 6)):
                item = loc.nth(i)
                try:
                    if await item.is_visible():
                        return item
                except Exception:
                    continue
        except Exception:
            pass
    return None


# Clic "humano": desliza el cursor hasta el elemento y clica. Si el clic normal falla por
# accionabilidad (algo encima, no estable...), cae a un clic por JavaScript (el.click()),
# que dispara el evento igualmente. Así entran secciones que antes daban timeout.
async def human_click(page, locator, state=None):
    try:
        await locator.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass
    await glide_to(page, locator, state)
    try:
        await locator.click(timeout=4000)
    except Exception:
        await locator.evaluate("el => el.click()")  # plan B: clic por JS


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
    try:
        await page.evaluate(
            "([x, y]) => window.__placeCursor && window.__placeCursor(x, y)",
            [state["x"], state["y"]],
        )
    except Exception:
        pass
