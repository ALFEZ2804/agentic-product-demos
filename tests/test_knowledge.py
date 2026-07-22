# `KnowledgeState` es la MEMORIA de la llamada: cuando la vista ya salió de la ventana de
# contexto, esto es lo único que le queda al agente. Lo que se cuele aquí se narra como un hecho
# diez minutos después, así que importa tanto lo que guarda como lo que recorta.

from live.knowledge import KnowledgeState


def test_una_seccion_alcanzada_limpia_su_hueco_previo():
    # Si no, la misma etiqueta queda a la vez en "exploradas" y en "sin capturar", y el agente
    # dice que no pudo enseñar algo que acaba de enseñar.
    estado = KnowledgeState()
    estado.mark_gap("Goals", "no alcanzable")
    estado.add_section("Goals", "Goals", "contenido")
    resumen = estado.summary_for_llm()
    assert "Could not capture" not in resumen
    assert len([s for s in estado.sections if s.label == "Goals"]) == 1


def test_no_se_duplica_una_seccion_ya_conocida():
    estado = KnowledgeState()
    estado.add_section("Contacts", "Contacts", "a")
    estado.add_section("Contacts", "Contacts", "b")
    assert len(estado.sections) == 1


def test_los_huecos_se_declaran_como_no_capturados():
    estado = KnowledgeState()
    estado.note_landing("https://x.test", "App", "landing", ["Contacts"])
    estado.mark_gap("Contacts", "no alcanzable")
    resumen = estado.summary_for_llm()
    assert "Could not capture" in resumen
    assert "do NOT invent their content" in resumen


def test_el_recorte_no_parte_una_fila_por_la_mitad():
    # Una fila cortada ("- Ana | ana@exa") se lee como un dato completo y el agente cita de
    # memoria un correo que no existe; un árbol cortado es basura evidente y no engaña.
    filas = "\n".join(f"  - Persona {i} | p{i}@ejemplo.com | Madrid" for i in range(40))
    estado = KnowledgeState()
    estado.note_landing("https://x.test", "App", "landing", [])  # sin esto el resumen sale vacío
    estado.add_section("Contacts", "Contacts", "TABLE ON SCREEN:\n" + filas)
    resumen = estado.summary_for_llm(per_section=300)
    mostradas = [ln for ln in resumen.split("\n") if ln.strip().startswith("- Persona")]
    assert mostradas, resumen  # el bloque llegó al resumen
    assert len(mostradas) < 40  # y el recorte actuó de verdad
    assert "[…]" in resumen  # y lo declara
    for linea in mostradas:
        assert linea.rstrip().endswith("Madrid"), linea


def test_el_recorte_avisa_de_que_ha_recortado():
    estado = KnowledgeState()
    estado.note_landing("https://x.test", "App", "landing", [])
    estado.add_section("X", "X", "\n".join(f"linea {i}" for i in range(200)))
    assert "[…]" in estado.summary_for_llm(per_section=100)


def test_sin_url_dice_que_no_sabe_nada():
    assert "no url has been opened yet" in KnowledgeState().summary_for_llm().lower()
