"""Rutas de la matriz de riesgos (/api/riesgos)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select

from app.core import metodologia
from app.core.deps import DbSession, requiere
from app.modules.catalogos import service as cfg
from app.domain.models import Riesgo, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.registros import service as registros
from app.modules.riesgos import service as svc
from app.modules.riesgos.schemas import (
    Aprobacion, Reevaluacion, RiesgoActualizar, RiesgoCrear, RiesgoDetalle, RiesgoSalida,
)

router = APIRouter(prefix="/api/riesgos", tags=["Riesgos"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Consulta de la matriz
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=list[RiesgoSalida], summary="Consultar la matriz de riesgos")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("riesgo:ver")),
    tipo: str | None = Query(None, description="SI, CN o RO"),
    proceso_id: int | None = None,
    area_id: int | None = None,
    criticidad: str | None = Query(None, description="Bajo, Moderado, Alto o Muy alto"),
    valoracion: str | None = Query(None, description="Aceptable, Sujeto a monitoreo o Inaceptable"),
    estado: str | None = None,
    factor_ro: str | None = None,
    responsable: str | None = None,
    texto: str | None = Query(None, description="Busca en código, nombre, causa y consecuencia"),
    solo_sin_controles: bool = False,
    solo_vencidos: bool = Query(False, description="Riesgos con reevaluación atrasada"),
    incluir_inactivos: bool = False,
    limite: int = Query(500, ge=1, le=5000),
) -> Any:
    consulta = svc.consulta_base(
        tipo=tipo, proceso_id=proceso_id, area_id=area_id, criticidad=criticidad,
        valoracion=valoracion, estado=estado, factor_ro=factor_ro, responsable=responsable,
        texto=texto, solo_activos=not incluir_inactivos,
        solo_sin_controles=solo_sin_controles, solo_vencidos=solo_vencidos,
    ).limit(limite)
    return db.execute(consulta).scalars().unique().all()


@router.get("/resumen", summary="Perfil de riesgo de la entidad")
def resumen(db: DbSession, _: Usuario = Depends(requiere("riesgo:ver"))) -> dict:
    """Conteos por tipo, criticidad y valoración, más los pendientes de atención."""
    activos = Riesgo.activo == True

    def contar(columna) -> dict[str, int]:
        filas = db.execute(
            select(columna, func.count(Riesgo.id)).where(activos).group_by(columna)
        ).all()
        return {(clave or "Sin definir"): total for clave, total in filas}

    total = db.execute(select(func.count(Riesgo.id)).where(activos)).scalar_one()
    sin_controles = db.execute(
        select(func.count(Riesgo.id)).where(activos, Riesgo.solidez_controles.is_(None))
    ).scalar_one()
    reevaluacion_vencida = db.execute(
        select(func.count(Riesgo.id)).where(
            activos,
            Riesgo.fecha_proxima_evaluacion.is_not(None),
            Riesgo.fecha_proxima_evaluacion < date.today(),
        )
    ).scalar_one()
    exposicion = db.execute(
        select(
            func.sum(Riesgo.exposicion_inherente), func.sum(Riesgo.exposicion_residual)
        ).where(activos)
    ).one()

    return {
        "total": total,
        "por_tipo": contar(Riesgo.tipo),
        "por_criticidad_inherente": contar(Riesgo.criticidad_inherente),
        "por_criticidad_residual": contar(Riesgo.criticidad_residual),
        "por_valoracion": contar(Riesgo.valoracion),
        "por_estado": contar(Riesgo.estado),
        "por_factor_ro": contar(Riesgo.factor_ro),
        "pendientes": {
            "sin_controles_evaluados": sin_controles,
            "reevaluacion_vencida": reevaluacion_vencida,
        },
        "exposicion_soles": {
            "inherente": round(exposicion[0] or 0, 2),
            "residual": round(exposicion[1] or 0, 2),
        },
    }


@router.get("/mapa-calor", summary="Mapa de calor de probabilidad por impacto")
def mapa_calor(
    db: DbSession,
    _: Usuario = Depends(requiere("riesgo:ver")),
    tipo: str | None = None,
    residual: bool = Query(False, description="Ubicar por valoración residual en vez de inherente"),
) -> dict:
    """
    Devuelve la cuadrícula 5×5 con los riesgos ubicados en cada celda.

    Con `residual=true` la probabilidad se toma del cálculo posterior a controles, que es
    la vista útil para decidir dónde reforzar el tratamiento.
    """
    consulta = select(Riesgo).where(Riesgo.activo == True)
    if tipo:
        consulta = consulta.where(Riesgo.tipo == tipo.upper())
    riesgos = db.execute(consulta).scalars().unique().all()

    celdas: dict[str, dict] = {}
    for r in riesgos:
        nivel_p = r.nivel_probabilidad
        if residual and r.probabilidad_residual is not None:
            # Se ubica en el nivel cuyo factor es el más próximo por debajo del residual
            nivel_p = max(
                (n.nivel for n in metodologia.ESCALA_PROBABILIDAD
                 if n.factor <= r.probabilidad_residual),
                default=1,
            )
        clave = f"{nivel_p}-{r.nivel_impacto}"
        celda = celdas.setdefault(
            clave,
            {
                "probabilidad": nivel_p,
                "impacto": r.nivel_impacto,
                "etiqueta_probabilidad": metodologia.etiqueta_probabilidad(nivel_p),
                "etiqueta_impacto": metodologia.etiqueta_impacto(r.nivel_impacto),
                "score": metodologia.factor_probabilidad(nivel_p)
                * metodologia.factor_impacto(r.nivel_impacto),
                "total": 0,
                "riesgos": [],
            },
        )
        celda["total"] += 1
        celda["riesgos"].append({"codigo": r.codigo, "nombre": r.nombre, "tipo": r.tipo})

    for celda in celdas.values():
        celda["criticidad"] = metodologia.criticidad(celda["score"], None)

    return {
        "base": "residual" if residual else "inherente",
        "total_ubicados": len(riesgos),
        "celdas": sorted(
            celdas.values(), key=lambda c: (-c["probabilidad"], -c["impacto"])
        ),
    }


def _con_sugerencia(db, riesgo: Riesgo) -> Riesgo:
    """
    Adjunta el impacto que sugiere el inventario de activos.

    Solo aplica a las categorías de perfil de información, donde el impacto se ancla en el
    activo afectado y no en un importe.
    """
    riesgo.impacto_por_activo = svc.impacto_sugerido(riesgo, cfg.tipos_riesgo(db))
    return riesgo


@router.get("/codigo/{codigo}", response_model=RiesgoDetalle, summary="Consultar riesgo por código")
def obtener_por_codigo(
    codigo: str, db: DbSession, _: Usuario = Depends(requiere("riesgo:ver"))
) -> Any:
    return _con_sugerencia(db, svc.por_codigo(db, codigo))


@router.get("/{riesgo_id}", response_model=RiesgoDetalle, summary="Consultar un riesgo")
def obtener(riesgo_id: int, db: DbSession, _: Usuario = Depends(requiere("riesgo:ver"))) -> Any:
    return _con_sugerencia(db, svc.obtener(db, riesgo_id))


# ═════════════════════════════════════════════════════════════════════════════
# Alta y modificación
# ═════════════════════════════════════════════════════════════════════════════


@router.post("", response_model=RiesgoDetalle, status_code=201, summary="Registrar un riesgo")
def crear(
    datos: RiesgoCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("riesgo:crear")),
) -> Any:
    riesgo = svc.crear(db, datos.model_dump(exclude_none=True))
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="riesgo", entidad_id=riesgo.id,
        descripcion=(
            f"Se registró el riesgo {riesgo.codigo} — {riesgo.nombre}. "
            f"Inherente {riesgo.score_inherente} ({riesgo.criticidad_inherente})."
        ),
        despues=auditoria.instantanea(riesgo), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(riesgo)
    return riesgo


@router.patch("/{riesgo_id}", response_model=RiesgoDetalle, summary="Modificar un riesgo")
def actualizar(
    riesgo_id: int,
    datos: RiesgoActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("riesgo:editar")),
) -> Any:
    riesgo = svc.obtener(db, riesgo_id)
    antes = auditoria.instantanea(riesgo)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")
    svc.actualizar(db, riesgo, cambios)
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="riesgo", objeto=riesgo, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(riesgo)
    return riesgo


@router.post("/{riesgo_id}/reevaluar", response_model=RiesgoDetalle, summary="Reevaluar un riesgo")
def reevaluar(
    riesgo_id: int,
    datos: Reevaluacion,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("riesgo:editar")),
) -> Any:
    """
    Reevaluación formal: exige justificar el cambio y deja constancia del score anterior.

    Es la vía correcta para modificar probabilidad e impacto, porque asienta en la pista
    de auditoría el sustento del cambio, requisito habitual en una revisión de auditoría.
    """
    riesgo = svc.obtener(db, riesgo_id)
    antes = auditoria.instantanea(riesgo)
    score_anterior = riesgo.score_residual or riesgo.score_inherente

    svc.actualizar(
        db,
        riesgo,
        {
            "nivel_probabilidad": datos.nivel_probabilidad,
            "nivel_impacto": datos.nivel_impacto,
            **({"impacto_soles": datos.impacto_soles} if datos.impacto_soles is not None else {}),
            # La memoria de cálculo acompaña al importe. Si el monto cambia y el sustento se
            # queda, explicaría una cifra que ya no está.
            **({"sustento_impacto": datos.sustento_impacto}
               if datos.sustento_impacto is not None else {}),
        },
    )
    score_nuevo = riesgo.score_residual or riesgo.score_inherente
    direccion = "aumentó" if (score_nuevo or 0) > (score_anterior or 0) else "disminuyó"

    auditoria.registrar(
        db, usuario=autor, accion="evaluar", entidad="riesgo", entidad_id=riesgo.id,
        descripcion=(
            f"Reevaluación de {riesgo.codigo}: el score {direccion} de {score_anterior} "
            f"a {score_nuevo} ({riesgo.criticidad_residual}). Sustento: {datos.justificacion}"
        ),
        antes=antes, despues=auditoria.instantanea(riesgo),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(riesgo)
    return riesgo


@router.post("/{riesgo_id}/aprobar", response_model=RiesgoDetalle, summary="Aprobar la valoración")
def aprobar(
    riesgo_id: int,
    datos: Aprobacion,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("riesgo:aprobar")),
) -> Any:
    riesgo = svc.obtener(db, riesgo_id)
    if riesgo.score_residual is None and riesgo.solidez_controles is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No se puede aprobar un riesgo sin controles evaluados: falta el riesgo residual.",
        )
    riesgo.aprobado_por = datos.aprobado_por
    riesgo.fecha_aprobacion = date.today()
    if datos.observaciones:
        riesgo.observaciones = datos.observaciones
    db.add(riesgo)
    auditoria.registrar(
        db, usuario=autor, accion="aprobar", entidad="riesgo", entidad_id=riesgo.id,
        descripcion=(
            f"Se aprobó la valoración de {riesgo.codigo} "
            f"({riesgo.criticidad_residual}, {riesgo.valoracion})."
        ),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(riesgo)
    return riesgo


@router.post("/{riesgo_id}/cerrar", response_model=RiesgoDetalle, summary="Cerrar un riesgo")
def cerrar(
    riesgo_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("riesgo:editar")),
    forzar: bool = Query(False, description="Cerrar a pesar de los impedimentos detectados"),
) -> Any:
    riesgo = svc.obtener(db, riesgo_id)
    impedimentos = svc.puede_cerrarse(db, riesgo)
    if impedimentos and not forzar:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"El riesgo {riesgo.codigo} no está en condiciones de cerrarse.",
                "detalles": impedimentos,
                "sugerencia": "Resuelve los puntos indicados, o usa forzar=true dejando constancia.",
            },
        )
    riesgo.estado = "Cerrado"
    db.add(riesgo)
    auditoria.registrar(
        db, usuario=autor, accion="cerrar", entidad="riesgo", entidad_id=riesgo.id,
        descripcion=(
            f"Se cerró {riesgo.codigo}."
            + (f" Cierre forzado con impedimentos: {'; '.join(impedimentos)}" if impedimentos else "")
        ),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(riesgo)
    return riesgo


@router.delete("/{riesgo_id}", summary="Eliminar un riesgo creado por error")
def eliminar_registro(
    riesgo_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("registro:eliminar")),
) -> dict:
    """
    Borra el riesgo y libera su código. Reservado a administración.

    Delega en el servicio compartido de registros, para que exista **una** forma de retirar
    algo y no dos con comportamientos distintos. Antes esta ruta hacía una baja lógica sin
    pedir sustento, lo que dejaba el código ocupado y la decisión sin explicación.

    Para apartar un riesgo de la gestión conservando su historia, la operación es
    `POST /api/registros/riesgo/{id}/desestimar`, que exige motivo y aprobación.
    """
    objeto = registros.obtener(db, "riesgo", riesgo_id)
    retrato = registros.eliminar(db, "riesgo", objeto)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="riesgo", entidad_id=riesgo_id,
        descripcion=(
            f"Se eliminó definitivamente el riesgo {retrato['codigo']} — "
            f"{retrato['resumen']}. El código queda disponible para volver a usarse."
        ),
        antes=retrato, origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": f"Se eliminó {retrato['codigo']}. Su código vuelve a estar disponible.",
        "codigo_liberado": retrato["codigo"],
    }
