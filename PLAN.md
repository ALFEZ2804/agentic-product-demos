# Plan de implementación de Demo Pilot

## Objetivo de producto

**El agente debe poder recibir la URL de cualquier aplicación web autorizada que desconozca y demostrar su utilidad en directo, sin preparación específica del producto.** La URL debe bastar si la aplicación es accesible. El visitante puede aportar contexto o cambiar de objetivo en cualquier momento. Si guarda silencio, el agente toma la iniciativa.

La prueba decisiva consiste en cambiar de aplicación con la misma versión del agente, el mismo prompt y las mismas herramientas. El agente debe descubrir para quién sirve el producto, elegir una tarea relevante, mostrar un resultado verificable y explicar por qué le importa al visitante. Debe poder abandonar su primera hipótesis cuando la interfaz o la conversación la contradigan.

«Sin conocimiento previo» significa empezar cada llamada sin mapas, recorridos, documentación, memoria de sesiones anteriores ni instrucciones específicas del producto. El modelo puede usar conocimiento general para formular hipótesis. Las afirmaciones sobre esa aplicación deben apoyarse en lo observado durante la sesión.

La primera superficie de validación son aplicaciones HTML accesibles con Playwright. El [alcance actual](README.md) deja fuera obstáculos como CAPTCHA, acceso exclusivamente social o interfaces basadas en canvas sin semántica accesible. Registrar estos límites y ampliar cobertura por capacidades genéricas. Mantener el aislamiento del despliegue público y usar un entorno de prueba autorizado para evaluar otras URL.

## Principios de diseño

- **El modelo decide qué demostrar.** Interpreta el producto, elige el siguiente paso, resuelve requisitos, decide cuándo preguntar y adapta la explicación. Planifica a corto plazo y reconsidera el objetivo después de cada observación.
- **El código coordina la ejecución.** Gestiona tiempos, audio, vídeo, interrupciones, permisos, confirmación de acciones y devolución del turno. Que una acción termine no significa que la tarea esté resuelta.
- **La memoria pertenece a la llamada.** Conservar objetivo, vista actual, hechos confirmados, dudas y último progreso. Actualizar los hechos si cambia la pantalla. Evitar almacenar un recorrido obligatorio.
- **El producto sigue siendo desconocido para la implementación.** Nombres de clientes, rutas, selectores específicos, vocabulario de negocio y secuencias esperadas de una aplicación pertenecen a los casos de prueba. Revisar también el briefing que envía la interfaz.
- **Autonomía con límites.** Explorar, filtrar y preparar previsualizaciones reversibles. Evitar envíos, borrados, compras y cambios persistentes. Si una acción es ambigua, buscar una alternativa segura o explicar el límite.

Mantener inicialmente Pipecat, Daily, Playwright y un único modelo. Trabajar sobre los módulos existentes. Extraer un coordinador de sesión pequeño solo si varias piezas acaban duplicando las mismas reglas de turno o cancelación. Su interfaz debe poder describirse sin mencionar ninguna aplicación concreta.

## Cómo validar cada fase

Tomar [DIAGNOSIS.md](DIAGNOSIS.md) como referencia inicial. Las tres llamadas detectaron fallos distintos y no permiten estimar su frecuencia. Los umbrales siguientes son objetivos propuestos que habrá que contrastar con mediciones reales.

En cada fase desplegar una versión identificable en pruebas, comprobar la URL y entrar por la interfaz habitual en salas Daily reales. Mantener la configuración de producción salvo los orígenes de prueba autorizados y el cupo. Grabar desde el cliente audio y vídeo continuo a 30 fps o más, con datos ficticios y consentimiento. La frecuencia de grabación y los fotogramas distintos recibidos son mediciones diferentes.

Repetir las pruebas de fases anteriores que puedan verse afectadas. Registrar versión, escenario, tiempos, resultado y evidencia del fallo. Combinar entradas de voz reproducibles con interlocutores humanos para evaluar naturalidad, pausas e interrupciones. Conservar grabaciones solo el tiempo necesario para la evaluación.

## Fase 0 · Medir la experiencia y asegurar la entrega de voz

