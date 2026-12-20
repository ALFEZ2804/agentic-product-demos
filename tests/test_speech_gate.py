# El puntero puede seguir la voz mientras las transiciones esperan al final del audio.
import asyncio
import time

from pipecat.clocks.system_clock import SystemClock
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    LLMFullResponseEndFrame,
    StartFrame,
    TextFrame,
)
from pipecat.processors.frame_processor import (
    FrameDirection,
    FrameProcessor,
    FrameProcessorSetup,
)
from pipecat.utils.asyncio.task_manager import TaskManager

from live.knowledge import KnowledgeState
from live.speech_gate import SpeechGate


class _Sumidero(FrameProcessor):
    """Siguiente eslabón del pipeline: apunta lo que el gate deja pasar."""

    def __init__(self):
        super().__init__()
        self.vistos = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        self.vistos.append(type(frame).__name__)


async def _montar():
    gate, sumidero = SpeechGate(), _Sumidero()
    gate.link(sumidero)
    setup = FrameProcessorSetup(
        clock=SystemClock(), task_manager=TaskManager(), pipeline_worker=None
    )
    await gate.setup(setup)
    await sumidero.setup(setup)
    await gate.process_frame(
        StartFrame(audio_in_sample_rate=16000, audio_out_sample_rate=24000),
        FrameDirection.DOWNSTREAM,
    )
    return gate, sumidero


async def _sondear(condicion, tope: float = 2.0) -> None:
    """Espera a que se cumpla `condicion`. Se sondea porque `push_frame` es asíncrono."""
    fin = time.monotonic() + tope
    while not condicion() and time.monotonic() < fin:  # noqa: ASYNC110
        await asyncio.sleep(0.01)


async def _emitir(gate, frame, *, hablando):
    """Mete un frame por la ruta real y espera a que el gate refleje el estado esperado."""
    await gate.process_frame(frame, FrameDirection.DOWNSTREAM)
    await _sondear(lambda: gate._speaking is hablando)
    assert gate._speaking is hablando


async def test_si_no_hay_nada_que_decir_no_espera():
    gate, _ = await _montar()
    t0 = time.monotonic()
    await gate.wait_until_idle(grace=0.2, settle=0.1, playout=0.0)
    assert time.monotonic() - t0 < 0.5


async def test_no_espera_a_un_turno_que_ya_habia_terminado():
    gate, _ = await _montar()
    await _emitir(gate, BotStartedSpeakingFrame(), hablando=True)
    await _emitir(gate, BotStoppedSpeakingFrame(), hablando=False)
    t0 = time.monotonic()
    await gate.wait_until_idle(grace=0.2, settle=0.1, playout=0.0)
    assert time.monotonic() - t0 < 0.6


async def test_espera_a_que_el_bot_termine_de_hablar():
    gate, _ = await _montar()
    await _emitir(gate, BotStartedSpeakingFrame(), hablando=True)

    async def callar_luego():
        await asyncio.sleep(0.4)
        await gate.process_frame(BotStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)

    tarea = asyncio.create_task(callar_luego())
    t0 = time.monotonic()
    await gate.wait_until_idle(grace=0.3, settle=0.1, playout=0.0)
    transcurrido = time.monotonic() - t0
    # Cota por arriba también: sin ella, un gate colgado hasta el timeout pasaría el test.
    assert 0.4 <= transcurrido < 1.5, transcurrido
    await tarea


async def test_una_pausa_entre_frases_no_cuenta_como_fin_de_turno():
    # El TTS marca fin por SEGMENTO, no por turno: sin esto la pantalla cambiaba a media
    # explicación, que es justo el fallo que se reportó en una demo real.
    gate, _ = await _montar()
    await _emitir(gate, BotStartedSpeakingFrame(), hablando=True)

    async def hablar_con_pausa():
        await asyncio.sleep(0.2)
        await gate.process_frame(BotStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.2)
        await gate.process_frame(BotStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.4)
        await gate.process_frame(BotStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)

    tarea = asyncio.create_task(hablar_con_pausa())
    t0 = time.monotonic()
    await gate.wait_until_idle(grace=0.3, settle=0.5, playout=0.0)
    transcurrido = time.monotonic() - t0
    # Si hubiera picado con la primera pausa habría vuelto sobre los 0,2 s.
    assert 0.8 <= transcurrido < 2.5, transcurrido
    await tarea


