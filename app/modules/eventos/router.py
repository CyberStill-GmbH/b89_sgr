"""Rutas de la base de eventos de pérdida (/api/eventos)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, case

from app.core import metodologia
from app.core.deps import DbSession, requiere
from app.domain.models import EventoRiesgo, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.eventos import service as svc

router = APIRouter(prefix="/api/eventos", tags=["Eventos de pérdida"])


# ═════════════════════════════════════════════════════════════════════════════
# Esquemas
# ═════════════════════════════════════════════════════════════════════════════


# El largo lo manda el modelo. Escribirlo a mano acá es cómo el esquema y la base
# acaban discrepando: si el esquema admite menos, la API rechaza un dato que la base
# aceptaría; si admite más, guarda y luego revienta al devolverlo.
LARGO_TITULO = EventoRiesgo.__table__.c.titulo.type.length

class EventoCrear(BaseModel):
    titulo: str = Field(min_length=8, max_length=LARGO_TITULO)
    descripcion: str | None = None
    codigo: str | None = Field(default=None, max_length=24)
    tipo: str | None = Field(default=None, description="SI, CN o RO. Se hereda del riesgo.")

    riesgo_id: int | None = None
    proceso_id: int | None = None
    area_id: int | None = None

    factor_ro: str | None = None
    tipo_evento: str | None = Field(default=None, description="Una de las siete categorías")

    fecha_ocurrencia: date | None = None
    fecha_descubrimiento: date | None = None
    fecha_contabilizacion: date | None = None

    moneda: str = Field(default="PEN", max_length=6)
    perdida_bruta: float = Field(default=0, ge=0)
    recuperacion: float = Field(default=0, ge=0)
    perdida_potencial: float = Field(
        default=0, ge=0, description="Pérdida que se evitó gracias a los controles"
    )

    causa_raiz: str | None = None
    leccion_aprendida: str | None = None
    reportado_sbs: bool = False
    reportado_por: str | None = Field(default=None, max_length=160)


class EventoActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titulo: str | None = Field(default=None, min_length=8, max_length=LARGO_TITULO)
    descripcion: str | None = None
    riesgo_id: int | None = None
    proceso_id: int | None = None
    area_id: int | None = None
    factor_ro: str | None = None
    tipo_evento: str | None = None
    fecha_ocurrencia: date | None = None
    fecha_descubrimiento: date | None = None
    fecha_contabilizacion: date | None = None
    perdida_bruta: float | None = Field(default=None, ge=0)
    recuperacion: float | None = Field(default=None, ge=0)
    perdida_potencial: float | None = Field(default=None, ge=0)
    causa_raiz: str | None = None
    leccion_aprendida: str | None = None
    reportado_sbs: bool | None = None
    estado: str | None = None


class CierreEvento(BaseModel):
    causa_raiz: str = Field(min_length=15, description="Por qué ocurrió, no qué ocurrió")
    leccion_aprendida: str | None = None


class EventoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    titulo: str
    descripcion: str | None = None
    tipo: str
    riesgo_id: int | None = None
    proceso_id: int | None = None
    area_id: int | None = None
    factor_ro: str | None = None
    tipo_evento: str | None = None
    severidad: str
    fecha_ocurrencia: date | None = None
    fecha_descubrimiento: date | None = None
    fecha_contabilizacion: date | None = None
    fecha_cierre: date | None = None
    moneda: str
    perdida_bruta: float
    recuperacion: float
    perdida_neta: float
    perdida_potencial: float
    causa_raiz: str | None = None
    leccion_aprendida: str | None = None
    reportado_sbs: bool
    reportado_por: str | None = None
    estado: str


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Consulta
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=list[EventoSalida], summary="Consultar eventos de pérdida")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("evento:ver")),
    tipo: str | None = None,
    riesgo_id: int | None = None,
    proceso_id: int | None = None,
    tipo_evento: str | None = None,
    factor_ro: str | None = None,
    severidad: str | None = None,
    estado: str | None = None,
    desde: date | None = Query(None, description="Fecha de ocurrencia desde"),
    hasta: date | None = Query(None, description="Fecha de ocurrencia hasta"),
    perdida_minima: float | None = Query(None, ge=0),
    solo_sin_causa_raiz: bool = False,
    solo_no_reportados: bool = Query(False, description="Pendientes de reporte a la SBS"),
) -> Any:
    consulta = select(EventoRiesgo)
    if tipo:
        consulta = consulta.where(EventoRiesgo.tipo == tipo.upper())
    if riesgo_id:
        consulta = consulta.where(EventoRiesgo.riesgo_id == riesgo_id)
    if proceso_id:
        consulta = consulta.where(EventoRiesgo.proceso_id == proceso_id)
    if tipo_evento:
        consulta = consulta.where(EventoRiesgo.tipo_evento == tipo_evento)
    if factor_ro:
        consulta = consulta.where(EventoRiesgo.factor_ro == factor_ro)
    if severidad:
        consulta = consulta.where(EventoRiesgo.severidad == severidad)
    if estado:
        consulta = consulta.where(EventoRiesgo.estado == estado)
    if desde:
        consulta = consulta.where(EventoRiesgo.fecha_ocurrencia >= desde)
    if hasta:
        consulta = consulta.where(EventoRiesgo.fecha_ocurrencia <= hasta)
    if perdida_minima is not None:
        consulta = consulta.where(EventoRiesgo.perdida_neta >= perdida_minima)
    if solo_sin_causa_raiz:
        consulta = consulta.where(EventoRiesgo.causa_raiz.is_(None))
    if solo_no_reportados:
        consulta = consulta.where(EventoRiesgo.reportado_sbs == False)
    return db.execute(
        consulta.order_by(
            case((EventoRiesgo.fecha_ocurrencia.is_(None), 1), else_=0),
            EventoRiesgo.fecha_ocurrencia.desc(),
            EventoRiesgo.codigo,
        )
    ).scalars().unique().all()


@router.get("/resumen", summary="Perfil de pérdidas de la entidad")
def resumen(
    db: DbSession,
    _: Usuario = Depends(requiere("evento:ver")),
    anio: int | None = Query(None, description="Año de ocurrencia; por defecto, todos"),
) -> dict:
    """
    Agrega las pérdidas por categoría de evento y por factor, que es la vista que pide
    el reporte regulatorio, junto con los pendientes de gestión.
    """
    filtro = []
    if anio:
        filtro = [
            EventoRiesgo.fecha_ocurrencia >= date(anio, 1, 1),
            EventoRiesgo.fecha_ocurrencia <= date(anio, 12, 31),
        ]

    def agrupar(columna) -> list[dict]:
        filas = db.execute(
            select(
                columna,
                func.count(EventoRiesgo.id),
                func.sum(EventoRiesgo.perdida_neta),
            ).where(*filtro).group_by(columna).order_by(func.sum(EventoRiesgo.perdida_neta).desc())
        ).all()
        return [
            {
                "categoria": clave or "Sin clasificar",
                "eventos": total,
                "perdida_neta": round(perdida or 0, 2),
            }
            for clave, total, perdida in filas
        ]

    totales = db.execute(
        select(
            func.count(EventoRiesgo.id),
            func.sum(EventoRiesgo.perdida_bruta),
            func.sum(EventoRiesgo.recuperacion),
            func.sum(EventoRiesgo.perdida_neta),
            func.sum(EventoRiesgo.perdida_potencial),
        ).where(*filtro)
    ).one()

    sin_causa = db.execute(
        select(func.count(EventoRiesgo.id)).where(*filtro, EventoRiesgo.causa_raiz.is_(None))
    ).scalar_one()
    sin_reportar = db.execute(
        select(func.count(EventoRiesgo.id)).where(*filtro, EventoRiesgo.reportado_sbs == False)
    ).scalar_one()
    abiertos = db.execute(
        select(func.count(EventoRiesgo.id)).where(*filtro, EventoRiesgo.estado != "Cerrado")
    ).scalar_one()

    return {
        "periodo": anio or "todos los años",
        "totales": {
            "eventos": totales[0] or 0,
            "perdida_bruta": round(totales[1] or 0, 2),
            "recuperacion": round(totales[2] or 0, 2),
            "perdida_neta": round(totales[3] or 0, 2),
            "perdida_evitada_por_controles": round(totales[4] or 0, 2),
        },
        "por_categoria_basilea": agrupar(EventoRiesgo.tipo_evento),
        "por_factor_ro": agrupar(EventoRiesgo.factor_ro),
        "por_tipo": agrupar(EventoRiesgo.tipo),
        "por_severidad": agrupar(EventoRiesgo.severidad),
        "pendientes": {
            "sin_causa_raiz": sin_causa,
            "sin_reportar_sbs": sin_reportar,
            "abiertos": abiertos,
        },
    }


@router.get("/categorias", summary="Categorías de evento y factores admitidos")
def categorias(_: Usuario = Depends(requiere("evento:ver"))) -> dict:
    return {
        "categorias_basilea": list(metodologia.TIPOS_EVENTO),
        "factores_ro": list(metodologia.FACTORES_RO),
        "estados": list(svc.ESTADOS),
        "severidades": list(svc.SEVERIDADES),
        "nota": (
            "La severidad no se declara: el sistema la deriva de la pérdida neta usando "
            "los mismos rangos económicos que la matriz de riesgos."
        ),
    }


@router.get("/{evento_id}", response_model=EventoSalida, summary="Consultar un evento")
def obtener(evento_id: int, db: DbSession, _: Usuario = Depends(requiere("evento:ver"))) -> Any:
    return svc.obtener(db, evento_id)


# ═════════════════════════════════════════════════════════════════════════════
# Alta, modificación y cierre
# ═════════════════════════════════════════════════════════════════════════════


@router.post("", status_code=201, summary="Registrar un evento de pérdida")
def crear(
    datos: EventoCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("evento:crear")),
) -> dict:
    """
    Registra el evento y contrasta la frecuencia observada con la matriz.

    Si el riesgo asociado se materializa más de lo que su probabilidad estimada admite,
    la respuesta lo advierte: es la señal de que la valoración quedó desactualizada.
    """
    contenido = datos.model_dump(exclude_none=True)
    contenido.setdefault("reportado_por", autor.nombre)
    evento, alertas = svc.crear(db, contenido)

    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="evento_riesgo", entidad_id=evento.id,
        descripcion=(
            f"Se registró el evento {evento.codigo} — {evento.titulo}. "
            f"Pérdida neta S/ {evento.perdida_neta:,.2f}, severidad {evento.severidad}."
        ),
        despues=auditoria.instantanea(evento), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(evento)
    return {
        "evento": EventoSalida.model_validate(evento),
        "alertas_de_matriz": alertas,
    }


@router.patch("/{evento_id}", response_model=EventoSalida, summary="Modificar un evento")
def actualizar(
    evento_id: int,
    datos: EventoActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("evento:editar")),
) -> Any:
    evento = svc.obtener(db, evento_id)
    antes = auditoria.instantanea(evento)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")
    svc.actualizar(db, evento, cambios)
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="evento_riesgo", objeto=evento, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(evento)
    return evento


@router.post("/{evento_id}/cerrar", response_model=EventoSalida, summary="Cerrar un evento")
def cerrar(
    evento_id: int,
    datos: CierreEvento,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("evento:cerrar")),
) -> Any:
    """Cierre con análisis de causa raíz, que es obligatorio."""
    evento = svc.obtener(db, evento_id)
    svc.cerrar(db, evento, datos.causa_raiz, datos.leccion_aprendida)
    auditoria.registrar(
        db, usuario=autor, accion="cerrar", entidad="evento_riesgo", entidad_id=evento.id,
        descripcion=f"Se cerró el evento {evento.codigo}. Causa raíz: {datos.causa_raiz}",
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(evento)
    return evento


@router.get("/riesgo/{riesgo_id}/historial", summary="Historial de materialización de un riesgo")
def historial(
    riesgo_id: int, db: DbSession, _: Usuario = Depends(requiere("evento:ver"))
) -> dict:
    """Cuántas veces se materializó el riesgo y cuánto costó, con las alertas vigentes."""
    from app.modules.riesgos import service as riesgos

    riesgo = riesgos.obtener(db, riesgo_id)
    return {
        "riesgo": {
            "codigo": riesgo.codigo,
            "nombre": riesgo.nombre,
            "nivel_probabilidad": riesgo.nivel_probabilidad,
            "etiqueta_probabilidad": metodologia.etiqueta_probabilidad(riesgo.nivel_probabilidad),
            "impacto_estimado": riesgo.impacto_soles,
        },
        "acumulado": svc.resumen_por_riesgo(db, riesgo_id),
        "alertas": svc.alertas_de_frecuencia(db, riesgo),
        "eventos": [
            {
                "codigo": e.codigo,
                "titulo": e.titulo,
                "fecha_ocurrencia": e.fecha_ocurrencia,
                "perdida_neta": e.perdida_neta,
                "severidad": e.severidad,
                "estado": e.estado,
            }
            for e in db.execute(
                select(EventoRiesgo)
                .where(EventoRiesgo.riesgo_id == riesgo_id)
                .order_by(
                    case((EventoRiesgo.fecha_ocurrencia.is_(None), 1), else_=0),
                    EventoRiesgo.fecha_ocurrencia.desc(),
                )
            ).scalars().all()
        ],
    }
