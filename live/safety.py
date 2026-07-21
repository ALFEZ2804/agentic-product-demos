# Barreras de seguridad del agente. Viven aparte porque las usan a la vez `bot.py` (al recibir
# la URL de /start) y `browser.py` (en CADA navegación, incluida la herramienta open_url que
# maneja el LLM): filtrar solo en la entrada dejaba pasar todo lo que pidiera el modelo por voz.

import ipaddress
import socket
from urllib.parse import urlparse

# Hosts que nunca se abren aunque resuelvan a una IP pública.
_BLOCKED_NAMES = frozenset({"localhost", "metadata.google.internal", "metadata"})


def _as_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """La IP literal que el NAVEGADOR entenderá, o None si es un nombre de dominio.

    No basta con `ip_address()`: solo acepta el formato canónico, mientras que el parser de
    URLs de Chromium admite decimal (`2130706433`), octal (`0177.0.0.1`), hexadecimal
    (`0x7f000001`) y formas cortas (`127.1`) — todas equivalentes a 127.0.0.1. Comprobar solo
    el formato canónico dejaba pasar el loopback disfrazado.
    """
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    # inet_aton cubre las formas legacy de IPv4 (octal, hex, decimal, abreviadas).
    try:
        return ipaddress.ip_address(socket.inet_aton(host))
    except (OSError, ValueError):
        return None


def is_safe_target(url: str) -> bool:
    """True si la URL se puede abrir en el navegador del agente.

    La URL llega de fuera (body de /start) o del LLM (open_url, influenciable por voz y por el
    contenido de las páginas que visita). Como la pantalla del agente se publica como vídeo en
    una sala pública, abrir una dirección interna equivale a exfiltrarla: se narra y se ve.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False

    # El punto final ("localhost.") es válido en DNS y equivale al nombre sin punto.
    host = parsed.hostname.lower().rstrip(".")
    if host in _BLOCKED_NAMES or host.endswith(".internal") or host.endswith(".local"):
        return False

    ip = _as_ip(host)
    if ip is None:
        # Nombre de dominio: no resolvemos aquí. Sería I/O bloqueante y además no cerraría nada
        # (el DNS puede cambiar entre la comprobación y la navegación, y las redirecciones se
        # siguen igual). La barrera real para eso es el aislamiento de red del contenedor.
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local  # 169.254.0.0/16: metadatos del proveedor
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        # CGNAT: red interna en varios PaaS, y `is_private` no lo cubre.
        or ip in ipaddress.ip_network("100.64.0.0/10")
    )
