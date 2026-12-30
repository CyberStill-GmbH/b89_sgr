"""Rutas del registro de actividad (/api/actividad)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from app.core.config import settings
from app.core.deps import DbSession, requiere
from app.domain.models import RegistroActividad, Usuario
from app.modules.actividad import service as svc

router = APIRouter(prefix="/api/actividad", tags=["Registro de actividad"])


class ActividadSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    creado_en: datetime
    usuario_texto: str | None = None
    operacion: str | None = None
    naturaleza: str
    metodo: str
    ruta: str
    consulta: str | None = None
    estado_http: int | None = None
    duracion_ms: int | None = None
    origen_ip: str | None = None


class PaginaActividad(BaseModel):
    """Un tramo de resultados, con el total para poder navegar entre páginas."""

    total: int
    desplazamiento: int
    limite: int
    filas: list[ActividadSalida]


@router.get("", response_model=PaginaActividad, summary="Consultar la actividad")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("auditoria:ver")),
    usuario: str | None = Query(None, description="Nombre de usuario"),
    naturaleza: str | None = Query(
        None, description="lectura, escritura, descarga, acceso, seguridad, configuracion"
    ),
    operacion: str | None = Query(None, description="Texto de la operación"),
    solo_fallidas: bool = Query(False, description="Solo operaciones con error"),
    solo_denegadas: bool = Query(False, description="Solo accesos denegados"),
    desde: date | None = None,
    hasta: date | None = None,
    limite: int = Query(50, ge=1, le=500),
    desplazamiento: int = Query(0, ge=0, description="Cuántas filas saltar. Es la paginación."),
) -> Any:
    """
    Toda operación registrada, de la más reciente a la más antigua.

    A diferencia de la pista de auditoría, incluye las consultas: quién abrió la matriz,
    quién descargó un reporte, quién entró a la pantalla de usuarios. Es lo que permite
    reconstruir la conducta de una cuenta, no solo los cambios que dejó.
    """
    consulta = select(RegistroActividad)
    if usuario:
        consulta = consulta.where(RegistroActividad.usuario_texto.ilike(f"%{usuario}%"))
    if naturaleza:
        consulta = consulta.where(RegistroActividad.naturaleza == naturaleza)
    if operacion:
        consulta = consulta.where(RegistroActividad.operacion.ilike(f"%{operacion}%"))
    if solo_fallidas:
        consulta = consulta.where(RegistroActividad.estado_http >= 400)
    if solo_denegadas:
        consulta = consulta.where(RegistroActividad.estado_http.in_((401, 403)))
    if desde:
        consulta = consulta.where(
            RegistroActividad.creado_en >= datetime.combine(desde, datetime.min.time())
        )
    if hasta:
        consulta = consulta.where(
            RegistroActividad.creado_en <= datetime.combine(hasta, datetime.max.time())
        )
    # El registro de actividad crece con cada consulta que alguien hace: es la tabla que más
    # rápido se pone grande del sistema. Traerla entera para que el navegador la recorte era
    # sostenible con trescientas filas y deja de serlo con doscientas mil.
    total = db.execute(select(func.count()).select_from(consulta.subquery())).scalar_one()
    filas = db.execute(
        consulta.order_by(RegistroActividad.creado_en.desc(), RegistroActividad.id.desc())
        .offset(desplazamiento).limit(limite)
    ).scalars().all()

    return {
        "total": total,
        "desplazamiento": desplazamiento,
        "limite": limite,
        "filas": filas,
    }


@router.get("/resumen", summary="Actividad agregada")
def resumen(
    db: DbSession,
    _: Usuario = Depends(requiere("auditoria:ver")),
    dias: int = Query(7, ge=1, le=365),
) -> dict:
    """Quién usó el sistema, cómo, y cuántos accesos se denegaron."""
    datos = svc.resumen(db, dias)
    datos["configuracion"] = {
        "habilitado": settings.REGISTRO_ACTIVIDAD,
        "retencion_dias": settings.RETENCION_ACTIVIDAD_DIAS,
        "rutas_excluidas": list(svc.RUTAS_EXCLUIDAS),
        "nota": (
            "Las rutas excluidas son las que el propio sistema consulta de forma "
            "automática y repetida; anotarlas impediría leer el registro."
        ),
    }
    return datos


@router.get("/usuario/{usuario}", summary="Actividad de un usuario")
def por_usuario(
    usuario: str,
    db: DbSession,
    _: Usuario = Depends(requiere("auditoria:ver")),
    dias: int = Query(30, ge=1, le=365),
) -> dict:
    """
    Todo lo que hizo una cuenta en el periodo, con su patrón de uso.

    Es la vista que se necesita cuando hay que revisar la conducta de un usuario: en qué
    horarios entra, desde qué direcciones, qué consulta y qué descarga.
    """
    desde = datetime.now() - timedelta(days=dias)
    base = [RegistroActividad.usuario_texto == usuario, RegistroActividad.creado_en >= desde]

    total = db.execute(
        select(func.count(RegistroActividad.id)).where(*base)
    ).scalar_one()

    def agrupar(columna, limite=25):
        filas = db.execute(
            select(columna, func.count(RegistroActividad.id))
            .where(*base).group_by(columna)
            .order_by(func.count(RegistroActividad.id).desc()).limit(limite)
        ).all()
        return {(c or "—"): t for c, t in filas}

    # Reparto por hora del día, para detectar actividad fuera del horario habitual
    por_hora: dict[str, int] = {}
    for registro in db.execute(
        select(RegistroActividad.creado_en).where(*base)
    ).scalars().all():
        clave = f"{registro.hour:02d}"
        por_hora[clave] = por_hora.get(clave, 0) + 1

    ultimas = db.execute(
        select(RegistroActividad).where(*base)
        .order_by(RegistroActividad.creado_en.desc()).limit(60)
    ).scalars().all()

    return {
        "usuario": usuario,
        "dias": dias,
        "operaciones": total,
        "por_naturaleza": agrupar(RegistroActividad.naturaleza),
        "por_operacion": agrupar(RegistroActividad.operacion),
        "por_origen_ip": agrupar(RegistroActividad.origen_ip, 10),
        "por_hora": dict(sorted(por_hora.items())),
        "descargas": db.execute(
            select(func.count(RegistroActividad.id))
            .where(*base, RegistroActividad.naturaleza == "descarga",
                   RegistroActividad.estado_http < 400)
        ).scalar_one(),
        "accesos_denegados": db.execute(
            select(func.count(RegistroActividad.id))
            .where(*base, RegistroActividad.estado_http.in_((401, 403)))
        ).scalar_one(),
        "ultimas_operaciones": [
            ActividadSalida.model_validate(r) for r in ultimas
        ],
    }


@router.get("/naturalezas", summary="Tipos de operación registrados")
def naturalezas(_: Usuario = Depends(requiere("auditoria:ver"))) -> dict:
    return {
        "naturalezas": {
            "lectura": "Consultó información sin modificarla",
            "escritura": "Registró, modificó o eliminó información",
            "descarga": "Extrajo información del sistema en un archivo",
            "acceso": "Inició o cerró sesión",
            "seguridad": "Operó sobre cuentas, roles o contraseñas",
            "configuracion": "Cambió parámetros o la calibración metodológica",
            "sistema": "Operación automática o de mantenimiento",
        },
        "nota": (
            "La descarga se separa de la lectura a propósito: extraer información a un "
            "archivo es lo que permite que salga del sistema, y por eso merece su propia "
            "categoría al revisar."
        ),
    }
