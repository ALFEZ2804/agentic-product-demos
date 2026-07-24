# Invariante que protegía el test borrado (`test_zz_leak`): un secreto del entorno que aparezca
# en una línea de log de loguru sale como «redacted», nunca en claro. Canal privado (logs del
# deploy), pero es un fallo silencioso: si alguien rompe el umbral, los hints o el patcher, la
# redacción deja de actuar y nada avisa.

from loguru import logger

from live.bot import _install_log_redaction


def test_los_secretos_del_entorno_se_tachan_en_los_logs(monkeypatch):
    monkeypatch.setenv("DEMO_TEST_API_KEY", "clave-larga-secreta-123")  # len>=12 y hint KEY
    _install_log_redaction()  # re-lee el entorno ya con el secreto puesto

    capturado: list[str] = []
    sink = logger.add(capturado.append, format="{message}")
    try:
        logger.info("usando la clave clave-larga-secreta-123 para conectar")
    finally:
        logger.remove(sink)
        logger.configure(patcher=lambda record: None)  # no dejar el patcher del test instalado

    salida = "".join(capturado)
    assert "clave-larga-secreta-123" not in salida
    assert "«redacted»" in salida
