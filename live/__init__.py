# Agente de demos en vivo: se une a una videollamada (voz, Pipecat) y presenta un producto que
# descubre EN DIRECTO a partir de una URL, sin barras de carga previas.
#
# El agente aprende MIENTRAS habla: el pipeline de voz (STT -> LLM -> TTS, con barge-in) conversa,
# y el LLM va conduciendo un navegador real por HERRAMIENTAS (abrir la URL, navegar, leer la
# vista) cuyo resultado se inyecta en el contexto turno a turno. La pantalla del agente se
# publica como su cámara en Daily. Reutiliza la percepción/acción de `engine/`.
