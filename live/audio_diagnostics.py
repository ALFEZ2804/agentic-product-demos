"""Métricas por llamada. Solo se conservan tiempos y contadores."""

import time

from loguru import logger


def _metric(value):
    return value if type(value) in (int, float) and 0 <= value <= 1_000_000 else None


class AudioDiagnostics:
    def __init__(self):
        self.active = False
        self.last_report = -float("inf")
        self.last_write = None
        self.frames = 0
        self.write_delay = 0.0
        self.source_delay = 0.0

    def source(self, buffered_until: float | None, duration: float) -> float:
        # Estimación por petición HTTP, sin contar audio de frases anteriores.
        now = time.monotonic()
        if buffered_until is None:
            buffered_until = now
        self.source_delay = max(self.source_delay, now - buffered_until)
        return max(now, buffered_until) + duration

    def written(self, duration: float) -> None:
        now = time.monotonic()
        if self.last_write is not None:
            self.write_delay = max(self.write_delay, now - self.last_write - duration)
        self.last_write = now
        self.frames += 1

    async def report(self, transport, message, sender):
        if not isinstance(message, dict) or message.get("demo") != "audio_diagnostics":
            return
        now = time.monotonic()
        if now - self.last_report < 1:
            return
        self.active = True
        self.last_report = now
        self.flush(_metric(message.get("loss")), _metric(message.get("jitter")))

    def flush(self, loss=None, jitter=None):
        logger.info(
            "audio_diag frames={} max_source_late_ms={:.1f} max_write_late_ms={:.1f} "
            "recv_loss={} recv_jitter_s={}",
            self.frames,
            self.source_delay * 1000,
            self.write_delay * 1000,
            loss,
            jitter,
        )
        self.frames = 0
        self.write_delay = self.source_delay = 0.0