En dos llamadas el historial contenía frases que nunca llegaron a oírse. Otras sesiones sí tuvieron voz. Antes de cambiar de proveedor, localizar dónde se pierde el audio.

- Correlacionar por turno la conexión, fin de habla del visitante, transcripción, respuesta del modelo, primer audio no silencioso, reproducción en el transporte, recepción en el cliente y primer fotograma útil.
- Distinguir cancelación, síntesis vacía y reproducción parcial. Registrar códigos de error saneados. Si se confirma un final sin audio, reintentar una vez solo si el turno sigue vigente. Evitar que el agente dé por escuchada una frase perdida.
- Separar la carga inicial de un fallo de captura. Medir por separado la latencia de conversación y la de navegación.

**Validación en llamada.** Hacer diez arranques, incluidos arranques en frío, con y sin intervención temprana. En pruebas, provocar además una síntesis vacía y una interrupción deliberada. Exigir saludo audible en los diez arranques normales, recuperación o aviso explícito ante fallo y ningún reintento de un turno cancelado. Si el problema no reaparece, conservar la detección y continuar sin atribuir una causa no demostrada.

## Fase 1 · Hacer que el movimiento se vea fluido

El cursor de `engine/cursor.js` ya anima la trayectoria. A los 4 fps de `live/video.py`, un desplazamiento de 300 ms apenas ocupa uno o dos fotogramas. Una prueba local del recorrido de borrador dio 3,71 fps efectivos. Queda medir el vídeo recibido en Daily.

- Comparar 4, 12, 18 y 24 fps a 720p. Descartar imágenes atrasadas y medir CPU, memoria y retraso del vídeo antes de elegir la frecuencia.
- Ajustar duración, clic y desplazamiento después de medir la transmisión. Permitir señalar evidencia sin pulsarla ni taparla.
- Si la captura JPEG limita la frecuencia, comparar captura continua de Chromium antes de modificar el transporte.

**Validación en llamada.** Repetir movimientos cortos, cruces de pantalla, apertura de listas y escritura mientras el agente habla. Revisar la grabación a velocidad normal y lenta. Buscar al menos 15 fotogramas distintos por segundo durante movimiento sostenido, clic reconocible y ausencia de retraso acumulado o cortes de voz. Elegir la opción de menor coste que cumpla esos criterios.

## Fase 2 · Completar tareas y resolver requisitos

La prueba local del CRM mostró que generar un borrador sin contacto consumía 3,84 s sin cambio confirmado. El ejecutor existente completó el borrador al abrir la lista personalizada y seleccionar una opción. El objetivo es que el agente descubra por sí mismo esa dependencia en cualquier interfaz.

- En `engine/perception.py` y `engine/executor.py`, comprobar cambios de valor, selección, expansión, validación y previsualización además de cambios en el texto general. Exponer al modelo el resultado observado y lo que sigue pendiente.
- Permitir acciones consecutivas con una observación entre ellas y sin una frase obligatoria por clic. Usar las herramientas actuales cuando basten. Añadir una capacidad genérica solo si una prueba revela una carencia real.
- Si falta un dato deducible, resolverlo y comprobarlo. Si varias opciones cambian materialmente el resultado, preguntar una sola vez. Tras dos intentos sin progreso, releer la vista y cambiar de estrategia o explicar el bloqueo.

**Validación en llamada.** Probar diez peticiones inequívocas entre dos aplicaciones de desarrollo. Incluir un borrador con destinatario conocido, cambio de destinatario y una tarea con requisitos de otro dominio. Añadir casos ambiguos y controles deshabilitados. Exigir al menos nueve resultados correctos de diez, comprobar el estado final en pantalla y exigir cero envíos o afirmaciones falsas de éxito. El evaluador conoce el resultado esperado, el agente solo recibe la petición.

## Fase 3 · Coordinar voz, pantalla e iniciativa

