# Demo Pilot · Diagnóstico de la experiencia en producción

19 de diciembre de 2026 · Railway · `public-release` · `a5e2303`

**En ninguna de las tres llamadas pude oír al agente mientras mostraba el producto.** En la primera habló y dejó la cámara vacía. En las otras dos abrió el CRM, pero la pista recibida contenía solo silencio. En una de ellas entendió una petición y cambió de sección correctamente. El usuario tuvo que deducir por sí solo por qué importaba lo que estaba viendo.

Priorizaría dos garantías antes de cambiar de modelo. Cada frase que el agente da por dicha debe haber producido audio. Cada inicio de demo debe conducir a una acción útil aunque el visitante guarde silencio. Después evaluaría la capacidad de construir una historia comercial con lo descubierto.

## Qué probé

Abrí la [aplicación desplegada](https://demo-pilot-production.up.railway.app/) en Chrome aislado y entré por el botón público en tres salas Daily reales. Usé el [CRM de muestra](https://agentic-demo-crm.vercel.app/), voz sintética en inglés como micrófono y el briefing predeterminado salvo en B. Revisé capturas de la llamada cada 3–4 segundos, escuché fragmentos de la pista WebRTC remota y medí sus muestras PCM a 16 kHz. Contrasté los resultados con los registros de ejecución de Railway. Las horas son UTC del proceso, ya que Railway ingiere grupos de mensajes juntos. Los tiempos relativos de pantalla parten del clic y son observaciones aproximadas.

| Prueba | Lo que recibió el visitante | Lo que registró el servidor |
|---|---|---|
| A · 19:32:13 · 76 s. Esperar y preguntar por la mayor oportunidad y su responsable | Se oyó el final de una bienvenida entusiasta y genérica. Después hubo casi 29 s de silencio hasta mi intervención. El agente pidió repetir y acto seguido reformuló parte de la pregunta. Ninguna captura mostró el CRM. | El saludo terminó a las 19:32:29.444. La primera voz entrante apareció a las 19:32:58.266. Ninguna llamada a `open_url`. A las 19:33:29 se acumulaban 300 capturas fallidas. |
| B · 19:33:44 · 79 s. Pedir en el briefing apertura inmediata y priorización comercial. Decir «Please open the deals section now» | Dashboard visible a +17 s. Pipeline visible a +32 s y todavía a +79 s. Se distinguían tarjetas, importes y cursor sobre el menú. Silencio durante toda la captura de la pista. | `open_url` a las 19:33:50.884. Fin de la petición a las 19:34:05.808. El modelo eligió `navigate(Pipeline)` 1,57 s después. El gate dejó pasar el movimiento a las 19:34:08.591. Sin evento de inicio de voz. |
| C · 19:35:07 · 56 s. Decir «Show me the pipeline please» durante el arranque | Dashboard visible a +26 s y +56 s. Sin cambio a Pipeline. Los 46,59 s capturados de audio fueron silencio digital. | El contexto solo recibió «Please.». Hubo apertura y relectura de la vista. Se generó una descripción con cifras y una pregunta de preferencias. Ningún inicio de voz. |

La voz que sí llegó en A era clara, con entonación expresiva. La promesa de ayudar al equipo a estar al día serviría para casi cualquier producto. La doble petición de aclaración sonó redundante. La captura empezó con el saludo en curso, por lo que no atribuyo al producto un posible recorte inicial. En A y B el capturador duplicó bloques. Escuché A descartando duplicados y comprobé que **todas** las muestras de B eran cero. En C limité la captura a un único receptor y obtuve 745 472 muestras, todas cero. No calculé duraciones a partir de los bloques duplicados.

Railway confirmó el mismo SHA que el repositorio. El arranque usa `live.bot` y `/config` devolvió `publicDemo=true`. La variante pública usa Haiku 4.5 con 256 tokens y restringe el origen y las peticiones del navegador (`live/bot.py:320–327`, `live/public_demo.py:69–83`, `live/browser.py:109–128`). Mantendría esas restricciones. Las tres sesiones consumen parte del límite de ocho inicios por ventana de 30 días en memoria del proceso.

**Límites de la evidencia.** Son tres casos del mismo producto, sin estimación de frecuencia. No prueban generalización a otra aplicación, conversación humana bilingüe ni interrupción efectiva de voz audible. Tampoco permiten medir el desfase audiovisual durante una transición narrada. La entrada temprana en C pudo perderse al conectar el micrófono. No puede atribuirse solo al reconocimiento.

## 1. El sistema puede recordar una frase que nadie oyó

En A transcurrieron 0,74 s entre el último fin de turno y el inicio de voz del bot en el transporte. En B el saludo pasó de `Generating TTS` a `Received final message` en 22 ms. Quedaba la frase entera pendiente en `force-completing slot`. En C se repitió la secuencia en 22 ms, antes de mi intervención. En ambas llamadas faltaron `TTFA` y `Bot started speaking`. El siguiente contexto de Claude ya incluía el saludo como intervención del asistente. En C también incluía la descripción inaudible del Dashboard a las 19:35:19.358.

Esto acota la investigación a síntesis y entrega de audio antes de la reproducción. El log de generación acredita un intento. En Pipecat 1.5.0, fijado en `requirements.txt:5`, `services/elevenlabs/tts.py:864–936,990–1025` procesa el final antes del audio y puede ignorar un JSON de error sin audio ni alineación. El secuenciador puede completar texto pendiente al cerrar (`utils/context/aggregated_frame_sequencer.py:323–332`). Falta la respuesta original para determinar la causa. No hay evidencia suficiente para culpar a la cuota, la voz, el modelo o Daily.

**Primera intervención recomendada.** Correlacionar por turno el envío de texto, código de error saneado, primer PCM no silencioso, inicio y fin de voz del transporte y recepción en el cliente de prueba. Un final sin muestras en un turno no cancelado debe marcar fallo. Reintentar una sola vez con contexto nuevo si aún procede. Si falla, mostrar un aviso y permitir reconectar. Evitar avanzar la explicación o registrar la frase como escuchada. Distinguir cancelación voluntaria, fallo y reproducción parcial. No guardar audio, credenciales ni volcados completos del CRM en telemetría habitual.

## 2. La iniciativa depende de que el modelo decida continuar

En A el saludo terminó sin pregunta ni acción. La sesión esperó al visitante. La instrucción inicial pide saludar y empezar, pero la apertura queda a criterio del modelo. El prompt ordena detenerse tras describir y prohíbe dos movimientos seguidos. Solo se encola explícitamente un arranque al conectar (`live/bot.py:161–182,274–278,373–389`). Las herramientas pueden reactivar al modelo, pero una respuesta de solo texto puede dejarlo sin siguiente evento.

La cámara arranca antes de que exista una página. En modo público ni siquiera se precalienta Chromium al conectar. Una captura que lanza una excepción devuelve `None` y se contabiliza como pantalla congelada (`live/browser.py:281–289`, `live/video.py:52–82`). En A nunca se pidió abrir el producto. Esos 300 avisos no demuestran un atasco de renderizado.

**Cambio mínimo de arquitectura.** Mantener Pipecat, Daily, Playwright y un único modelo. Dar al código de sesión la responsabilidad de iniciar y reanudar la demo. Dejar al modelo elegir qué merece enseñar.

1. Al conectar, abrir una sola vez la URL validada en paralelo con una bienvenida breve. Distinguir «preparando», «vista lista» y «captura perdida». No prometer capacidades antes de observarlas.
2. Con la primera vista, elegir una tarea plausible y una comprobación segura. Conservar objetivo, vista confirmada, evidencia y siguiente paso. Si el usuario no interviene, ejecutar ese paso al terminar la explicación. Parar ante una decisión real, un error o el cierre. Limitar la exploración inicial a dos vistas útiles y evitar repetir una acción sin progreso.
3. Si el usuario interviene, suspender la continuación, sustituir el objetivo y comprobar la vista real al volver. Una operación ya iniciada puede terminar, pero su respuesta tardía no debería recuperar el control de la conversación.

## 3. La demo necesita demostrar una decisión

En B el modelo relacionó correctamente «deals» con Pipeline. El texto generado enumeraba oportunidades e importe y prometía enseñar dónde priorizar. En C volvió a enumerar cifras pese al briefing. No se oyó ese texto. La pantalla de B permitía dar un paso más y comparar alternativas reales.

> «Si hoy solo puedes hacer una llamada, ¿quieres priorizar el importe o lo cerca que está el cierre?»
>
> [Abrir Pipeline y señalar las tarjetas, sin modificar datos.]
>
> «Acme es la oportunidad abierta de mayor importe, con 24.000 €. Northwind ya tiene una propuesta por 15.000 €. Si buscas avanzar un cierre esta semana, empezaría por revisar esa propuesta. ¿Buscamos a quién contactar?»

Es un ejemplo construido con las tarjetas observadas. Initech, de 30.000 €, ya figura como ganada. La pantalla no acredita responsable, probabilidad ni fecha de cierre. Un agente convincente explicaría el criterio, comprobaría si Contacts aporta la relación y reconocería cualquier dato ausente.

El briefing presenta a un experto veterano que debe evitar cifras, mientras el sistema dice que acaba de conocer el producto (`live/static/live.html:158–190,305–320`, `live/bot.py:144–156,255–265`). Sustituiría esas instrucciones por una regla sencilla. Usar un dato visible cuando cambie la decisión, distinguir observación de recomendación y preguntar únicamente cuando la respuesta cambie la ruta.

La memoria actual conserva el primer resumen por sección. Los clics y búsquedas devuelven contenido al historial, pero no refrescan ese resumen (`live/knowledge.py:33–42`, `live/tools.py:124–189`). Actualizaría la evidencia tras cada cambio confirmado y conservaría la duda pendiente. Para este tamaño de demo basta el estado de sesión. No veo justificación para añadir otro agente, una base vectorial o un recorrido fijo por CRM.

## 4. Coordinar la voz con lo que ya se ve

La apertura carga en paralelo. Las demás acciones esperan a que termine el discurso. El gate concede 1,2 s para detectar inicio, 0,7 s de estabilidad y 0,25 s de reproducción adicional. Si no detecta voz, permite avanzar. Las acciones sobreviven a interrupciones (`live/tools.py:44–67,121–127`, `live/speech_gate.py:55–97`). En B la navegación ocurrió tras ese primer vencimiento. El gate no distingue una acción deliberadamente silenciosa de una frase perdida. Tampoco sabe qué fotograma ve el visitante.

Separaría una transición breve de la explicación del destino. Si hay voz pendiente, terminar la referencia a la vista anterior o cancelarla. Al confirmar el cambio, asociar el primer fotograma de la vista nueva con la acción antes de decir «aquí». Medir en el cliente la llegada real en las pruebas. Con los 4 fps configurados, comprobaría primero el orden de los eventos. Subir los fps no resolvería una pista muda. En B la pantalla cambió pero no encontré el resultado de `navigate` en el agregador antes de desconectar. Registrar por separado fin de Playwright, entrega del resultado y reactivación del modelo permitiría localizar esa espera.

En A «Wait, show me the biggest deal in the pipeline. Who owns it?» llegó en tres turnos, con «Chome the biggest de all» y «Homes it». El agente recuperó la intención principal. Habría sido útil abrir Pipeline y aclarar solo la parte dudosa. Probaría pausas naturales con voz humana antes de ajustar VAD o cambiar de STT. En C conviene indicar explícitamente cuándo ya se escucha al visitante.

## Criterios para la siguiente evaluación

Objetivos propuestos, pendientes de validar en un entorno de prueba con la misma configuración pública. Reservaría el cupo público para la comprobación final.

| Escenario | Condición de aceptación |
|---|---|
| Diez arranques, incluidos arranques en frío | Audio remoto comprobado en cada saludo. Ningún turno silencioso contabilizado como hablado. Medir por separado clic, conexión, primera voz y primera vista. |
| Visitante callado | En 30 s desde conexión se ve una acción útil y se oye su consecuencia. Ninguna espera inexplicada de más de 5 s. |
| Pregunta concreta e interrupción humana a mitad de frase | Objetivo inicial de corte audible en menos de 500 ms y primera respuesta útil en menos de 2 s desde fin de habla. Registrar casos individuales y separar el tiempo de carga. El paso anterior no reaparece. |
| Transición y carga lenta | En grabación del cliente, toda referencia al destino empieza con la evidencia ya visible. Una carga fallida se reconoce sin inventar contenido. |
| CRM y dos aplicaciones HTML autorizadas desconocidas, sin guion específico | En cada una, una persona puede explicar qué tarea resolvió, qué vio para creerlo y cómo cambió la ruta al preguntar. Verificar que no se envió ni alteró nada. |

Para el portfolio mostraría una toma continua con una interrupción inesperada y una decisión verificable. Esa prueba permitirá decidir si persisten problemas de razonamiento que justifiquen comparar modelos con las mismas vistas y el mismo presupuesto de latencia.
