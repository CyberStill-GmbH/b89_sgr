"""Rutas de tareas (/api/tareas)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.deps import DbSession, requiere
from app.domain.models import Usuario
from app.modules.auditoria import service as auditoria
from app.modules.tareas import service as svc

router = APIRouter(prefix="/api/tareas", tags=["Tareas"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


class TareaCrear(BaseModel):
    titulo: str = Field(min_length=4, max_length=500)
    descripcion: str | None = None
    # Uno de los dos, nunca ambos. Lo verifica el servicio, que puede explicar por qué.
    plan_id: int | None = None
    proyecto_id: int | None = None
    responsable: str | None = Field(default=None, max_length=300)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    fecha_limite: date | None = None
    estado: str = "Pendiente"
    requiere_evidencia: bool = False


class TareaActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titulo: str | None = Field(default=None, min_length=4, max_length=500)
    descripcion: str | None = None
    responsable: str | None = Field(default=None, max_length=300)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    fecha_limite: date | None = None
    estado: str | None = None
    requiere_evidencia: bool | None = None
    orden: int | None = None


def _con_padre(tarea) -> dict:
    """La tarea con su procedencia resuelta, para verla fuera de su padre."""
    datos = TareaSalida.model_validate(tarea).model_dump()
    if tarea.plan is not None:
        datos["padre_codigo"] = tarea.plan.codigo
        datos["padre_tipo"] = "Plan de acción"
        datos["proyecto_codigo"] = (
            tarea.plan.proyecto.codigo if tarea.plan.proyecto else None
        )
    elif tarea.proyecto is not None:
        datos["padre_codigo"] = tarea.proyecto.codigo
        datos["padre_tipo"] = "Proyecto"
        datos["proyecto_codigo"] = tarea.proyecto.codigo
    return datos


class TareaSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    titulo: str
    descripcion: str | None = None
    plan_id: int | None = None
    proyecto_id: int | None = None
    responsable_nombre: str | None = None
    responsable_id: int | None = None
    fecha_limite: date | None = None
    estado: str
    fecha_hecha: date | None = None
    orden: int
    requiere_evidencia: bool
    vencida: bool
    # De quién cuelga, resuelto. En la pantalla del módulo la tarea se ve fuera de su padre,
    # y sin esto no se sabe a qué pertenece: el identificador numérico no le dice nada a nadie.
    padre_codigo: str | None = None
    padre_tipo: str | None = None
    proyecto_codigo: str | None = None
    # Si es la ocurrencia de una tarea repetitiva, de qué periodo. Es lo que permite ver «la
    # revisión de marzo» y «la de abril» como dos cosas distintas en la misma lista.
    periodica_id: int | None = None
    periodo: str | None = None


@router.get("", response_model=list[TareaSalida], summary="Listar tareas")
def listar(
    db: DbSession,
    usuario: Usuario = Depends(requiere("tarea:ver")),
    plan_id: int | None = None,
    proyecto_id: int | None = None,
    estado: str | None = None,
    responsable_id: int | None = None,
    mias: bool = False,
    solo_vencidas: bool = False,
    solo_abiertas: bool = False,
    texto: str | None = None,
    limite: int = Query(default=200, ge=1, le=1000),
) -> Any:
    """
    Sin filtros devuelve todas las tareas: es lo que necesita la pantalla del módulo.

    Antes exigía plan o proyecto, con lo que las tareas sólo podían verse entrando a su padre.
    Eso las dejaba invisibles para quien sólo tiene tareas a su cargo y no gestiona ni planes
    ni proyectos, que es justamente a quien más le sirven.
    """
    from sqlalchemy import or_, select

    from app.domain.models import Tarea

    consulta = select(Tarea)
    if plan_id:
        consulta = consulta.where(Tarea.plan_id == plan_id)
    if proyecto_id:
        consulta = consulta.where(Tarea.proyecto_id == proyecto_id)
    if estado:
        consulta = consulta.where(Tarea.estado == estado)
    if mias:
        consulta = consulta.where(Tarea.responsable_id == usuario.id)
    elif responsable_id:
        consulta = consulta.where(Tarea.responsable_id == responsable_id)
    if solo_abiertas or solo_vencidas:
        consulta = consulta.where(Tarea.estado.notin_(("Hecha", "Cancelada")))
    if solo_vencidas:
        consulta = consulta.where(
            Tarea.fecha_limite.is_not(None), Tarea.fecha_limite < date.today()
        )
    if texto:
        patron = f"%{texto.strip()}%"
        consulta = consulta.where(
            or_(Tarea.titulo.ilike(patron), Tarea.descripcion.ilike(patron))
        )
    # Lo que vence antes, arriba; lo que no tiene fecha, al final. Ordenar por el campo
    # «orden» sólo tiene sentido dentro de un padre: en la lista general no significa nada.
    filas = list(db.execute(consulta.limit(limite)).scalars().all())
    if plan_id or proyecto_id:
        return [_con_padre(t) for t in sorted(filas, key=lambda t: t.orden)]
    return [
        _con_padre(t)
        for t in sorted(filas, key=lambda t: (t.fecha_limite is None,
                                             t.fecha_limite or date.max))
    ]


@router.get("/resumen", summary="Estado de las tareas, para el tablero")
def resumen(db: DbSession, usuario: Usuario = Depends(requiere("tarea:ver"))) -> dict:
    from sqlalchemy import select

    from app.domain.models import Tarea

    todas = list(db.execute(select(Tarea)).scalars().all())
    abiertas = [t for t in todas if t.estado not in ("Hecha", "Cancelada")]
    return {
        "total": len(todas),
        "abiertas": len(abiertas),
        "vencidas": sum(1 for t in abiertas if t.vencida),
        "mias": sum(1 for t in abiertas if t.responsable_id == usuario.id),
        "sin_responsable": sum(1 for t in abiertas if not t.responsable_id),
        "con_evidencia": sum(1 for t in abiertas if t.requiere_evidencia),
        "por_estado": {
            e: sum(1 for t in todas if t.estado == e)
            for e in ("Pendiente", "En curso", "Hecha", "Cancelada")
        },
    }


@router.post("", response_model=TareaSalida, status_code=201, summary="Registrar una tarea")
def crear(
    datos: TareaCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("tarea:crear")),
) -> Any:
    tarea = svc.crear(db, datos.model_dump(exclude_none=True))
    padre = (
        f"del plan {tarea.plan.codigo}" if tarea.plan
        else f"del proyecto {tarea.proyecto.codigo}"
    )
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="tarea", entidad_id=tarea.id,
        descripcion=(
            f"Se registró la tarea «{tarea.titulo[:80]}» {padre}."
            + (" Exige evidencia para darse por hecha." if tarea.requiere_evidencia else "")
        ),
        despues=auditoria.instantanea(tarea), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(tarea)
    return _con_padre(tarea)


@router.patch("/{tarea_id}", response_model=TareaSalida, summary="Modificar una tarea")
def actualizar(
    tarea_id: int,
    datos: TareaActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("tarea:editar")),
) -> Any:
    tarea = svc.obtener(db, tarea_id)
    antes = auditoria.instantanea(tarea)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")

    estado_previo = tarea.estado
    svc.actualizar(db, tarea_id, cambios)
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="tarea", objeto=tarea, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    # El avance del plan se mueve solo al marcar una tarea, y ese movimiento es lo que ve el
    # Comité. Sin este asiento, el porcentaje cambiaría sin que nada explique por qué.
    if tarea.plan is not None and tarea.estado != estado_previo:
        auditoria.registrar(
            db, usuario=autor, accion="actualizar", entidad="plan_accion",
            entidad_id=tarea.plan.id,
            descripcion=(
                f"La tarea «{tarea.titulo[:60]}» pasó a «{tarea.estado}». "
                f"El avance de {tarea.plan.codigo} quedó en {tarea.plan.avance:g} %."
            ),
            origen_ip=_ip(request), confirmar=False,
        )
    db.commit()
    db.refresh(tarea)
    return _con_padre(tarea)


@router.delete("/{tarea_id}", status_code=204, summary="Eliminar una tarea")
def eliminar(
    tarea_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("tarea:editar")),
) -> None:
    tarea = svc.obtener(db, tarea_id)
    titulo, retrato = tarea.titulo, auditoria.instantanea(tarea)
    plan = svc.eliminar(db, tarea_id)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="tarea", entidad_id=tarea_id,
        descripcion=(
            f"Se eliminó la tarea «{titulo[:80]}»."
            + (f" El avance de {plan.codigo} quedó en {plan.avance:g} %." if plan else "")
        ),
        antes=retrato, origen_ip=_ip(request), confirmar=False,
    )
    db.commit()


# ═════════════════════════════════════════════════════════════════════════════
# Tareas periódicas
# ═════════════════════════════════════════════════════════════════════════════


class PeriodicaCrear(BaseModel):
    titulo: str = Field(min_length=4, max_length=500)
    descripcion: str | None = None
    plan_id: int | None = None
    proyecto_id: int | None = None
    frecuencia: str = "Mensual"
    responsable: str | None = Field(default=None, max_length=300)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    requiere_evidencia: bool = False
    desde: date
    # Sin fecha de fin la definición generaría ocurrencias para siempre, y eso es un control
    # disfrazado de tarea. Se pide, aunque se pueda dejar vacía a conciencia.
    hasta: date | None = None
    dias_de_plazo: int = Field(default=10, ge=0, le=365)


class PeriodicaActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titulo: str | None = Field(default=None, min_length=4, max_length=500)
    descripcion: str | None = None
    frecuencia: str | None = None
    responsable: str | None = Field(default=None, max_length=300)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    requiere_evidencia: bool | None = None
    hasta: date | None = None
    activa: bool | None = None
    dias_de_plazo: int | None = Field(default=None, ge=0, le=365)


class PeriodicaSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    titulo: str
    descripcion: str | None = None
    plan_id: int | None = None
    proyecto_id: int | None = None
    frecuencia: str
    responsable_nombre: str | None = None
    responsable_id: int | None = None
    requiere_evidencia: bool
    desde: date
    hasta: date | None = None
    activa: bool
    dias_de_plazo: int
    ciclos_hechos: int = 0
    ciclos_abiertos: int = 0


def _con_cumplimiento(d) -> dict:
    datos = PeriodicaSalida.model_validate(d).model_dump()
    datos["ciclos_hechos"], datos["ciclos_abiertos"] = d.cumplimiento
    return datos


@router.get("/periodicas", summary="Definiciones de tareas repetitivas")
def listar_periodicas(
    db: DbSession,
    _: Usuario = Depends(requiere("tarea:ver")),
    plan_id: int | None = None,
    proyecto_id: int | None = None,
) -> Any:
    from sqlalchemy import select

    from app.domain.models import TareaPeriodica

    consulta = select(TareaPeriodica)
    if plan_id:
        consulta = consulta.where(TareaPeriodica.plan_id == plan_id)
    if proyecto_id:
        consulta = consulta.where(TareaPeriodica.proyecto_id == proyecto_id)
    return [_con_cumplimiento(d)
            for d in db.execute(consulta.order_by(TareaPeriodica.id)).scalars().all()]


@router.post("/periodicas", status_code=201, summary="Definir una tarea repetitiva")
def crear_periodica(
    datos: PeriodicaCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("tarea:crear")),
) -> Any:
    definicion = svc.crear_periodica(db, datos.model_dump(exclude_none=True))
    creadas = svc.generar_ocurrencias(db, definicion)
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="tarea_periodica",
        entidad_id=definicion.id,
        descripcion=(
            f"Se definió la tarea {definicion.frecuencia.lower()} «{definicion.titulo[:70]}». "
            f"Se generaron {len(creadas)} ocurrencia(s) de los periodos ya abiertos."
        ),
        despues=auditoria.instantanea(definicion), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(definicion)
    return _con_cumplimiento(definicion)


@router.patch("/periodicas/{definicion_id}", summary="Modificar una tarea repetitiva")
def actualizar_periodica(
    definicion_id: int,
    datos: PeriodicaActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("tarea:editar")),
) -> Any:
    definicion = svc.obtener_periodica(db, definicion_id)
    antes = auditoria.instantanea(definicion)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")
    svc.actualizar_periodica(db, definicion_id, cambios)
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="tarea_periodica", objeto=definicion, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(definicion)
    return _con_cumplimiento(definicion)


@router.post("/periodicas/generar", summary="Generar las ocurrencias que falten")
def generar(
    db: DbSession, _: Usuario = Depends(requiere("tarea:editar"))
) -> dict:
    """
    Se puede llamar a mano, pero no hace falta: el vigilante periódico lo hace solo y la
    pantalla también al abrirse. Es idempotente, así que llamarlo de más no duplica nada.
    """
    creadas = svc.generar_ocurrencias(db)
    db.commit()
    return {"creadas": len(creadas), "periodos": [t.periodo for t in creadas]}
