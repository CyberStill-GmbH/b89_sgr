"""
Conexión opcional a Redis, con degradación elegante.

El SGR funciona SIN Redis: si `REDIS_HABILITADO=false`, si la biblioteca no está instalada, o
si el servidor no responde, `cliente()` devuelve None y quien lo use cae a memoria del proceso.
Igual que el resto de dependencias opcionales del sistema (cifrado, conectores de base), un
Redis caído no debe impedir que el sistema arranque ni atienda.

Se verifica la conexión una vez y, si falló, se reintenta cada cierto tiempo para reconectar
sin castigar cada petición con un intento que va a fallar.
"""
from __future__ import annotations

import logging
import time

from app.core.config import settings

log = logging.getLogger("sgr.redis")

# Para el registro: la URL puede llevar la contraseña, el servidor no.
_SERVIDOR = settings.REDIS_URL.rsplit("@", 1)[-1].split("://")[-1]

_cliente = None
_proximo_intento = 0.0
_REINTENTO_SEGUNDOS = 15.0


def cliente():
    """Devuelve un cliente de Redis vivo, o None si no hay (se usa memoria local)."""
    global _cliente, _proximo_intento

    if not settings.REDIS_HABILITADO:
        return None
    if _cliente is not None:
        return _cliente

    ahora = time.monotonic()
    if ahora < _proximo_intento:
        return None
    _proximo_intento = ahora + _REINTENTO_SEGUNDOS

    try:
        import redis  # dependencia opcional
    except ImportError:
        log.warning("REDIS_HABILITADO=true pero la biblioteca «redis» no está instalada; "
                    "se usa memoria local. Instala con:  pip install redis")
        return None

    try:
        c = redis.Redis.from_url(
            settings.REDIS_URL,
            socket_timeout=0.5, socket_connect_timeout=0.5,
            decode_responses=True,
        )
        c.ping()
    except Exception as exc:  # noqa: BLE001
        log.warning("Redis no responde en %s (%s); se usa memoria local.",
                    _SERVIDOR, exc)
        return None

    log.info("Redis conectado en %s.", _SERVIDOR)
    _cliente = c
    return _cliente


def marcar_caido() -> None:
    """Fuerza una reconexión en el próximo uso tras un fallo en una operación."""
    global _cliente, _proximo_intento
    _cliente = None
    _proximo_intento = time.monotonic() + _REINTENTO_SEGUNDOS


def disponible() -> bool:
    return cliente() is not None
