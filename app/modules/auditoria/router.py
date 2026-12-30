"""Rutas de consulta de la pista de auditoría (/api/auditoria)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from app.core.deps import DbSession, requiere
from app.domain.models import Auditoria, IntentoAcceso, Usuario

router = APIRouter(prefix="/api/auditoria", tags=["Auditoría"])


class AsientoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    creado_en: datetime
    usuario_texto: str | None = None
    accion: str
    entidad: str
    entidad_id: int | None = None
    descripcion: str | None = None
    valores_antes: dict | None = None
    valores_despues: dict | None = None
    origen_ip: str | None = None


class Pagina(BaseModel):
    """
    Un tramo de resultados, con el total para poder ofrecer la navegación.

    Sin el total, la pantalla no puede decir «página 3 de 47» ni desactivar «Siguiente» en la
    última: solo sabría que le llegaron N filas, y tendría que adivinar si hay más pidiendo una
    más de las que muestra. El COUNT cuesta una consulta y evita esa adivinanza.
    """

    total: int
    desplazamiento: int
    limite: int
    filas: list[AsientoSalida]


@router.get("", response_model=Pagina, summary="Consultar la pista de auditoría")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("auditoria:ver")),
    entidad: str | None = Query(None, description="riesgo, control, plan_accion, usuario…"),
    entidad_id: int | None = None,
    accion: str | None = Query(None, description="crear, editar, eliminar, evaluar, aprobar…"),
    usuario: str | None = None,
    desde: date | None = None,
    hasta: date | None = None,
    limite: int = Query(50, ge=1, le=500),
    desplazamiento: int = Query(0, ge=0, description="Cuántas filas saltar. Es la paginación."),
) -> Any:
    consulta = select(Auditoria)
    if entidad:
        consulta = consulta.where(Auditoria.entidad == entidad)
    if entidad_id:
        consulta = consulta.where(Auditoria.entidad_id == entidad_id)
    if accion:
        consulta = consulta.where(Auditoria.accion == accion)
    if usuario:
        consulta = consulta.where(Auditoria.usuario_texto.ilike(f"%{usuario}%"))
    if desde:
        consulta = consulta.where(Auditoria.creado_en >= datetime.combine(desde, datetime.min.time()))
    if hasta:
        consulta = consulta.where(
            Auditoria.creado_en <= datetime.combine(hasta, datetime.max.time())
        )
    # El total se cuenta sobre los MISMOS filtros, no sobre la tabla entera: si el filtro dice
    # «solo los de Ana en marzo», el número de páginas tiene que ser el de esa consulta.
    total = db.execute(
        select(func.count()).select_from(consulta.subquery())
    ).scalar_one()

    filas = db.execute(
        consulta.order_by(Auditoria.creado_en.desc(), Auditoria.id.desc())
        .offset(desplazamiento).limit(limite)
    ).scalars().all()

    return {
        "total": total,
        "desplazamiento": desplazamiento,
        "limite": limite,
        "filas": filas,
    }


@router.get("/resumen", summary="Actividad registrada")
def resumen(
    db: DbSession,
    _: Usuario = Depends(requiere("auditoria:ver")),
    dias: int = Query(30, ge=1, le=365),
) -> dict:
    """Actividad de los últimos días, por acción, entidad y usuario."""
    desde = datetime.now() - timedelta(days=dias)

    def agrupar(columna) -> dict[str, int]:
        filas = db.execute(
            select(columna, func.count(Auditoria.id))
            .where(Auditoria.creado_en >= desde)
            .group_by(columna)
            .order_by(func.count(Auditoria.id).desc())
        ).all()
        return {(clave or "—"): total for clave, total in filas}

    accesos = db.execute(
        select(
            func.count(IntentoAcceso.id),
            func.sum(func.cast(IntentoAcceso.exitoso, __import__("sqlalchemy").Integer)),
        ).where(IntentoAcceso.creado_en >= desde)
    ).one()

    return {
        "dias": dias,
        "total_asientos": db.execute(
            select(func.count(Auditoria.id)).where(Auditoria.creado_en >= desde)
        ).scalar_one(),
        "por_accion": agrupar(Auditoria.accion),
        "por_entidad": agrupar(Auditoria.entidad),
        "por_usuario": agrupar(Auditoria.usuario_texto),
        "accesos": {
            "intentos": accesos[0] or 0,
            "exitosos": int(accesos[1] or 0),
            "fallidos": (accesos[0] or 0) - int(accesos[1] or 0),
        },
    }


@router.get("/accesos", summary="Bitácora de intentos de acceso")
def accesos(
    db: DbSession,
    _: Usuario = Depends(requiere("auditoria:ver")),
    solo_fallidos: bool = False,
    limite: int = Query(50, ge=1, le=500),
    desplazamiento: int = Query(0, ge=0),
) -> dict:
    consulta = select(IntentoAcceso)
    if solo_fallidos:
        consulta = consulta.where(IntentoAcceso.exitoso == False)

    total = db.execute(select(func.count()).select_from(consulta.subquery())).scalar_one()
    filas = db.execute(
        consulta.order_by(IntentoAcceso.creado_en.desc())
        .offset(desplazamiento).limit(limite)
    ).scalars().all()

    return {
        "total": total,
        "desplazamiento": desplazamiento,
        "limite": limite,
        "filas": [
            {
                "fecha": i.creado_en,
                "usuario": i.usuario_texto,
                "exitoso": i.exitoso,
                "motivo": i.motivo,
                "origen_ip": i.origen_ip,
            }
            for i in filas
        ],
    }


@router.get("/{entidad}/{entidad_id}", response_model=list[AsientoSalida], summary="Historia de un registro")
def historia(
    entidad: str,
    entidad_id: int,
    db: DbSession,
    _: Usuario = Depends(requiere("auditoria:ver")),
) -> Any:
    """Todos los asientos de un registro concreto, del más reciente al más antiguo."""
    asientos = db.execute(
        select(Auditoria)
        .where(Auditoria.entidad == entidad, Auditoria.entidad_id == entidad_id)
        .order_by(Auditoria.creado_en.desc(), Auditoria.id.desc())
    ).scalars().all()
    if not asientos:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No hay asientos registrados para {entidad} #{entidad_id}.",
        )
    return asientos