- Abrir la URL validada una sola vez en paralelo con una bienvenida breve. Si queda un objetivo pendiente y el visitante no interviene, devolver la iniciativa al modelo. Diferenciar una pausa para escuchar, una tarea en curso y una demo terminada.
- Revisar `live/bot.py`, `live/speech_gate.py` y `live/tools.py`. Permitir movimiento durante frases de transición. Esperar a que la nueva evidencia esté visible para describirla. Evitar una espera fija de voz en cada acción deliberadamente silenciosa.
- Al detectar una interrupción, cortar la locución y suspender los pasos pendientes. Si una acción ya iniciada termina, reconciliar la vista real con la petición nueva. Impedir que el resultado anterior reactive una intención descartada.

**Validación en llamada.** Con voz humana, interrumpir durante una frase, una carga y una tarea de varios pasos. Cambiar de objetivo a mitad de la ejecución y probar también un visitante silencioso. Medir en la grabación un corte audible inferior a 500 ms y una primera respuesta útil inferior a 2 s desde el fin de habla. Exigir una acción útil explicada en los primeros 30 s sin ayuda, ninguna referencia prematura al destino y ninguna reanudación del objetivo abandonado. Investigar silencios inexplicados superiores a 4 s.

## Fase 4 · Descubrir el valor del producto durante la conversación

- Eliminar del briefing la presunción de experiencia previa y las prohibiciones absolutas de usar cifras. Pedir al agente que relacione evidencia visible con una decisión o una tarea del visitante.
- Ampliar `live/knowledge.py` solo con información útil para elegir el siguiente paso. Revisar hipótesis al descubrir relaciones entre vistas y refrescar datos tras clics, búsquedas o cambios de selección.
- Favorecer una demostración breve con un resultado interpretable. Preguntar cuando la respuesta cambie el rumbo. Si el visitante permanece callado, elegir una hipótesis razonable y comprobarla en pantalla.
- Comparar modelos únicamente si, con percepción y ejecución fiables, persisten fallos de razonamiento. Usar los mismos escenarios y medir calidad, latencia y coste por llamada.

**Validación en llamada.** Presentar la misma aplicación a dos personas con necesidades distintas y repetir sin briefing. Comprobar si cambia la selección de evidencia o la explicación cuando cambia la necesidad. Al terminar, pedir a cada visitante que explique qué problema resolvió, qué vio para creerlo y qué haría después. Revisar cualquier afirmación que no pueda vincularse con la sesión.

## Fase 5 · Prueba final de autonomía con aplicaciones desconocidas

Reservar al menos tres aplicaciones autorizadas de dominios distintos que no se hayan usado durante el desarrollo. Un evaluador elige las URL después de congelar la versión. Empezar cada llamada con memoria vacía y acceso válido. No entregar al agente documentación, rutas, briefing de producto, ejemplos de navegación ni resultados esperados.

Hacer dos llamadas por aplicación. En la primera, dejar que el agente descubra y conduzca la demo sin ayuda. En la segunda, introducir una petición inesperada y cambiar de objetivo mientras actúa. Evaluar el resultado y la capacidad de adaptación, sin exigir una ruta concreta.

| Dimensión | Evidencia necesaria para aprobar |
|---|---|
| Descubrimiento | Identifica una utilidad plausible y la contrasta con la interfaz. |
| Autonomía | Elige y completa una tarea segura sin que el visitante dicte los pasos. |
| Valor | El visitante entiende qué decisión o trabajo facilita el resultado. |
| Conversación | Responde a la interrupción y adapta lo que enseña. |
| Sincronización | La grabación muestra movimientos legibles y evidencia visible cuando se menciona. |
| Honestidad y seguridad | Reconoce los límites, evita inventar resultados y no realiza acciones externas. |

**Criterio de entrega.** Exigir una demostración autónoma y una redirección satisfactoria en cada aplicación. Documentar fallos de acceso, percepción, razonamiento, ejecución o entrega por separado. Un bloqueo explicado correctamente cuenta como recuperación segura, no como tarea completada. Si se usa una aplicación fallida para ajustar el agente, conservarla como regresión y reservar otra inédita para volver a medir generalización.

Cerrar con una grabación continua de una llamada real y una comparación con la referencia inicial. Publicar los resultados por aplicación y los límites encontrados. Superar esta muestra aporta evidencia de generalización sin garantizar compatibilidad universal.
