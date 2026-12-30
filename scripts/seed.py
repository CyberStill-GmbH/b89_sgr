"""Siembra del primer administrador. Se ejecuta en cada arranque, pero solo actúa una vez."""
from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.domain.models import Rol, Usuario

log = logging.getLogger("sgr.seed")


def asegurar_administrador(db: Session) -> Usuario | None:
    """
    Crea la cuenta administradora inicial si la tabla de usuarios está vacía.

    La contraseña se toma de ADMIN_CLAVE y queda marcada para cambio obligatorio en el
    primer ingreso, de modo que la credencial de instalación no persista en el tiempo.
    """
    if db.execute(select(func.count()).select_from(Usuario)).scalar_one():
        return None

    rol = db.execute(
        select(Rol).where(Rol.nombre == "Administrador")
    ).scalar_one_or_none()
    if rol is None:
        rol = Rol(
            nombre="Administrador",
            descripcion=security.ROLES_BASE["Administrador"]["descripcion"],
            permisos=security.ROLES_BASE["Administrador"]["permisos"],
            del_sistema=True,
        )
        db.add(rol)
        db.flush()

    admin = Usuario(
        usuario=settings.ADMIN_USUARIO,
        nombre=settings.ADMIN_NOMBRE,
        correo=settings.ADMIN_CORREO,
        cargo="Administrador del sistema",
        clave_hash=security.hashear_clave(settings.ADMIN_CLAVE),
        debe_cambiar_clave=True,
        activo=True,
        roles=[rol],
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)

    log.warning(
        "Se creó la cuenta administradora inicial «%s». Cambia su contraseña en el primer ingreso.",
        admin.usuario,
    )
    return admin