async def test_el_margen_de_reproduccion_se_respeta():
    # `playout` evita mover la página encima de las últimas palabras. Solo se paga cuando hubo
    # turno que esperar: si el bot ya estaba callado, el gate sale antes por `grace`.
    gate, _ = await _montar()
    await _emitir(gate, BotStartedSpeakingFrame(), hablando=True)

    async def callar_luego():
        await asyncio.sleep(0.2)
        await gate.process_frame(BotStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)

    tarea = asyncio.create_task(callar_luego())
    t0 = time.monotonic()
    await gate.wait_until_idle(grace=0.3, settle=0.1, playout=0.3)
    transcurrido = time.monotonic() - t0
    # 0.2 (stop) + 0.1 (settle) + 0.3 (playout) ~= 0.6. La cota alta caza un cuelgue: sin ella un
    # gate que no detectara el fin de turno esperaría hasta el timeout (50s) y también pasaría.
    assert 0.5 <= transcurrido < 1.5, transcurrido
    await tarea


async def test_el_tope_de_seguridad_evita_colgarse():
    gate, _ = await _montar()
    await _emitir(gate, BotStartedSpeakingFrame(), hablando=True)  # y nunca deja de hablar
    t0 = time.monotonic()
    await gate.wait_until_idle(grace=0.2, settle=0.1, playout=0.0, timeout=0.5)
    transcurrido = time.monotonic() - t0
    assert 0.5 <= transcurrido < 2.0, transcurrido


async def test_el_gate_reenvia_todos_los_frames():
    # Está en medio del pipeline: si se tragara un frame, rompería el audio del bot.
    gate, sumidero = await _montar()
    await _emitir(gate, BotStartedSpeakingFrame(), hablando=True)
    await gate.process_frame(TextFrame("hola"), FrameDirection.DOWNSTREAM)
    await _emitir(gate, BotStoppedSpeakingFrame(), hablando=False)
    # `push_frame` es asíncrono, así que se comprueba que no se pierda ninguno, no el orden.
    esperados = {"StartFrame", "BotStartedSpeakingFrame", "TextFrame", "BotStoppedSpeakingFrame"}
    await _sondear(lambda: esperados.issubset(set(sumidero.vistos)))
    assert esperados.issubset(set(sumidero.vistos)), sumidero.vistos


async def test_transition_waits_for_matching_end_and_audio_drain():
    gate, _ = await _montar()
    done = asyncio.Event()
    gate.session = KnowledgeState(narration=done)
    moving = asyncio.create_task(gate.wait_for_transition())
    await asyncio.sleep(0)
    assert not moving.done()
    await _emitir(gate, BotStartedSpeakingFrame(), hablando=True)
    await _emitir(gate, BotStoppedSpeakingFrame(), hablando=False)
    stale = LLMFullResponseEndFrame()
    stale.metadata["demo_narration"] = asyncio.Event()
    await gate.process_frame(stale, FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.2)
    assert not moving.done()
    await _emitir(gate, BotStartedSpeakingFrame(), hablando=True)
    final = LLMFullResponseEndFrame()
    final.metadata["demo_narration"] = done
    await gate.process_frame(final, FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.2)
    assert not moving.done()
    await _emitir(gate, BotStoppedSpeakingFrame(), hablando=False)
    await asyncio.wait_for(moving, 1)


async def test_silent_step_has_no_speech_delay():
    await asyncio.wait_for(SpeechGate(KnowledgeState()).wait_for_transition(), 0.1)
