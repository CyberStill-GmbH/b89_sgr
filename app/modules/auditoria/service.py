"""
Servicio de pista de auditoría.

Todo módulo que crea, modifica o elimina información llama a `registrar`, de modo que
el sistema conserve trazabilidad completa de las acciones sobre la matriz de riesgos.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.domain.models import Auditoria, Usuario

# Campos que nunca se copian a la pista de auditoría
OMITIR = {"clave_hash", "clave", "clave_nueva", "clave_actual", "huella"}


def instantanea(objeto: Any, campos: list[str] | None = None) -> dict:
    """Captura el estado serializable de un objeto del modelo."""
    if objeto is None:
        return {}
    columnas = campos or [c.name for c in objeto.__table__.columns]
    salida: dict[str, Any] = {}
    for nombre in columnas:
        if nombre in OMITIR:
            continue
        valor = getattr(objeto, nombre, None)
        if isinstance(valor, (datetime, date)):
            valor = valor.isoformat()
        salida[nombre] = valor
    return salida


def diferencias(antes: dict, despues: dict) -> dict:
    """Devuelve solo los campos que cambiaron, en formato {campo: [antes, después]}."""
    cambios: dict[str, list] = {}
    for clave in set(antes) | set(despues):
        va, vd = antes.get(clave), despues.get(clave)
        if va != vd and clave not in ("actualizado_en", "creado_en"):
            cambios[clave] = [va, vd]
    return cambios


def registrar(
    db: Session,
    *,
    usuario: Usuario | None,
    accion: str,
    entidad: str,
    entidad_id: int | None = None,
    descripcion: str | None = None,
    antes: dict | None = None,
    despues: dict | None = None,
    origen_ip: str | None = None,
    ruta: str | None = None,
    confirmar: bool = True,
) -> Auditoria:
    """
    Asienta un registro en la pista de auditoría.

    `accion` usa verbos normalizados: crear · editar · eliminar · evaluar · aprobar ·
    validar · medir · acceder · cerrar_sesion · exportar · configurar.
    """
    registro = Auditoria(
        usuario_id=getattr(usuario, "id", None),
        usuario_texto=getattr(usuario, "usuario", None),
        accion=accion,
        entidad=entidad,
        entidad_id=entidad_id,
        descripcion=descripcion,
        valores_antes=antes or None,
        valores_despues=despues or None,
        origen_ip=origen_ip,
        ruta=ruta,
    )
    db.add(registro)
    if confirmar:
        db.commit()
        db.refresh(registro)
    else:
        db.flush()
    return registro


def registrar_cambio(
    db: Session,
    *,
    usuario: Usuario | None,
    entidad: str,
    objeto: Any,
    antes: dict,
    descripcion: str | None = None,
    origen_ip: str | None = None,
    confirmar: bool = True,
) -> Auditoria | None:
    """Atajo para ediciones: calcula el delta y solo asienta si hubo cambios reales."""
    despues = instantanea(objeto)
    cambios = diferencias(antes, despues)
    if not cambios:
        return None
    return registrar(
        db,
        usuario=usuario,
        accion="editar",
        entidad=entidad,
        entidad_id=getattr(objeto, "id", None),
        descripcion=descripcion or f"Se modificaron {len(cambios)} campo(s).",
        antes={k: v[0] for k, v in cambios.items()},
        despues={k: v[1] for k, v in cambios.items()},
        origen_ip=origen_ip,
        confirmar=confirmar,
    )
