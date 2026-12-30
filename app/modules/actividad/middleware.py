"""
Intermediario que anota la actividad de cada petición.

Se ejecuta alrededor de cada llamada a la API, mide su duración y la anota con el usuario
que la hizo. Dos precauciones que no son opcionales:

*Nunca interrumpe la petición.* Si el registro falla —la base bloqueada, el disco lleno—,
se traga el error y deja la operación seguir. Un sistema que se cae porque no pudo escribir
su bitácora es peor que uno sin bitácora.

*Usa su propia sesión de base de datos.* La de la petición ya se cerró cuando el
intermediario recupera el control, y además una anotación no debe compartir transacción con
la operación que describe: si la operación se deshace, el registro de que se intentó debe
quedar igual.
"""
from __future__ import annotations

import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.core.config import settings
from app.core.database import SessionLocal
from app.modules.actividad import service as svc

log = logging.getLogger("sgr.actividad")


class RegistroDeActividad(BaseHTTPMiddleware):
    """Anota cada operación de la API en el registro de actividad."""

    async def dispatch(self, request: Request, call_next):
        if not settings.REGISTRO_ACTIVIDAD or not svc.debe_registrarse(request.url.path):
            return await call_next(request)

        inicio = time.perf_counter()
        respuesta = await call_next(request)
        duracion = int((time.perf_counter() - inicio) * 1000)

        try:
            # El usuario lo deja la dependencia de sesión en el estado de la petición.
            # Se copian sus valores en vez de conservar el objeto, porque su sesión de
            # base de datos ya se cerró y usarlo aquí sería frágil.
            usuario = getattr(request.state, "usuario", None)
            usuario_id = getattr(usuario, "id", None)
            usuario_texto = getattr(usuario, "usuario", None)

            # En un intento de acceso fallido no hay sesión, pero sí un nombre intentado:
            # anotarlo es lo que permite distinguir un error de tecleo de un tanteo.
            if usuario_texto is None:
                usuario_texto = getattr(request.state, "usuario_intentado", None)

            # Las peticiones sin sesión reconocida solo se anotan si fallaron por
            # autorización: un intento denegado es justamente lo que interesa vigilar.
            if usuario_id is None and respuesta.status_code not in (401, 403):
                return respuesta

            db = SessionLocal()
            try:
                svc.anotar(
                    db,
                    usuario_id=usuario_id,
                    usuario_texto=usuario_texto,
                    metodo=request.method,
                    ruta=request.url.path,
                    consulta=str(request.url.query) or None,
                    estado_http=respuesta.status_code,
                    duracion_ms=duracion,
                    origen_ip=request.client.host if request.client else None,
                    agente=request.headers.get("user-agent"),
                )
                db.commit()
            finally:
                db.close()
        except Exception as exc:
            # El registro no puede tumbar la operación que estaba describiendo
            log.warning("No se pudo anotar la actividad de %s %s: %s",
                        request.method, request.url.path, exc)

        return respuesta
