# Capa de VOZ, separada a propósito del motor de navegador (engine/). El engine emite solo
# TEXTO de narración; aquí lo convertimos en audio (TTS) y, más adelante (Fase 2), montaremos
# el pipeline en vivo con pipecat (STT+LLM+TTS) para el modo interactivo.
