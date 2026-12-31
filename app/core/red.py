"""
Resolución de la dirección de origen de una petición, a prueba de falsificación.

Corrige CWE-348/CWE-290: tomar el elemento IZQUIERDO de `X-Forwarded-For` —que lo pone el
cliente— permitía evadir el límite de intentos rotándolo y envenenar la IP que queda en la
bitácora de accesos. La dirección fiable es la que escribió el proxy inverso de confianza más
externo: el elemento en la posición `PROXY_SALTOS_CONFIABLES` contando DESDE LA DERECHA.

Sin proxy (PROXY_CONFIABLE=false) se usa siempre la dirección directa de la conexión y la
cabecera se ignora por completo.
"""
from __future__ import annotations

from fastapi import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import settings


def ip_de_origen(request: Request) -> str | None:
    """Dirección de origen fiable de la petición."""
    directo = request.client.host if request.client else None

    if not settings.PROXY_CONFIABLE:
        # Sin proxy declarado, X-Forwarded-For lo puede poner cualquiera: se ignora.
        return directo

    reenviada = request.headers.get("X-Forwarded-For")
    if not reenviada:
        return directo

    partes = [p.strip() for p in reenviada.split(",") if p.strip()]
    if not partes:
        return directo

    # El cliente real es el que registró el proxy de confianza más externo: contamos
    # `saltos` posiciones desde la derecha. Con un proxy (saltos=1) es el último elemento.
    saltos = max(1, settings.PROXY_SALTOS_CONFIABLES)
    indice = len(partes) - saltos
    if indice < 0:
        indice = 0
    return partes[indice]


class OrigenReal:
    """
    Sustituye la dirección de la conexión por la del cliente real cuando hay proxy declarado.

    La pista de auditoría y el registro de actividad anotan `request.client.host`. Detrás de un
    balanceador esa dirección es la del balanceador, y todas las operaciones quedarían firmadas
    con la misma IP. Se corrige una sola vez, a la entrada, con la misma regla que ya usa el
    límite de intentos. Sin PROXY_CONFIABLE no cambia nada.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and settings.PROXY_CONFIABLE:
            origen = ip_de_origen(Request(scope))
            if origen:
                puerto = scope["client"][1] if scope.get("client") else 0
                scope = {**scope, "client": (origen, puerto)}
        await self.app(scope, receive, send)
