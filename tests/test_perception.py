# Percepción: es la capa que decide lo que el agente cree que hay en pantalla, así que un fallo
# aquí no revienta, sale por la voz como una afirmación falsa. De ahí que se cubran sobre todo las
# formas de tabla y de región que hacen que perciba algo distinto de lo que se ve.

from engine.perception import (
    _TABLE_LINE,
    _denoise,
    content_text,
    discover_nav,
    read_view,
    wait_for_content_change,
)

# ---------- tablas: alineación de columnas ----------


async def test_fila_con_th_de_cabecera_no_desplaza_columnas(html):
    # Un <th scope="row"> no es <td>: si se ignora, todos los valores se corren una columna y el
    # agente acaba diciendo que el contacto se llama "alice@x.com".
    page = await html("""
      <main><table>
        <thead><tr><th>Name</th><th>Email</th><th>City</th></tr></thead>
        <tbody><tr><th scope="row">Alice</th><td>alice@x.com</td><td>Madrid</td></tr></tbody>
      </table></main>""")
    vista = await read_view(page)
    assert vista.columns == ["Name", "Email", "City"]
    assert vista.rows == [["Alice", "alice@x.com", "Madrid"]]


async def test_thead_de_dos_filas_usa_la_fila_fina(html):
    # Con cabeceras agrupadas por colspan, contar <th> en vez de columnas inventaba columnas.
    page = await html("""
      <main><table>
        <thead>
          <tr><th colspan="2">Identidad</th><th>Ubicación</th></tr>
          <tr><th>Name</th><th>Email</th><th>City</th></tr>
        </thead>
        <tbody><tr><td>Alice</td><td>alice@x.com</td><td>Madrid</td></tr></tbody>
      </table></main>""")
    vista = await read_view(page)
    assert vista.columns == ["Name", "Email", "City"]
    assert vista.rows == [["Alice", "alice@x.com", "Madrid"]]


async def test_columna_vacia_conserva_su_hueco(html):
    # Filtrar las celdas vacías desplazaba el resto: el valor de "Points" se leía como "Stage".
    page = await html("""
      <main><table>
        <thead><tr><th>Name</th><th>Stage</th><th>Points</th></tr></thead>
        <tbody><tr><td>Alice</td><td></td><td>50</td></tr></tbody>
      </table></main>""")
    vista = await read_view(page)
    assert vista.rows == [["Alice", "—", "50"]]


async def test_sin_thead_las_cabeceras_del_tbody_valen(html):
    # Declarar la tabla ilegible aquí hacía que el agente dijera en voz alta que no podía leer
    # unas celdas que se ven perfectamente.
    page = await html("""
      <main><table><tbody>
        <tr><th>Name</th><th>Email</th></tr>
        <tr><td>Alice</td><td>alice@x.com</td></tr>
      </tbody></table></main>""")
    vista = await read_view(page)
    assert vista.columns == ["Name", "Email"]
    assert vista.rows == [["Alice", "alice@x.com"]]
    assert vista.rows_unreadable is False


# ---------- tablas: cuál se lee y cuántas filas ----------


async def test_se_elige_la_tabla_con_mas_filas(html):
    # Un panel puede abrir con una tabla de filtros; narrar esa deja el listado real invisible.
    page = await html("""
      <main>
        <table><thead><tr><th>Filtro</th></tr></thead>
          <tbody><tr><td>Activos</td></tr></tbody></table>
        <table><thead><tr><th>Nombre</th><th>Email</th></tr></thead><tbody>
          <tr><td>Alice</td><td>a@x.com</td></tr>
          <tr><td>Bob</td><td>b@x.com</td></tr>
        </tbody></table>
      </main>""")
    vista = await read_view(page)
    assert vista.columns == ["Nombre", "Email"]
    assert vista.row_count == 2


async def test_las_filas_ocultas_no_cuentan(html):
    # row_count acaba dicho en voz alta: contar filas invisibles infla la cifra.
    page = await html("""
      <main><table>
        <thead><tr><th>Producto</th></tr></thead>
        <tbody>
          <tr><td>Teclado</td></tr>
          <tr style="display:none"><td>oculta</td></tr>
          <tr><td>Ratón</td></tr>
        </tbody></table></main>""")
    vista = await read_view(page)
    assert vista.row_count == 2
    assert vista.rows == [["Teclado"], ["Ratón"]]


async def test_se_perciben_todas_las_filas_de_la_pagina(html):
    # El agente debe poder responder por cualquier fila, no solo por una muestra.
    filas = "".join(f"<tr><td>Persona {i}</td><td>p{i}@x.com</td></tr>" for i in range(30))
    page = await html(
        "<main><table><thead><tr><th>Nombre</th><th>Email</th></tr></thead>"
        f"<tbody>{filas}</tbody></table></main>"
    )
    vista = await read_view(page)
    assert vista.row_count == 30
    assert len(vista.rows) == 30
    assert "Persona 29" in vista.to_prompt()


# ---------- honestidad: vacía, ilegible o paginada ----------


