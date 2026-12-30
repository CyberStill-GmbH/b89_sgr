"""Dependencias compartidas: sesión de base de datos, usuario autenticado y permisos."""
from __future__ import annotations

from typing import Annotated, Callable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.core.database import ahora, obtener_sesion
from app.domain.models import Sesion, Usuario

DbSession = Annotated[Session, Depends(obtener_sesion)]


def _leer_token(request: Request) -> str | None:
    """Toma el token del encabezado Authorization o de la cookie de sesión."""
    cabecera = request.headers.get("Authorization", "")
    if cabecera.lower().startswith("bearer "):
        return cabecera[7:].strip() or None
    return request.cookies.get("sgr_sesion")


# Únicas rutas que se admiten con una contraseña pendiente de cambio: la que permite
# cambiarla, la que informa quién eres, y la que cierra la sesión. Cualquier otra queda
# vedada, incluidas las de solo lectura: mientras la contraseña sea la de instalación, la
# cuenta no debería poder consultar la matriz de riesgos.
RUTAS_SIN_CLAVE_VIGENTE: frozenset[str] = frozenset({
    "/api/auth/cambiar-clave",
    "/api/auth/salir",
    "/api/auth/yo",
    "/api/auth/permisos",
    "/api/auth/politica-clave",
})


def usuario_actual(request: Request, db: DbSession) -> Usuario:
    """Resuelve el usuario autenticado a partir del token de sesión."""
    token = _leer_token(request)
    if not token:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "No hay una sesión activa. Inicia sesión para continuar.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    sesion = db.execute(
        select(Sesion).where(Sesion.huella == security.huella_token(token))
    ).scalar_one_or_none()

    if sesion is None or not sesion.vigente:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "La sesión expiró o fue cerrada. Vuelve a iniciar sesión.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # ── Cierre por inactividad ───────────────────────────────────────────────
    #
    # Se mide desde la última operación de la persona. El sondeo automático de la campana de
    # avisos se marca con una cabecera y no cuenta: si contara, una pantalla abierta mantendría
    # la sesión viva indefinidamente y el control no serviría para nada.
    #
    # La sesión se revoca al expirar, en lugar de solo rechazar la petición, para que el token
    # no vuelva a servir si alguien lo tuviera guardado.
    from app.modules.catalogos.service import valor_de_acceso

    inactividad = valor_de_acceso(db, "inactividad_minutos")
    if inactividad > 0:
        ultimo = sesion.actualizado_en or sesion.creado_en
        inactiva = (ahora() - ultimo).total_seconds() / 60 if ultimo else 0
        if inactiva >= inactividad:
            sesion.revocada = True
            db.add(sesion)
            db.commit()
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                {
                    "error": "La sesión se cerró por inactividad.",
                    "detalles": [
                        f"Pasaron más de {inactividad} minutos sin actividad. "
                        "Vuelve a iniciar sesión para continuar.",
                    ],
                    "por_inactividad": True,
                },
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Se renueva la marca de actividad, salvo en el sondeo automático. La escritura se
        # acota a una vez cada treinta segundos: sin eso, cada petición de la interfaz
        # escribiría en la base sin que el resultado cambie.
        if request.headers.get("X-Sondeo-Automatico") != "1":
            if (ahora() - ultimo).total_seconds() >= 30:
                sesion.actualizado_en = ahora()
                db.add(sesion)
                db.commit()

    usuario = sesion.usuario
    if not usuario.activo:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "El usuario está inactivo.")
    if usuario.esta_bloqueado:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "El usuario está bloqueado temporalmente.")

    # Se deja disponible para la pista de auditoría del middleware
    request.state.usuario = usuario

    # La obligación de cambiar la contraseña se aplica ACÁ, en la dependencia por la que
    # pasa toda la API, y no endpoint por endpoint. La razón es que una comprobación que hay
    # que recordar añadir en cada ruta nueva es una comprobación que tarde o temprano se
    # olvida: así ocurrió con la versión anterior, que existía como dependencia y no estaba
    # cableada en ningún sitio, de modo que la contraseña de instalación servía por API de
    # forma indefinida aunque la interfaz mostrara el diálogo.
    if usuario.debe_cambiar_clave and request.url.path not in RUTAS_SIN_CLAVE_VIGENTE:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            {
                "error": "Debes cambiar tu contraseña antes de usar el sistema.",
                "detalles": [
                    "La contraseña con la que ingresaste está marcada para renovación: es la "
                    "de instalación, la restableció un administrador, o venció su plazo.",
                    "Cámbiala en POST /api/auth/cambiar-clave. Hasta entonces solo se admiten "
                    "esa operación, consultar tu propia sesión y cerrarla.",
                ],
                "debe_cambiar_clave": True,
            },
        )

    return usuario


UsuarioActual = Annotated[Usuario, Depends(usuario_actual)]


def requiere(*permisos: str) -> Callable[..., Usuario]:
    """
    Genera una dependencia que exige uno o más permisos.

    Uso:  def endpoint(_: Usuario = Depends(requiere("riesgo:crear"))): ...
    """

    def verificador(usuario: UsuarioActual) -> Usuario:
        faltantes = [p for p in permisos if not usuario.puede(p)]
        if faltantes:
            detalle = ", ".join(faltantes)
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Tu perfil no tiene el permiso necesario para esta acción ({detalle}).",
            )
        return usuario

    return verificador


def requiere_clave_vigente(usuario: UsuarioActual) -> Usuario:
    """
    Conservada por compatibilidad. La comprobación ya la hace `usuario_actual`.

    Se mantiene para que cualquier endpoint que la declare siga funcionando, pero no hace
    falta declararla: exigir la contraseña vigente en la dependencia base garantiza que no
    se pueda omitir en una ruta nueva por descuido.
    """
    return usuario
