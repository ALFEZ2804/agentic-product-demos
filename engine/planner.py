# Planificador: dadas las vistas serializadas de una app desconocida, pide a Claude que
# (1) entienda qué es la app y (2) proponga un guion de demo accionable. Devuelve JSON
# validado vía structured outputs (output_config.format). Portado de src/planner.js.

import json
import os

import anthropic

MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-4-8")

# Cliente perezoso: se crea en la primera llamada, cuando el .env ya está cargado
# (evita fallar en el import si la API key aún no está en el entorno).
_client = None


def _get_client():
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic()
    return _client

# Esquema que forzamos con structured outputs: mapa de la app + guion accionable.
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["app_name", "app_purpose", "sections", "demo_script", "confidence_notes"],
    "properties": {
        "app_name": {"type": "string"},
        "app_purpose": {"type": "string"},
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "path", "what_you_can_do"],
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string"},
                    "what_you_can_do": {"type": "string"},
                },
            },
        },
        "demo_script": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["page", "narration", "action_type", "target", "value"],
                "properties": {
                    "page": {"type": "string"},        # sección/vista donde ocurre el paso
                    "narration": {"type": "string"},    # lo que el guía dice en voz alta
                    "action_type": {"type": "string"},  # navigate | type | select | click
                    "target": {"type": "string"},       # texto del menú/botón o name del campo
                    "value": {"type": "string"},        # valor a escribir/elegir; "" si no aplica
                },
            },
        },
        "confidence_notes": {"type": "string"},         # dónde está seguro y dónde adivina
    },
}

SYSTEM = "\n".join([
    "Eres un agente que explora una aplicación web que NO conoces de antemano, a partir de",
    "volcados serializados de su DOM (navegación, títulos, botones, campos y tablas de varias vistas).",
    "Tu trabajo:",
    "1) Deducir qué es la app y su estructura.",
    "2) Proponer una demo guiada REPRESENTATIVA que un guía por voz pueda narrar y ejecutar.",
    "Reglas:",
    "- Navegas HACIENDO CLIC en el menú, como una persona. La app es una SPA: NO hay URLs de sección.",
    "- Tipos de acción:",
    "  navigate: target = el TEXTO EXACTO de un elemento de la lista 'ELEMENTOS DE NAVEGACIÓN' (p.ej. 'Dashboard'). NUNCA una ruta ni una URL.",
    "  type:     target = name del campo, value = texto a escribir.",
    "  select:   target = name del campo, value = el value del option (no su texto).",
    "  click:    target = el TEXTO EXACTO del botón a pulsar.",
    "- Usa ÚNICAMENTE textos/campos que aparezcan en los volcados. No inventes etiquetas ni valores.",
    "- Prefiere acciones seguras y NO destructivas: navegar y mostrar, rellenar formularios a medias.",
    "  NUNCA envíes formularios reales, borres datos ni envíes emails (es una instancia compartida).",
    "- La narración es lo que se diría en voz alta: breve y humana.",
])


async def plan_demo(pages):
    user_content = (
        "Aquí tienes volcados de varias vistas de una app web desconocida "
        "(inicio + secciones a las que se llega haciendo clic en el menú). "
        "Entiéndela y propón el mapa + un guion de demo.\n\n"
        + "\n\n----------------------------------------\n\n".join(pages)
    )

    msg = await _get_client().messages.create(
        model=MODEL,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        system=SYSTEM,
        messages=[{"role": "user", "content": user_content}],
        output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
    )

    text = next((b.text for b in msg.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    data["_usage"] = msg.usage
    return data
