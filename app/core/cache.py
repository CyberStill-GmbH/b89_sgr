"""
Caché de lecturas calientes, para no saturar la base de datos.

Varios valores —sobre todo los parámetros de la política de acceso— se leen en CADA petición
(el control de inactividad de la sesión) y en cada ingreso. Son treinta filas que no cambian
casi nunca, pero multiplicadas por cada petición de cada usuario son un goteo constante contra
la base. Esta caché las guarda un tiempo corto.

Usa Redis si está disponible (compartida entre procesos/réplicas); si no, memoria del proceso.
En ambos casos el valor expira solo, y una escritura invalida su clave, de modo que un cambio
en Administración se refleja enseguida y nunca hace falta reiniciar.

Solo deben cachearse lecturas idempotentes y poco cambiantes. NO cachear datos por usuario ni
resultados de reportes (su valor está en estar al día).
"""
from __future__ import annotations

import json
import threading
import time

from app.core import redis_cliente
from app.core.config import settings

_PREFIJO = "sgr:cache:"

# Respaldo en memoria del proceso: clave -> (expira_monotonic, valor_json)
_memoria: dict[str, tuple[float, str]] = {}
_candado = threading.Lock()


def _ttl(ttl: int | None) -> int:
    return ttl if ttl and ttl > 0 else settings.CACHE_TTL_SEGUNDOS


def obtener(clave: str, generador, ttl: int | None = None):
    """
    Devuelve el valor de `clave`, calculándolo con `generador()` si no está en caché.

    `generador` debe devolver algo serializable a JSON (números, textos, listas, dicts).
    """
    ttl = _ttl(ttl)
    rc = redis_cliente.cliente()

    if rc is not None:
        try:
            crudo = rc.get(_PREFIJO + clave)
            if crudo is not None:
                return json.loads(crudo)
            valor = generador()
            rc.setex(_PREFIJO + clave, ttl, json.dumps(valor))
            return valor
        except Exception:  # noqa: BLE001 — Redis cayó a mitad; seguimos con memoria
            redis_cliente.marcar_caido()

    ahora = time.monotonic()
    with _candado:
        entrada = _memoria.get(clave)
        if entrada and entrada[0] > ahora:
            return json.loads(entrada[1])
    valor = generador()
    with _candado:
        _memoria[clave] = (ahora + ttl, json.dumps(valor))
        # Poda perezosa para que el diccionario no crezca sin tope.
        if len(_memoria) > 2000:
            for k in [k for k, (exp, _) in _memoria.items() if exp <= ahora]:
                _memoria.pop(k, None)
    return valor


def invalidar(clave: str) -> None:
    """Elimina una clave concreta de la caché (tras escribir su valor en la base)."""
    rc = redis_cliente.cliente()
    if rc is not None:
        try:
            rc.delete(_PREFIJO + clave)
        except Exception:  # noqa: BLE001
            redis_cliente.marcar_caido()
    with _candado:
        _memoria.pop(clave, None)
