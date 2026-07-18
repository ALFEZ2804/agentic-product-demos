# TTS con ElevenLabs: convierte la narración de cada paso en audio (mp3). Se usa desde la
# capa web, NO desde el motor. Cliente perezoso: se crea en la primera llamada, cuando el
# .env ya está cargado (mismo patrón que el planner).

import os

_client = None


def _get_client():
    global _client
    if _client is None:
        from elevenlabs.client import AsyncElevenLabs

        _client = AsyncElevenLabs(api_key=os.environ["ELEVENLABS_API_KEY"])
    return _client


# Sintetiza `text` y devuelve el mp3 completo en bytes. Lanza si falla (que decida el caller).
# voice_settings replica el proyecto karumi-voice-demo (la voz que suena natural):
# stability 0.5 / similarity_boost 0.8. Modelo por defecto: Flash v2.5 (baja latencia, inglés).
async def synth(text: str) -> bytes:
    from elevenlabs import VoiceSettings

    # `or` (no default posicional): si la var existe pero está VACÍA en el .env
    # (`ELEVENLABS_VOICE_ID=`), `.get(key, default)` devolvería "" y el synth daría 400.
    voice_id = os.environ.get("ELEVENLABS_VOICE_ID") or "21m00Tcm4TlvDq8ikWAM"  # default: Rachel
    model = os.environ.get("ELEVENLABS_MODEL") or "eleven_flash_v2_5"
    stream = _get_client().text_to_speech.convert(
        text=text,
        voice_id=voice_id,
        model_id=model,
        output_format="mp3_44100_128",
        voice_settings=VoiceSettings(stability=0.5, similarity_boost=0.8),
    )
    chunks = [chunk async for chunk in stream if chunk]
    return b"".join(chunks)


# Estimación de cuánto dura hablar `text`, para sincronizar la acción con la narración
# (que el clic no se adelante a la voz). ~2.8 palabras/seg, acotado a [1.5, 12] s.
def estimate_seconds(text: str) -> float:
    words = len((text or "").split())
    return min(12.0, max(1.5, words / 2.8))
