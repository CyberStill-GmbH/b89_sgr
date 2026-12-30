"""
Seguimiento y revisión.

Cierra el ciclo de la norma: identificar, evaluar, tratar y **revisar**. Cada revisión de
un riesgo queda asentada con el score antes y después, de modo que se pueda demostrar
ante una auditoría que el monitoreo existió y no fue solo una declaración en el papel.

La agenda reúne en un solo lugar todo lo que está pendiente de atención, que es la vista
que un gestor de riesgos necesita al empezar el día.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.fechas import sumar_meses
from app.core.deps import DbSession, requiere
from app.domain.models import Control, EventoRiesgo, PlanAccion, Riesgo, Seguimiento, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.riesgos import service as riesgos

router = APIRouter(prefix="/api/seguimiento", tags=["Seguimiento"])

TIPOS = (
    "Revisión periódica",
    "Revisión por cambio",
    "Revisión por evento",
    "Revisión de auditoría",
    "Revisión por indicador",
)


# ═════════════════════════════════════════════════════════════════════════════
# Esquemas
# ═════════════════════════════════════════════════════════════════════════════


class SeguimientoCrear(BaseModel):
    riesgo_id: int
    tipo: str = Field(default="Revisión periódica")
    hallazgo: str = Field(min_length=10, description="Qué se observó en la revisión")
    conclusion: str | None = None
    requiere_accion: bool = False
    proxima_revision: date | None = Field(
        default=None, description="Si se omite, se calcula según la frecuencia del riesgo"
    )
    registrado_por: str | None = Field(default=None, max_length=160)


class SeguimientoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    riesgo_id: int
    fecha: date
    tipo: str
    hallazgo: str | None = None
    conclusion: str | None = None
    score_anterior: float | None = None
    score_nuevo: float | None = None
    requiere_accion: bool
    registrado_por: str | None = None
    proxima_revision: date | None = None


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Registro de revisiones
# ═════════════════════════════════════════════════════════════════════════════


def registrar(db: Session, datos: dict, registrado_por: str) -> Seguimiento:
    """
    Asienta una revisión y actualiza el ciclo de evaluación del riesgo.

    El score se captura en el momento de la revisión, de modo que la serie de
    seguimientos permita reconstruir la evolución del riesgo en el tiempo.
    """
    riesgo = riesgos.obtener(db, datos["riesgo_id"])

    if datos.get("tipo") and datos["tipo"] not in TIPOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Tipo de revisión no válido. Valores admitidos: {', '.join(TIPOS)}.",
        )

    ultimo = db.execute(
        select(Seguimiento)
        .where(Seguimiento.riesgo_id == riesgo.id)
        .order_by(Seguimiento.fecha.desc(), Seguimiento.id.desc())
    ).scalars().first()

    score_actual = riesgo.score_residual if riesgo.score_residual is not None else riesgo.score_inherente
    proxima = datos.get("proxima_revision") or sumar_meses(
        date.today(), riesgo.frecuencia_evaluacion_meses
    )
    if proxima < date.today():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de próxima revisión no puede ser anterior a hoy.",
        )

    seguimiento = Seguimiento(
        riesgo_id=riesgo.id,
        fecha=date.today(),
        tipo=datos.get("tipo", "Revisión periódica"),
        hallazgo=datos.get("hallazgo"),
        conclusion=datos.get("conclusion"),
        score_anterior=(
            ultimo.score_nuevo if ultimo and ultimo.score_nuevo is not None else score_actual
        ),
        score_nuevo=score_actual,
        requiere_accion=datos.get("requiere_accion", False),
        registrado_por=registrado_por,
        proxima_revision=proxima,
    )
    db.add(seguimiento)

    riesgo.fecha_ultima_evaluacion = date.today()
    riesgo.fecha_proxima_evaluacion = proxima
    if riesgo.estado == "Evaluado":
        riesgo.estado = "Monitoreado"
    db.add(riesgo)
    db.flush()
    return seguimiento


@router.post("", response_model=SeguimientoSalida, status_code=201, summary="Registrar una revisión")
def crear(
    datos: SeguimientoCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("seguimiento:registrar")),
) -> Any:
    seguimiento = registrar(
        db, datos.model_dump(exclude_none=True), datos.registrado_por or autor.nombre
    )
    riesgo = db.get(Riesgo, seguimiento.riesgo_id)

    if seguimiento.requiere_accion:
        from app.modules.notificaciones import service as notificaciones

        notificaciones.emitir(
            db,
            titulo=f"{riesgo.codigo}: revisión con acción requerida",
            mensaje=(
                f"La revisión del {seguimiento.fecha:%d/%m/%Y} sobre «{riesgo.nombre}» "
                f"concluyó que se requiere acción. Hallazgo: {seguimiento.hallazgo}"
            ),
            criticidad="Advertencia",
            entidad="riesgo",
            entidad_id=riesgo.id,
            correo=riesgo.correo_responsable,
            regla_codigo="seguimiento_accion",
        )

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="seguimiento", entidad_id=seguimiento.id,
        descripcion=(
            f"{seguimiento.tipo} de {riesgo.codigo}: score "
            f"{seguimiento.score_anterior} → {seguimiento.score_nuevo}. "
            f"Próxima revisión {seguimiento.proxima_revision:%d/%m/%Y}."
            + (" Requiere acción." if seguimiento.requiere_accion else "")
        ),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(seguimiento)
    return seguimiento


@router.get("", response_model=list[SeguimientoSalida], summary="Consultar revisiones")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("seguimiento:ver")),
    riesgo_id: int | None = None,
    tipo: str | None = None,
    solo_con_accion: bool = False,
    desde: date | None = None,
    limite: int = Query(200, ge=1, le=2000),
) -> Any:
    consulta = select(Seguimiento)
    if riesgo_id:
        consulta = consulta.where(Seguimiento.riesgo_id == riesgo_id)
    if tipo:
        consulta = consulta.where(Seguimiento.tipo == tipo)
    if solo_con_accion:
        consulta = consulta.where(Seguimiento.requiere_accion == True)
    if desde:
        consulta = consulta.where(Seguimiento.fecha >= desde)
    return db.execute(
        consulta.order_by(Seguimiento.fecha.desc(), Seguimiento.id.desc()).limit(limite)
    ).scalars().all()


@router.get("/riesgo/{riesgo_id}/evolucion", summary="Evolución de un riesgo en el tiempo")
def evolucion(
    riesgo_id: int, db: DbSession, _: Usuario = Depends(requiere("seguimiento:ver"))
) -> dict:
    """Serie de revisiones del riesgo, para mostrar si su exposición mejora o empeora."""
    riesgo = riesgos.obtener(db, riesgo_id)
    seguimientos = db.execute(
        select(Seguimiento)
        .where(Seguimiento.riesgo_id == riesgo_id)
        .order_by(Seguimiento.fecha, Seguimiento.id)
    ).scalars().all()

    serie = [
        {
            "fecha": s.fecha,
            "tipo": s.tipo,
            "score": s.score_nuevo,
            "variacion": (
                round(s.score_nuevo - s.score_anterior, 2)
                if s.score_nuevo is not None and s.score_anterior is not None else None
            ),
            "requiere_accion": s.requiere_accion,
        }
        for s in seguimientos
    ]

    variacion_total = None
    if len(serie) >= 2 and serie[0]["score"] is not None and serie[-1]["score"] is not None:
        variacion_total = round(serie[-1]["score"] - serie[0]["score"], 2)

    return {
        "riesgo": {
            "codigo": riesgo.codigo,
            "nombre": riesgo.nombre,
            "score_inherente": riesgo.score_inherente,
            "score_residual": riesgo.score_residual,
            "criticidad_residual": riesgo.criticidad_residual,
            "valoracion": riesgo.valoracion,
            "estado": riesgo.estado,
        },
        "revisiones": len(serie),
        "serie": serie,
        "variacion_total": variacion_total,
        "tendencia": (
            "Sin datos" if variacion_total is None
            else "Deteriora" if variacion_total > 0
            else "Mejora" if variacion_total < 0
            else "Estable"
        ),
        "ultima_revision": riesgo.fecha_ultima_evaluacion,
        "proxima_revision": riesgo.fecha_proxima_evaluacion,
        "revision_atrasada": bool(
            riesgo.fecha_proxima_evaluacion
            and riesgo.fecha_proxima_evaluacion < date.today()
        ),
    }


# ═════════════════════════════════════════════════════════════════════════════
# Agenda de pendientes
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/agenda", summary="Agenda de pendientes de gestión")
def agenda(
    db: DbSession,
    _: Usuario = Depends(requiere("seguimiento:ver")),
    dias: int = Query(30, ge=1, le=365, description="Ventana de anticipación"),
) -> dict:
    """
    Todo lo que requiere atención, reunido en una sola consulta.

    Es la vista de arranque del gestor de riesgos: qué venció, qué vence pronto y qué
    quedó a medio hacer, sin tener que recorrer cinco pantallas para averiguarlo.
    """
    from app.modules.kri import service as kri_svc

    hoy = date.today()
    limite = date.fromordinal(hoy.toordinal() + dias)

    riesgos_atrasados = db.execute(
        select(Riesgo).where(
            Riesgo.activo == True,
            Riesgo.estado != "Cerrado",
            Riesgo.fecha_proxima_evaluacion.is_not(None),
            Riesgo.fecha_proxima_evaluacion < hoy,
        ).order_by(Riesgo.fecha_proxima_evaluacion)
    ).scalars().unique().all()

    riesgos_proximos = db.execute(
        select(Riesgo).where(
            Riesgo.activo == True,
            Riesgo.estado != "Cerrado",
            Riesgo.fecha_proxima_evaluacion >= hoy,
            Riesgo.fecha_proxima_evaluacion <= limite,
        ).order_by(Riesgo.fecha_proxima_evaluacion)
    ).scalars().unique().all()

    controles_atrasados = db.execute(
        select(Control).where(
            Control.activo == True,
            Control.fecha_proxima_evaluacion.is_not(None),
            Control.fecha_proxima_evaluacion < hoy,
        ).order_by(Control.fecha_proxima_evaluacion)
    ).scalars().unique().all()

    controles_sin_evaluar = db.execute(
        select(func.count(Control.id)).where(
            Control.activo == True, Control.solidez.is_(None)
        )
    ).scalar_one()

    planes_vencidos = db.execute(
        select(PlanAccion).where(
            PlanAccion.fecha_cierre_real.is_(None),
            PlanAccion.fecha_compromiso < hoy,
            PlanAccion.estado.notin_(("Cerrado", "Cancelado")),
        ).order_by(PlanAccion.fecha_compromiso)
    ).scalars().all()

    planes_proximos = db.execute(
        select(PlanAccion).where(
            PlanAccion.estado.in_(("Pendiente", "En curso")),
            PlanAccion.fecha_compromiso >= hoy,
            PlanAccion.fecha_compromiso <= limite,
        ).order_by(PlanAccion.fecha_compromiso)
    ).scalars().all()

    eventos_sin_causa = db.execute(
        select(EventoRiesgo).where(
            EventoRiesgo.causa_raiz.is_(None), EventoRiesgo.estado != "Cerrado"
        ).order_by(EventoRiesgo.fecha_descubrimiento)
    ).scalars().all()

    tablero_kri = kri_svc.tablero(db)

    def resumir_riesgo(r: Riesgo) -> dict:
        return {
            "codigo": r.codigo,
            "nombre": r.nombre,
            "criticidad_residual": r.criticidad_residual,
            "responsable": r.responsable,
            "fecha": r.fecha_proxima_evaluacion,
            "dias": (r.fecha_proxima_evaluacion - hoy).days if r.fecha_proxima_evaluacion else None,
        }

    def resumir_plan(p: PlanAccion) -> dict:
        return {
            "codigo": p.codigo,
            "accion": p.accion[:100],
            "responsable": p.responsable,
            "fecha_compromiso": p.fecha_compromiso,
            "avance": p.avance,
            "dias": (p.fecha_compromiso - hoy).days,
            "replanteos": p.replanteos,
        }

    total = (
        len(riesgos_atrasados) + len(controles_atrasados) + len(planes_vencidos)
        + len(eventos_sin_causa) + len(tablero_kri["en_alerta"])
        + len(tablero_kri["mediciones_vencidas"])
    )

    return {
        "fecha": hoy,
        "ventana_dias": dias,
        "total_pendientes": total,
        "vencido": {
            "riesgos_por_reevaluar": [resumir_riesgo(r) for r in riesgos_atrasados],
            "controles_por_reevaluar": [
                {
                    "codigo": c.codigo,
                    "nombre": c.nombre,
                    "riesgo_id": c.riesgo_id,
                    "responsable": c.responsable,
                    "fecha": c.fecha_proxima_evaluacion,
                    "efectividad": c.efectividad,
                }
                for c in controles_atrasados
            ],
            "planes_vencidos": [resumir_plan(p) for p in planes_vencidos],
            "eventos_sin_causa_raiz": [
                {
                    "codigo": e.codigo,
                    "titulo": e.titulo,
                    "fecha_descubrimiento": e.fecha_descubrimiento,
                    "perdida_neta": e.perdida_neta,
                }
                for e in eventos_sin_causa
            ],
            "indicadores_sin_medir": tablero_kri["mediciones_vencidas"],
        },
        "proximo": {
            "riesgos_por_reevaluar": [resumir_riesgo(r) for r in riesgos_proximos],
            "planes_por_vencer": [resumir_plan(p) for p in planes_proximos],
        },
        "alertas": {
            "indicadores_en_alerta": tablero_kri["en_alerta"],
            "indicadores_deteriorando": tablero_kri["deteriorando"],
            "controles_sin_evaluar": controles_sin_evaluar,
        },
    }
