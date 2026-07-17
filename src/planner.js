// Planificador: dadas las vistas serializadas de una app desconocida, pide a Claude que
// (1) entienda qué es la app y (2) proponga un guion de demo accionable. Devuelve JSON
// validado vía structured outputs. Es la pieza que el spike validó.

import Anthropic from "@anthropic-ai/sdk";

const anthropic = new Anthropic();
const MODEL = process.env.CLAUDE_MODEL || "claude-opus-4-8";

// Esquema que forzamos con structured outputs: mapa de la app + guion accionable.
const SCHEMA = {
  type: "object",
  additionalProperties: false,
  required: ["app_name", "app_purpose", "sections", "demo_script", "confidence_notes"],
  properties: {
    app_name: { type: "string" },
    app_purpose: { type: "string" },
    sections: {
      type: "array",
      items: {
        type: "object", additionalProperties: false,
        required: ["name", "path", "what_you_can_do"],
        properties: { name: { type: "string" }, path: { type: "string" }, what_you_can_do: { type: "string" } },
      },
    },
    demo_script: {
      type: "array",
      items: {
        type: "object", additionalProperties: false,
        required: ["page", "narration", "action_type", "target", "value"],
        properties: {
          page: { type: "string" },          // ruta donde ocurre el paso
          narration: { type: "string" },      // lo que el guía dice en voz alta
          action_type: { type: "string" },    // navigate | type | select | click
          target: { type: "string" },          // ruta o name/selector; "" si no aplica
          value: { type: "string" },            // valor a escribir/elegir; "" si no aplica
        },
      },
    },
    confidence_notes: { type: "string" },     // dónde está seguro y dónde adivina
  },
};

const SYSTEM = [
  "Eres un agente que explora una aplicación web que NO conoces de antemano, a partir de",
  "volcados serializados de su DOM (navegación, títulos, botones, campos y tablas de varias páginas).",
  "Tu trabajo:",
  "1) Deducir qué es la app y su estructura.",
  "2) Proponer una demo guiada REPRESENTATIVA que un guía por voz pueda narrar y ejecutar.",
  "Reglas:",
  "- Usa ÚNICAMENTE rutas/campos que aparezcan en los volcados. No inventes selectores ni valores de menús.",
  "- Tipos de acción: navigate (target=ruta), type (target=name del campo, value=texto),",
  "  select (target=name, value=el value del option, no su texto), click (target=texto del botón).",
  "- Prefiere acciones seguras y NO destructivas: navegar y mostrar, rellenar formularios a medias.",
  "  NUNCA envíes formularios reales, borres datos ni envíes emails (es una instancia compartida).",
  "- La narración es lo que se diría en voz alta: breve y humana.",
].join("\n");

export async function planDemo(pages) {
  const userContent =
    "Aquí tienes volcados de varias páginas de una app web desconocida. " +
    "Entiéndela y propón el mapa + un guion de demo.\n\n" +
    pages.join("\n\n----------------------------------------\n\n");

  const msg = await anthropic.messages.create({
    model: MODEL,
    max_tokens: 16000,
    thinking: { type: "adaptive" },
    system: SYSTEM,
    messages: [{ role: "user", content: userContent }],
    output_config: { format: { type: "json_schema", schema: SCHEMA } },
  });

  const text = msg.content.find((b) => b.type === "text")?.text ?? "";
  let data;
  try { data = JSON.parse(text); }
  catch { data = JSON.parse(text.slice(text.indexOf("{"), text.lastIndexOf("}") + 1)); }
  return { ...data, _usage: msg.usage };
}