async def test_tabla_vacia_se_declara_vacia(html):
    page = await html(
        "<main><table><thead><tr><th>Name</th></tr></thead><tbody></tbody></table></main>"
    )
    vista = await read_view(page)
    assert vista.row_count == 0
    assert vista.rows_unreadable is False
    assert "genuinely EMPTY" in vista.to_prompt()


async def test_el_prompt_no_presenta_las_filas_como_el_total(html):
    # Con paginación, "30 en total" llevaba al agente a decir "tienes 30 contactos".
    page = await html(
        "<main><table><thead><tr><th>N</th></tr></thead>"
        "<tbody><tr><td>uno</td></tr></tbody></table></main>"
    )
    vista = await read_view(page)
    texto = vista.to_prompt()
    assert "visible on THIS page" in texto
    assert "of the product's total" not in texto


# ---------- menú (discover_nav) ----------


async def test_una_seccion_de_tres_letras_no_desaparece_del_menu(html):
    # Una sigla de sección de 1-3 letras (CRM) no es chrome: debe seguir en el menú.
    page = await html(
        '<div><a href="/a">CRM</a><a href="/b">Contacts</a></div><main><h1>H</h1></main>'
    )
    nav = await discover_nav(page)
    assert "CRM" in nav
    assert "Contacts" in nav


async def test_el_chrome_evidente_si_se_filtra(html):
    page = await html(
        '<div><a href="/a">Log out</a><a href="/b">Contacts</a></div><main><h1>H</h1></main>'
    )
    nav = await discover_nav(page)
    assert "Contacts" in nav
    assert "Log out" not in nav


# ---------- región percibida ----------


async def test_un_modal_abierto_tapa_la_vista_de_detras(html):
    page = await html("""
      <main><h1>Listado</h1></main>
      <div role="dialog"><h1>New Campaign</h1>
        <label for="n">Nombre</label><input id="n" type="text"></div>""")
    vista = await read_view(page)
    assert vista.title == "New Campaign"
    assert [c.get("label") for c in vista.fields] == ["Nombre"]


async def test_un_modal_oculto_no_secuestra_la_region(html):
    # Las apps con Bootstrap dejan varios contenedores de modal ocultos y permanentes.
    page = await html("""
      <div class="modal" style="display:none"><h1>Oculto</h1></div>
      <main><h1>Listado</h1></main>""")
    vista = await read_view(page)
    assert vista.title == "Listado"


async def test_se_percibe_el_modal_visible_aunque_haya_otros_ocultos(html):
    page = await html("""
      <div class="modal" style="display:none"><h1>Oculto 1</h1></div>
      <div class="modal" style="display:none"><h1>Oculto 2</h1></div>
      <main><h1>Listado</h1></main>
      <div class="modal"><h1>Nuevo contacto</h1></div>""")
    vista = await read_view(page)
    assert vista.title == "Nuevo contacto"


# ---------- limpiado del árbol ----------


def test_denoise_quita_las_urls():
    entrada = '- link "Contacts":\n  - /url: /s/contacts\n- text: hola'
    assert "/url:" not in _denoise(entrada)
    assert '- link "Contacts":' in _denoise(entrada)


def test_denoise_colapsa_la_tabla_con_y_sin_nombre():
    # Playwright pone el nombre accesible cuando la tabla tiene <caption> o aria-label.
    for cabecera in ("- table:", '- table "Contact list":'):
        entrada = f'{cabecera}\n  - rowgroup:\n    - row "Ana"\n- text: fuera'
        salida = _denoise(entrada)
        assert "rowgroup" not in salida
        assert "- text: fuera" in salida


def test_table_line_no_casa_palabras_que_empiezan_igual():
    assert _TABLE_LINE.match('  - tablet "x":') is None


def test_denoise_conserva_el_resto_de_la_estructura():
    entrada = '- heading "Panel" [level=1]\n- button "Exportar"'
    assert _denoise(entrada) == entrada


# ---------- títulos ----------


async def test_titulo_con_comillas_se_lee_entero(html):
    page = await html('<main><h1>Informe "Q3" de ventas</h1></main>')
    vista = await read_view(page)
    assert vista.title == 'Informe "Q3" de ventas'


# ---------- espera de cambio de vista ----------


async def test_espera_detecta_el_modal_que_se_abre(html):
    # El JS de la espera y la percepción tienen que mirar la MISMA región: cuando divergían, abrir
    # un modal agotaba el tope entero y se informaba de que la vista no había cambiado.
    page = await html("""
      <main><h1>Listado</h1></main>
      <div class="modal" id="m" style="display:none"><h1>Nuevo</h1></div>
      <script>function abrir(){document.getElementById('m').style.display='block';}</script>""")
    antes = await content_text(page)
    await page.evaluate("abrir()")
    assert await wait_for_content_change(page, antes, timeout=2500) is True


async def test_espera_devuelve_false_si_no_cambia_nada(html):
    page = await html("<main><h1>Quieto</h1></main>")
    antes = await content_text(page)
    assert await wait_for_content_change(page, antes, timeout=600) is False


async def test_sin_linea_base_no_se_finge_que_cambio(html):
    # Con "" la comparación era cierta al instante y la espera volvía sin esperar nada.
    page = await html("<main><h1>Algo</h1></main>")
    assert await wait_for_content_change(page, None, timeout=600) is None
