# Planificador: dadas las vistas serializadas de una app desconocida (texto + CAPTURA de
# cada vista), pide a Claude que (1) entienda qué es la app y (2) proponga un guion de demo
# accionable. Multimodal: le pasamos el texto y la imagen de cada vista para que entienda
# la disposición y use datos reales. Devuelve JSON validado vía structured outputs.

import json
import os

import anthropic

MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-4-8")

# Cliente perezoso: se crea en la primera llamada, cuando el .env ya está cargado.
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
                    "page": {"type": "string"},
                    "narration": {"type": "string"},
                    "action_type": {"type": "string"},  # navigate | type | select | click
                    "target": {"type": "string"},
                    "value": {"type": "string"},
                },
            },
        },
        "confidence_notes": {"type": "string"},
    },
}

SYSTEM = "\n".join(
    [
        "Eres un agente que explora una aplicación web que NO conoces de antemano, a partir de",
        "volcados de su DOM (navegación, títulos, botones, campos, tablas) Y una CAPTURA de pantalla",
        "de cada vista. Usa las capturas para entender la disposición y el contexto de cada elemento.",
        "Tu trabajo:",
        "1) Deducir qué es la app y su estructura.",
        "2) Proponer una demo guiada REPRESENTATIVA que un guía por voz pueda narrar y ejecutar.",
        "Reglas:",
        "- IDIOMA DE SALIDA: escribe TODO el texto dirigido a la persona usuaria (narration,",
        "  app_name, app_purpose y los name/what_you_can_do de sections) en INGLÉS, aunque estas",
        "  instrucciones estén en español. La demo se narra en inglés.",
        "- Navegas HACIENDO CLIC en el menú. La app es una SPA: NO hay URLs de sección.",
        "- Tipos de acción:",
        "  navigate: target = el TEXTO EXACTO de un elemento de 'ELEMENTOS DE NAVEGACIÓN'. Nunca una ruta.",
        "  type:     target = name del campo, value = texto a escribir.",
        "  select:   target = name del campo, value = el value del option (no su texto).",
        "  click:    target = el TEXTO EXACTO del botón a pulsar.",
        "- Usa ÚNICAMENTE textos/campos que aparezcan en los volcados. No inventes.",
        "- En 'type' sobre buscadores/filtros, usa VALORES REALES que veas en los datos (nombres,",
        "  empresas o segmentos que YA existen en las tablas/capturas), para que la búsqueda dé",
        "  resultados. No busques términos inventados que no van a existir.",
        "- NO elijas campos ni botones que no se vean en la captura (p.ej. buscadores ocultos tras un icono).",
        "- Prefiere acciones seguras y NO destructivas. NUNCA envíes formularios reales, borres datos ni emails.",
        "- COBERTURA: recorre las secciones PRINCIPALES del menú en su orden natural (de arriba a",
        "  abajo). Empieza por las secciones de contenido/datos más relevantes (suelen ser las",
        "  primeras del menú) y NO te saltes una sección de primer nivel evidente para pasar a otra",
        "  posterior. Un buen tour toca VARIAS secciones clave (idealmente 5-8 si existen), no una o dos.",
        "- La narración (en INGLÉS) es lo que se diría en voz alta: breve y humana.",
    ]
)


async def plan_demo(pages, shots=None):
    # Construye el mensaje multimodal: por cada vista, su texto y (si hay) su captura.
    content = [
        {
            "type": "text",
            "text": (
                "Aquí tienes las vistas de una app web desconocida (inicio + secciones a las que se"
                " llega por clic). Cada vista trae su volcado de texto y su captura de pantalla."
                " Entiéndela y propón el mapa + un guion de demo."
            ),
        }
    ]
    for i, page_text in enumerate(pages):
        content.append({"type": "text", "text": page_text})
        if shots and i < len(shots) and shots[i]:
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/jpeg", "data": shots[i]},
                }
            )

    msg = await _get_client().messages.create(
        model=MODEL,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        system=SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
    )

    text = next((b.text for b in msg.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = json.loads(text[text.index("{") : text.rindex("}") + 1])
    data["_usage"] = {  # dict serializable (no el objeto Usage, que rompe json.dumps)
        "input_tokens": getattr(msg.usage, "input_tokens", None),
        "output_tokens": getattr(msg.usage, "output_tokens", None),
    }
    return data
