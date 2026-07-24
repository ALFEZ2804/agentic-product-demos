# Motor de percepción/actuación del navegador, compartido por el agente en vivo (live/).
# `perception` lee la vista (árbol de accesibilidad + tabla/campos), `explorer.render_html`
# renderiza una URL, `executor` aplica las acciones y `cursor` pinta el cursor.

from .explorer import render_html
from .perception import ViewKnowledge, read_view

__all__ = ["ViewKnowledge", "read_view", "render_html"]
