"""Rutas de planes de acción (/api/planes)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select

from app.core.deps import DbSession, requiere
from app.domain.models import AvancePlan, PlanAccion, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.registros import service as registros
from app.modules.planes import service as svc

router = APIRouter(prefix="/api/planes", tags=["Planes de acción"])

# Los planes cuelgan del control cuya debilidad corrigen, así que su ruta natural está
# anidada en él. Es el mismo patrón con que los controles cuelgan de su riesgo.
anidado = APIRouter(
    prefix="/api/controles/{control_id}/planes", tags=["Planes de acción"]
)


# ═════════════════════════════════════════════════════════════════════════════
# Esquemas
# ═════════════════════════════════════════════════════════════════════════════


class PlanCrear(BaseModel):
    accion: str = Field(min_length=10, description="Qué se va a hacer, en términos verificables")
    codigo: str | None = Field(default=None, max_length=24)
    origen: str | None = Field(
        default=None, max_length=60,
        description="Si se omite, se deriva del vínculo: «Debilidad de control» o "
                    "«Evaluación de riesgos»",
    )
    control_id: int | None = Field(
        default=None,
        description="Control cuya debilidad corrige el plan. Es el vínculo habitual; "
                    "el riesgo se deriva de él.",
    )
    riesgo_id: int | None = Field(
        default=None,
        description="Solo si la acción consiste en crear un control que todavía no existe.",
    )
    evento_id: int | None = Field(
        default=None,
        description="Evento de pérdida del que nace el plan, tras el análisis de causa raíz.",
    )
    kri_id: int | None = Field(
        default=None,
        description="Indicador que se puso en alerta y originó el plan.",
    )
    # Eje APARTE de los cuatro de arriba. Aquéllos dicen qué trata el plan; éste, bajo qué
    # iniciativa se ejecuta. Señalar un proyecto NO exime de declarar qué trata el plan.
    proyecto_id: int | None = Field(
        default=None,
        description="Proyecto bajo el que se ejecuta el plan, si pertenece a uno.",
    )
    prioridad: str | None = Field(default=None, description="Baja, Media, Alta o Crítica")
    responsable: str | None = Field(default=None, max_length=160)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    fecha_inicio: date | None = None
    fecha_compromiso: date


class PlanActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accion: str | None = Field(default=None, min_length=10)
    origen: str | None = None
    # Un plan puede pasar a un proyecto, o salir de él, sin perder qué trata: son ejes
    # independientes. Mandar null lo saca de la cartera del proyecto.
    proyecto_id: int | None = None
    prioridad: str | None = None
    responsable: str | None = None
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    fecha_inicio: date | None = None
    fecha_compromiso: date | None = None


class AvanceEntrada(BaseModel):
    avance: float = Field(ge=0, le=100, description="Porcentaje acumulado, no incremental")
    comentario: str | None = Field(default=None, description="Qué se hizo en este periodo")
    registrado_por: str | None = Field(default=None, max_length=160)
    nueva_fecha_compromiso: date | None = Field(
        default=None, description="Solo si se reprograma; cuenta como replanteo"
    )


class CierreEntrada(BaseModel):
    validado_por: str = Field(min_length=3, max_length=160)
    conclusion: str = Field(min_length=10, description="Resultado verificado de la acción")


class CancelacionEntrada(BaseModel):
    motivo: str = Field(min_length=10)


class AvanceSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    fecha: date
    avance_anterior: float
    avance_nuevo: float
    comentario: str | None = None
    registrado_por: str | None = None
    fecha_compromiso_anterior: date | None = None
    fecha_compromiso_nueva: date | None = None


class PlanSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    accion: str
    origen: str
    riesgo_id: int | None = None
    control_id: int | None = None
    # Sin esto, la pantalla no puede decir de dónde nació el plan, y la trazabilidad con el
    # evento —lo que pregunta una revisión tras una pérdida— existe en la base y no se ve.
    evento_id: int | None = None
    kri_id: int | None = None
    proyecto_id: int | None = None
    prioridad: str
    responsable: str | None = None
    correo_responsable: str | None = None
    responsable_id: int | None = None
    # Nombre y correo ya resueltos: la pantalla no tiene que saber si vienen de una cuenta
    # vinculada o de un texto escrito a mano.
    responsable_nombre: str | None = None
    responsable_correo: str | None = None
    fecha_inicio: date | None = None
    fecha_compromiso: date
    fecha_cierre_real: date | None = None
    avance: float
    estado: str
    replanteos: int
    validado_por: str | None = None
    fecha_validacion: date | None = None
    conclusion: str | None = None
    dias_restantes: int | None = None
    vencido: bool = False

    # Contexto del vínculo, para no obligar a la interfaz a pedir cada control aparte
    control_codigo: str | None = None
    control_nombre: str | None = None
    riesgo_codigo: str | None = None
    riesgo_nombre: str | None = None


class PlanDetalle(PlanSalida):
    avances: list[AvanceSalida] = []


def _con_contexto(planes: list[PlanAccion]) -> list[PlanAccion]:
    """
    Adjunta a cada plan el código del control y del riesgo a los que pertenece.

    Se resuelve acá y no en la interfaz para que un listado de planes no obligue a pedir
    un control por fila, que es el problema clásico de las consultas en cascada.
    """
    for plan in planes:
        control = plan.control
        plan.control_codigo = control.codigo if control else None
        plan.control_nombre = control.nombre if control else None
        riesgo = plan.riesgo
        plan.riesgo_codigo = riesgo.codigo if riesgo else None
        plan.riesgo_nombre = riesgo.nombre if riesgo else None
    return planes


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Consulta
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=list[PlanSalida], summary="Listar planes de acción")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("plan:ver")),
    riesgo_id: int | None = None,
    estado: str | None = None,
    prioridad: str | None = None,
    responsable: str | None = None,
    solo_abiertos: bool = False,
    solo_vencidos: bool = False,
    vencen_en_dias: int | None = Query(None, ge=1, le=365),
) -> Any:
    consulta = select(PlanAccion)
    if riesgo_id:
        consulta = consulta.where(PlanAccion.riesgo_id == riesgo_id)
    if estado:
        consulta = consulta.where(PlanAccion.estado == estado)
    if prioridad:
        consulta = consulta.where(PlanAccion.prioridad == prioridad)
    if responsable:
        consulta = consulta.where(PlanAccion.responsable.ilike(f"%{responsable}%"))
    if solo_abiertos:
        consulta = consulta.where(PlanAccion.estado.in_(svc.ABIERTOS))
    if solo_vencidos:
        consulta = consulta.where(
            PlanAccion.fecha_cierre_real.is_(None), PlanAccion.fecha_compromiso < date.today()
        )
    if vencen_en_dias:
        limite = date.fromordinal(date.today().toordinal() + vencen_en_dias)
        consulta = consulta.where(
            PlanAccion.estado.in_(("Pendiente", "En curso")),
            PlanAccion.fecha_compromiso >= date.today(),
            PlanAccion.fecha_compromiso <= limite,
        )
    planes = db.execute(
        consulta.order_by(PlanAccion.fecha_compromiso)
    ).scalars().unique().all()
    return _con_contexto(list(planes))


@router.get("/resumen", summary="Estado del portafolio de planes")
def resumen(db: DbSession, _: Usuario = Depends(requiere("plan:ver"))) -> dict:
    def contar(columna) -> dict[str, int]:
        filas = db.execute(
            select(columna, func.count(PlanAccion.id)).group_by(columna)
        ).all()
        return {(clave or "Sin definir"): total for clave, total in filas}

    abiertos = db.execute(
        select(func.count(PlanAccion.id)).where(PlanAccion.estado.in_(svc.ABIERTOS))
    ).scalar_one()
    vencidos = db.execute(
        select(func.count(PlanAccion.id)).where(
            PlanAccion.fecha_cierre_real.is_(None), PlanAccion.fecha_compromiso < date.today()
        )
    ).scalar_one()
    avance_medio = db.execute(
        select(func.avg(PlanAccion.avance)).where(PlanAccion.estado.in_(svc.ABIERTOS))
    ).scalar_one()
    reprogramados = db.execute(
        select(func.count(PlanAccion.id)).where(PlanAccion.replanteos > 0)
    ).scalar_one()

    return {
        "total": db.execute(select(func.count(PlanAccion.id))).scalar_one(),
        "abiertos": abiertos,
        "vencidos": vencidos,
        "reprogramados": reprogramados,
        "avance_medio_abiertos": round(avance_medio or 0, 1),
        "por_estado": contar(PlanAccion.estado),
        "por_prioridad": contar(PlanAccion.prioridad),
        "por_origen": contar(PlanAccion.origen),
        # Se incluyen los identificadores para que el tablero pueda llevar al detalle: sin
        # ellos, la fila muestra un plan que apremia y no hay forma de abrirlo.
        "por_vencer": [
            {
                "id": p.id,
                "riesgo_id": p.riesgo_id,
                "control_id": p.control_id,
                "codigo": p.codigo,
                "accion": p.accion[:80],
                "responsable": p.responsable,
                "fecha_compromiso": p.fecha_compromiso,
                "dias_restantes": p.dias_restantes,
                "avance": p.avance,
            }
            for p in svc.por_vencer(db)
        ],
    }


# Se declara antes de las rutas con parámetro: FastAPI resuelve en orden de declaración,
# y sin esto «/mapa-calor» encajaría como el identificador de un registro.
# ═════════════════════════════════════════════════════════════════════════════
# Mapa de calor de planes
# ═════════════════════════════════════════════════════════════════════════════


# Franjas de holgura, de la más apremiante a la más cómoda
FRANJAS_PLAZO = (
    (1, "Vencido +30 d", None, -30),
    (2, "Vencido", -30, 0),
    (3, "Vence ≤ 15 d", 0, 15),
    (4, "Vence ≤ 60 d", 15, 60),
    (5, "Más de 60 d", 60, None),
)

ORDEN_CRITICIDAD = ("Bajo", "Moderado", "Alto", "Muy alto", "Sin evaluar")


def _franja(dias: int | None) -> int:
    if dias is None:
        return 5
    for indice, _, desde, hasta in FRANJAS_PLAZO:
        if (desde is None or dias > desde) and (hasta is None or dias <= hasta):
            return indice
    return 5


@router.get("/mapa-calor", summary="Mapa de calor de planes de acción")
def mapa_calor(
    db: DbSession,
    _: Usuario = Depends(requiere("plan:ver")),
) -> dict:
    """
    Cruza la criticidad del riesgo que trata cada plan con la holgura que le queda.

    Es la vista que ordena el trabajo: un plan vencido sobre un riesgo muy alto y otro
    vencido sobre un riesgo bajo aparecen iguales en un listado por fecha, y no lo son.
    """
    svc.refrescar_vencidos(db)
    planes = db.execute(
        select(PlanAccion)
        .where(PlanAccion.estado.notin_(("Cerrado", "Cancelado")))
        .order_by(PlanAccion.codigo)
    ).scalars().unique().all()

    celdas: dict[str, dict] = {}
    for plan in planes:
        criticidad = "Sin evaluar"
        if plan.riesgo is not None:
            criticidad = (
                plan.riesgo.criticidad_residual
                or plan.riesgo.criticidad_inherente
                or "Sin evaluar"
            )
        columna = ORDEN_CRITICIDAD.index(criticidad) + 1 if criticidad in ORDEN_CRITICIDAD else 5
        fila = _franja(plan.dias_restantes)
        clave = f"{fila}-{columna}"
        celda = celdas.setdefault(clave, {
            "plazo": fila, "criticidad": columna, "planes": [],
        })
        celda["planes"].append({
            "id": plan.id,
            "codigo": plan.codigo,
            "accion": plan.accion[:110],
            "riesgo_id": plan.riesgo_id,
            "responsable": plan.responsable,
            "avance": plan.avance,
            "dias_restantes": plan.dias_restantes,
            "estado": plan.estado,
            "replanteos": plan.replanteos,
        })

    return {
        "franjas": [
            {"nivel": indice, "etiqueta": etiqueta} for indice, etiqueta, _, _ in FRANJAS_PLAZO
        ],
        "criticidades": [
            {"nivel": indice, "etiqueta": etiqueta}
            for indice, etiqueta in enumerate(ORDEN_CRITICIDAD, start=1)
        ],
        "eje_x": "Criticidad del riesgo",
        "eje_y": "Holgura del compromiso",
        "celdas": list(celdas.values()),
        "total_ubicados": len(planes),
        "lectura": (
            "La esquina superior derecha es la que exige acción inmediata: planes vencidos "
            "sobre riesgos muy altos. La franja inferior son los compromisos con holgura, "
            "que todavía admiten reprogramación sin consecuencias."
        ),
    }


@router.get("/{plan_id}", response_model=PlanDetalle, summary="Consultar un plan con su bitácora")
def obtener(plan_id: int, db: DbSession, _: Usuario = Depends(requiere("plan:ver"))) -> Any:
    return svc.obtener(db, plan_id)


# ═════════════════════════════════════════════════════════════════════════════
# Alta, avance y cierre
# ═════════════════════════════════════════════════════════════════════════════


@router.post("", status_code=201, summary="Registrar un plan de acción")
def crear(
    datos: PlanCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("plan:crear")),
) -> dict:
    """
    Registra el plan y verifica que el plazo respete el máximo de la metodología.

    Si el plazo excede el máximo, el plan se crea pero la respuesta incluye la
    advertencia, para que quede visible en pantalla y no pase inadvertida.
    """
    plan, advertencia = svc.crear(db, datos.model_dump(exclude_none=True))
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="plan_accion", entidad_id=plan.id,
        descripcion=(
            f"Se registró el plan {plan.codigo}, prioridad {plan.prioridad}, "
            f"compromiso {plan.fecha_compromiso:%d/%m/%Y}."
            + (f" Advertencia de plazo: {advertencia}" if advertencia else "")
        ),
        despues=auditoria.instantanea(plan), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(plan)
    return {"plan": PlanSalida.model_validate(plan), "advertencia": advertencia}


@router.patch("/{plan_id}", summary="Modificar un plan de acción")
def actualizar(
    plan_id: int,
    datos: PlanActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("plan:editar")),
) -> dict:
    plan = svc.obtener(db, plan_id)
    antes = auditoria.instantanea(plan)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")
    plan, advertencia = svc.actualizar(db, plan, cambios)
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="plan_accion", objeto=plan, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(plan)
    return {"plan": PlanSalida.model_validate(plan), "advertencia": advertencia}


@router.post("/{plan_id}/avance", summary="Reportar avance de un plan")
def reportar_avance(
    plan_id: int,
    datos: AvanceEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("plan:avanzar")),
) -> dict:
    """
    Registra el avance acumulado y, si corresponde, la reprogramación de la fecha.

    Cada reporte queda en la bitácora del plan. Reprogramar consume uno de los
    replanteos admitidos, que están limitados por parámetro.
    """
    plan = svc.obtener(db, plan_id)
    estado_antes = plan.estado

    registro, advertencia = svc.registrar_avance(
        db,
        plan,
        avance=datos.avance,
        comentario=datos.comentario,
        registrado_por=datos.registrado_por or autor.nombre,
        nueva_fecha=datos.nueva_fecha_compromiso,
    )

    detalle = (
        f"Avance de {plan.codigo}: {registro.avance_anterior:g} % → {registro.avance_nuevo:g} %."
    )
    if registro.fecha_compromiso_nueva:
        detalle += (
            f" Reprogramado del {registro.fecha_compromiso_anterior:%d/%m/%Y} "
            f"al {registro.fecha_compromiso_nueva:%d/%m/%Y} "
            f"(replanteo {plan.replanteos})."
        )
    if estado_antes != plan.estado:
        detalle += f" Estado: {estado_antes} → {plan.estado}."

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="plan_accion", entidad_id=plan.id,
        descripcion=detalle, origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(plan)

    return {
        "plan": PlanSalida.model_validate(plan),
        "avance_registrado": AvanceSalida.model_validate(registro),
        "advertencia": advertencia,
        "replanteos_restantes": max(
            0, int(svc.cfg.leer_numero(db, "max_replanteos_plan", 2)) - plan.replanteos
        ),
    }


@router.get("/{plan_id}/avances", response_model=list[AvanceSalida], summary="Bitácora de avances")
def bitacora(plan_id: int, db: DbSession, _: Usuario = Depends(requiere("plan:ver"))) -> Any:
    svc.obtener(db, plan_id)
    return db.execute(
        select(AvancePlan)
        .where(AvancePlan.plan_id == plan_id)
        .order_by(AvancePlan.fecha.desc(), AvancePlan.id.desc())
    ).scalars().all()


@router.post("/{plan_id}/cerrar", response_model=PlanSalida, summary="Validar y cerrar un plan")
def cerrar(
    plan_id: int,
    datos: CierreEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("plan:validar")),
) -> Any:
    """Cierre formal del plan: exige 100 % de avance y conclusión verificada."""
    plan = svc.obtener(db, plan_id)
    svc.validar_cierre(db, plan, validado_por=datos.validado_por, conclusion=datos.conclusion)
    auditoria.registrar(
        db, usuario=autor, accion="validar", entidad="plan_accion", entidad_id=plan.id,
        descripcion=(
            f"Se cerró el plan {plan.codigo}, validado por {datos.validado_por}. "
            f"Conclusión: {datos.conclusion}"
        ),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(plan)
    return plan


@router.post("/{plan_id}/cancelar", response_model=PlanSalida, summary="Cancelar un plan")
def cancelar(
    plan_id: int,
    datos: CancelacionEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("plan:validar")),
) -> Any:
    plan = svc.obtener(db, plan_id)
    svc.cancelar(db, plan, datos.motivo)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="plan_accion", entidad_id=plan.id,
        descripcion=f"Se canceló el plan {plan.codigo}. Motivo: {datos.motivo}",
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(plan)
    return plan


@router.delete("/{plan_id}", summary="Eliminar un plan de acción creado por error")
def eliminar_registro(
    plan_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("registro:eliminar")),
) -> dict:
    """
    Borra el plan de acción y libera su código. Reservado a administración.

    Delega en el servicio compartido de registros, para que exista **una** forma de retirar
    algo y no dos con comportamientos distintos. Antes esta ruta hacía una baja lógica sin
    pedir sustento, lo que dejaba el código ocupado y la decisión sin explicación.

    Para apartar un plan de acción de la gestión conservando su historia, la operación es
    `POST /api/registros/plan/{id}/desestimar`, que exige motivo y aprobación.
    """
    objeto = registros.obtener(db, "plan", plan_id)
    retrato = registros.eliminar(db, "plan", objeto)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="plan", entidad_id=plan_id,
        descripcion=(
            f"Se eliminó definitivamente el plan de acción {retrato['codigo']} — "
            f"{retrato['resumen']}. El código queda disponible para volver a usarse."
        ),
        antes=retrato, origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": f"Se eliminó {retrato['codigo']}. Su código vuelve a estar disponible.",
        "codigo_liberado": retrato["codigo"],
    }


@anidado.get("", response_model=list[PlanSalida], summary="Planes de acción de un control")
def listar_del_control(
    control_id: int, db: DbSession, _: Usuario = Depends(requiere("plan:ver"))
) -> Any:
    from app.modules.controles import service as controles

    controles.obtener(db, control_id)
    svc.refrescar_vencidos(db)
    planes = db.execute(
        select(PlanAccion)
        .where(PlanAccion.control_id == control_id)
        .order_by(PlanAccion.fecha_compromiso)
    ).scalars().unique().all()
    return _con_contexto(list(planes))


@anidado.post("", status_code=201, summary="Agregar un plan de acción a un control")
def crear_en_control(
    control_id: int,
    datos: PlanCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("plan:crear")),
) -> dict:
    """
    Registra un plan que corrige la debilidad de este control.

    El riesgo se deriva del control, así que no hay forma de que el plan quede colgado de
    un riesgo distinto al que el control mitiga.
    """
    from app.modules.controles import service as controles

    control = controles.obtener(db, control_id)
    contenido = datos.model_dump(exclude_none=True)
    contenido["control_id"] = control_id
    contenido.pop("riesgo_id", None)

    plan, advertencia = svc.crear(db, contenido)

    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="plan_accion", entidad_id=plan.id,
        descripcion=(
            f"Se registró el plan {plan.codigo} sobre el control {control.codigo} "
            f"({control.nombre}). Compromiso {plan.fecha_compromiso:%d/%m/%Y}, "
            f"prioridad {plan.prioridad}."
        ),
        despues=auditoria.instantanea(plan), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(plan)
    _con_contexto([plan])

    return {
        "plan": PlanSalida.model_validate(plan),
        "advertencia": advertencia,
    }
