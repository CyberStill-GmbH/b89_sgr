"""
Cola de trabajos en segundo plano, sobre Redis Streams.

Enviar un correo puede tardar veinte segundos si el servidor no responde, y hasta ahora los
esperaba quien pulsó el botón —o el vigilante, uno por uno—. Con la cola, la petición termina en
el acto y el envío ocurre aparte, con reintentos.

Cómo se comporta
────────────────
· Un trabajo solo se da por hecho cuando termina bien. Si el proceso muere a la mitad, otro lo
  recoge a los tres minutos. A cambio, un correo podría repetirse en ese caso extremo: es
  preferible un aviso doble a uno perdido.
· Un trabajo que falla se reintenta hasta INTENTOS veces. Después se abandona y queda anotado.
· El contenido viaja cifrado: puede llevar una contraseña temporal, y Redis no es lugar para ella.
· Sin Redis no hay cola: `encolar` devuelve False y quien llama hace el trabajo en el momento,
  como siempre. Redis sigue siendo opcional.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections.abc import Callable

from app.core import redis_cliente, secretos
from app.core.config import settings

log = logging.getLogger("sgr.cola")

CLAVE = "sgr:cola"
GRUPO = "sgr"
REINTENTO_MS = 180_000
INTENTOS = 5
PAUSA_SEGUNDOS = 1.0
MAXIMO = 10_000  # Tope de seguridad: una cola que nadie atiende no debe llenar Redis.

_CONSUMIDOR = f"{socket.gethostname()}-{os.getpid()}"

# Un manejador devuelve None si el trabajo quedó hecho, o el motivo si hay que reintentarlo.
# `ultimo` le avisa de que no habrá otra oportunidad.
Manejador = Callable[[dict, bool], str | None]
_manejadores: dict[str, Manejador] = {}

_detener = threading.Event()
_hilo: threading.Thread | None = None


def registrar(tipo: str, manejador: Manejador) -> None:
    _manejadores[tipo] = manejador


def activa() -> bool:
    """Hay quien atienda la cola y dónde guardarla. Sin las dos cosas, encolar sería perder."""
    return bool(
        _hilo and _hilo.is_alive() and secretos.DISPONIBLE and redis_cliente.disponible()
    )


def encolar(tipo: str, datos: dict, vigencia: int | None = None) -> bool:
    """
    Deja un trabajo en la cola. False si no se pudo: entonces hay que hacerlo en el momento.

    `vigencia` son los segundos tras los cuales ya no tiene sentido ejecutarlo.
    """
    if tipo not in _manejadores or not activa():
        return False
    try:
        redis_cliente.cliente().xadd(
            CLAVE,
            {
                "tipo": tipo,
                "datos": secretos.cifrar(json.dumps(datos)),
                "vence": str(int(time.time()) + vigencia) if vigencia else "",
            },
            maxlen=MAXIMO,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("No se pudo encolar «%s» (%s); se hará en el momento.", tipo, exc)
        redis_cliente.marcar_caido()
        return False


def _procesar(r, identificador: str, campos: dict, intento: int) -> None:
    tipo = campos.get("tipo", "")
    ultimo = intento >= INTENTOS
    manejador = _manejadores.get(tipo)

    if manejador is None:
        error, ultimo = "tipo de trabajo desconocido", True
    elif campos.get("vence") and time.time() > int(campos["vence"]):
        error, ultimo = "caducó antes de poder ejecutarse", True
    else:
        try:
            error = manejador(json.loads(secretos.descifrar(campos["datos"])), ultimo)
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"

    if error and not ultimo:
        log.warning("Trabajo «%s»: intento %s de %s fallido (%s).", tipo, intento, INTENTOS, error)
        return  # Sin confirmar: se recoge de nuevo a los tres minutos.
    if error:
        log.error("Trabajo «%s» abandonado tras %s intento(s): %s", tipo, intento, error)
    r.xack(CLAVE, GRUPO, identificador)
    r.xdel(CLAVE, identificador)


def atender(r) -> bool:
    """Ejecuta un trabajo: antes los que quedaron a medias y luego los nuevos. False si no hay."""
    vencidos = r.xpending_range(
        CLAVE, GRUPO, min="-", max="+", count=1, idle=REINTENTO_MS
    )
    if vencidos:
        identificador = vencidos[0]["message_id"]
        intento = vencidos[0]["times_delivered"] + 1
        # `min_idle_time` hace que, si dos procesos lo intentan a la vez, solo uno lo consiga.
        for clave, campos in r.xclaim(
            CLAVE, GRUPO, _CONSUMIDOR, REINTENTO_MS, [identificador]
        ):
            _procesar(r, clave, campos, intento)
        return True

    nuevos = r.xreadgroup(GRUPO, _CONSUMIDOR, {CLAVE: ">"}, count=1)
    if not nuevos:
        return False
    for clave, campos in nuevos[0][1]:
        _procesar(r, clave, campos, 1)
    return True


def _ciclo() -> None:
    preparado = None
    while not _detener.is_set():
        hubo = False
        r = redis_cliente.cliente()
        if r is not None:
            try:
                if preparado is not r:
                    _crear_grupo(r)
                    preparado = r
                hubo = atender(r)
            except Exception as exc:  # noqa: BLE001
                log.warning("La cola se interrumpió (%s); se reintenta.", exc)
                redis_cliente.marcar_caido()
                preparado = None
        if not hubo:
            _detener.wait(PAUSA_SEGUNDOS)


def _crear_grupo(r) -> None:
    try:
        r.xgroup_create(CLAVE, GRUPO, id="0", mkstream=True)
    except Exception as exc:  # noqa: BLE001
        if "BUSYGROUP" not in str(exc):  # Ya existía: es lo normal al reiniciar.
            raise


def iniciar() -> None:
    global _hilo
    if not settings.REDIS_HABILITADO:
        log.info("Sin Redis: los correos se envían en el momento, sin cola.")
        return
    if _hilo and _hilo.is_alive():
        return
    _detener.clear()
    _hilo = threading.Thread(target=_ciclo, name="sgr-cola", daemon=True)
    _hilo.start()
    log.info("Cola de trabajos activa.")


def detener() -> None:
    _detener.set()
    if _hilo and _hilo.is_alive():
        _hilo.join(timeout=22)  # Lo que puede tardar un correo ya empezado.
