# Crítica del agente de Karumi y cómo lo mejoro

> BORRADOR para la entrega. Es una opinión de producto; personalízalo antes de enviarlo.
> Responde a lo que Toni pidió: ser crítico usando el agente real de Karumi, tener una
> opinión de qué mejorarías y demostrar que puedes hacerlo.

## Qué es el agente de Karumi (la referencia)

Una plataforma agéntica que hace **demos de producto en videollamada en vivo, sin humano**:
aprende del producto a partir de una URL (y de scripts de venta / análisis de competidores),
se adapta al prospecto, es multilingüe y está disponible 24/7. Se distribuye como landing,
integración in-app y enlaces salientes, y sincroniza las transcripciones con el CRM.

## Rúbrica con la que lo evalúo (crítica de producto, no solo de código)

1. **Time-to-first-word** — ¿empieza a hablar de inmediato o hay una espera/"barra de carga"?
2. **Fidelidad** — ¿lo que narra coincide con lo que hay en pantalla, o alucina features/datos?
3. **Barge-in / turn-taking** — ¿puedo cortarle y preguntar en cualquier momento sin que se pise?
4. **Manejo de lo desconocido** — cuando la app tiene huecos o placeholders, ¿lo reconoce o inventa?
5. **Navegación y cierre** — ¿sabe cuándo ha enseñado bastante y salta a donde le pido?

## Qué mejoraría

- **Honestidad con datos pobres.** Muchas apps demo tienen números mock rotos y gráficas
  placeholder ("Chart visualization would go here"). Un agente que las lee "a ciegas" pierde
  credibilidad al instante. Mejora: reglas explícitas para detectar placeholders y **decir la
  verdad** ("esto parece dato de ejemplo") en vez de presentarlos como reales.
- **Percepción robusta.** Leer el DOM crudo o por heurísticos de CSS falla en SPAs modernas. Mejor
  percibir por **árbol de accesibilidad** (roles + nombres), que es estable y refleja lo que un
  humano ve; así se cubre TODO el menú sin saltarse secciones ni duplicar vistas.
- **Aprendizaje incremental de verdad.** Nada de pre-procesar la web antes de la call. El agente
  entra sin saber nada, empieza a hablar y **el contexto crece** sección a sección mientras
  presenta; la propia gestión de contexto (qué se inyecta, cuándo, cómo se resume) es la parte fina.
- **Steerability.** El usuario manda: "enséñame Analytics" debe navegar de verdad y narrar lo que
  aparece, no seguir un guion fijo.

## Cómo esta implementación lo demuestra

- **Sin barras de carga**: el agente saluda al conectar (`on_client_connected`) y abre/aprende la
  web en caliente con herramientas; no hay fase de pre-generación. (`live/bot.py`, `live/tools.py`)
- **Barge-in real**: pipeline pipecat con Silero VAD → se le puede interrumpir en cualquier momento.
- **Fidelidad + honestidad**: el system prompt obliga a narrar solo lo percibido y a **reconocer
  placeholders/mock** en vez de inventar. (`live/bot.py` SYSTEM_PROMPT)
- **Percepción por accesibilidad**: `engine/perception.py` (`read_view`) mapea la vista por
  `aria_snapshot`/roles; cubre el menú completo y deduplica por identidad de vista.
- **Contexto que crece**: `live/knowledge.py` mantiene el conocimiento acumulado, prioriza y marca
  huecos de cobertura ("aún no he visto Settings") — gestión de contexto explícita.
- **Steerable**: herramientas `navigate/click/type_text/read_current_view` conducen un navegador
  real; el usuario redirige la demo por voz.

## Límite honesto

Una crítica completa del agente en vivo exige una **llamada real con audio**. Aquí evalúo su
propuesta de valor y el patrón; los cinco criterios de arriba son la vara de medir.
