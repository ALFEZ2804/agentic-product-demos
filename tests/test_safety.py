# `is_safe_target` es la barrera que decide qué puede abrir el navegador del agente. Como su
# pantalla se publica como vídeo en una sala pública, abrir una dirección interna equivale a
# enseñarla. Se cubren sobre todo los DISFRACES, que es lo que se coló en su día.

import pytest

from live.safety import is_safe_target


@pytest.mark.parametrize(
    "url",
    [
        "https://mautic-demo-cbdg.onrender.com",
        "http://example.com/path?q=1",
        "https://sub.dominio.example.org:8443/x",
        "https://8.8.8.8",
    ],
)
def test_acepta_direcciones_publicas(url):
    assert is_safe_target(url) is True


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:3000",
        "http://127.0.0.1",
        "http://[::1]",
        "http://10.0.0.5",
        "http://192.168.1.1",
        "http://172.16.0.1",
        "http://169.254.169.254",  # metadatos del proveedor
        "http://100.64.0.1",  # CGNAT: interno en varios PaaS
        "http://0.0.0.0",
        "http://metadata.google.internal",
        "http://algo.internal",
        "http://algo.local",
    ],
)
def test_rechaza_direcciones_internas(url):
    assert is_safe_target(url) is False


@pytest.mark.parametrize(
    "url",
    [
        "http://2130706433",  # 127.0.0.1 en decimal
        "http://0177.0.0.1",  # octal
        "http://0x7f000001",  # hexadecimal
        "http://127.1",  # forma corta
        "http://127。0。0。1",  # puntos unicode que el navegador trata como puntos
        "http://localhost.",  # punto final: válido en DNS, mismo host
        "http://spam.localhost",  # Chromium resuelve cualquier subdominio a loopback
        "http://[::ffff:127.0.0.1]",  # loopback mapeado en IPv6
    ],
)
def test_rechaza_el_loopback_disfrazado(url):
    assert is_safe_target(url) is False


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com",
        "javascript:alert(1)",
        "data:text/html,<h1>x</h1>",
        "",
        "no-es-una-url",
        "https://",
    ],
)
def test_rechaza_esquemas_raros_y_basura(url):
    assert is_safe_target(url) is False
