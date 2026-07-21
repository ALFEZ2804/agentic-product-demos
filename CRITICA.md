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

## Nota de seguridad (decisión de alcance, no descuido)

Un agente que navega una URL arbitraria es, por definición, un vector de **SSRF**: el navegador
corre en nuestra infraestructura, así que una URL hostil puede apuntarlo a direcciones internas
(loopback, red privada, el endpoint de metadatos de la nube) y hacer que las **narre o las
muestre** como vídeo. Esto es intrínseco al producto de Karumi, no de esta implementación.

Lo cerré hasta donde tiene sentido cerrarlo en código y no más, a propósito:

- **Coste**: `/start` (y todo lo que arranca el bot) exige un código de acceso. Esto protege de
  verdad: sin él, cualquiera con la URL quema tokens de las APIs.
- **SSRF**: un filtro best-effort (`live/safety.py`) bloquea las direcciones internas obvias y
  sus disfraces. Es honestamente **incompleto**: `context.route` no ve las redirecciones 3xx del
  servidor ni los WebSockets, y no resuelve DNS, así que un `nip.io` o un redirect se cuelan.

La razón de no ir más allá es de criterio, no de tiempo: **la SSRF de un agente que navega no se
cierra en la aplicación, se cierra aislando la red del contenedor** (política de egress, resolver
DNS forzado, un netns sin ruta a rangos internos). Filtrar destinos en Python es una carrera que
se pierde — lo comprobé: cada barrera que puse en código tenía una fuga un nivel por debajo. Para
esta entrega el target es fijo y de confianza, así que el vector práctico es nulo; para un
producto con caja de URL abierta, el cierre correcto es infraestructura, y así lo dejo anotado.

## Límite honesto

Una crítica completa del agente en vivo exige una **llamada real con audio**. Aquí evalúo su
propuesta de valor y el patrón; los cinco criterios de arriba son la vara de medir.
