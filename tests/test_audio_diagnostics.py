from unittest.mock import Mock

import pytest

from live import audio_diagnostics


async def test_reports_only_numeric_metrics_and_preserves_delivery_clock(monkeypatch):
    clock = Mock()
    monkeypatch.setattr(audio_diagnostics, "time", clock)
    log = Mock()
    monkeypatch.setattr(audio_diagnostics, "logger", log)
    probe = audio_diagnostics.AudioDiagnostics()
    clock.monotonic.return_value = 10
    await probe.report(None, {"demo": "other"}, None)
    assert not probe.active
    message = {"demo": "audio_diagnostics", "loss": 0, "jitter": "private"}
    await probe.report(None, message, None)
    assert probe.active
    assert log.info.call_args.args[-2:] == (0, None)
    end = probe.source(None, 0.1)
    clock.monotonic.return_value = 10.12
    probe.source(end, 0.1)
    await probe.report(None, message, None)
    assert log.info.call_count == 1
    clock.monotonic.return_value = 12
    probe.written(0.04)
    await probe.report(None, message, None)
    assert log.info.call_args.args[1:4] == pytest.approx((1, 20, 0))
    clock.monotonic.return_value = 12.07
    probe.written(0.04)
    assert probe.write_delay == pytest.approx(0.03)
    assert probe.source_delay == 0
    probe.flush()
    assert log.info.call_args.args[1:4] == pytest.approx((1, 0, 30))
