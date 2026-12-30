"""Rutas de controles (/api/controles y /api/riesgos/{id}/controles)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select

from app.core import metodologia
from app.core.deps import DbSession, requiere
from app.domain.models import Control, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.registros import service as registros
from app.modules.controles import service as svc
from app.modules.riesgos import service as riesgos

router = APIRouter(prefix="/api/controles", tags=["Controles"])
anidado = APIRouter(prefix="/api/riesgos/{riesgo_id}/controles", tags=["Controles"])

CALIF = Field(default=None, ge=0, le=100, description="Calificación de 0 a 100")


# ═════════════════════════════════════════════════════════════════════════════
# Esquemas
# ═════════════════════════════════════════════════════════════════════════════


class ControlCrear(BaseModel):
    nombre: str = Field(min_length=5, max_length=255)
    descripcion: str | None = None
    codigo: str | None = Field(default=None, max_length=24)
    tipo: str = Field(default="Preventivo", description="Preventivo, Detectivo o Correctivo")
    naturaleza: str = Field(default="Manual", description="Manual, Semiautomático o Automático")
    frecuencia: str = Field(default="Mensual")
    responsable: str | None = Field(default=None, max_length=160)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    evidencia_esperada: str | None = None
    estado: str = Field(default="Vigente")

    # Calificaciones opcionales al momento del alta
    d_segun_diseno: float | None = CALIF
    d_oportunidad: float | None = CALIF
    d_periodicidad: float | None = CALIF
    d_asignacion: float | None = CALIF
    d_documentacion: float | None = CALIF
    d_constancia: float | None = CALIF
    e_materializacion: float | None = CALIF
    e_diseno_cobertura: float | None = CALIF
    e_evidencia: float | None = CALIF


class ControlActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str | None = Field(default=None, min_length=5, max_length=255)
    descripcion: str | None = None
    tipo: str | None = None
    naturaleza: str | None = None
    frecuencia: str | None = None
    responsable: str | None = None
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    evidencia_esperada: str | None = None
    estado: str | None = None
    activo: bool | None = None


class Evaluacion(BaseModel):
    """Las nueve variables de la metodología. Deben estar todas para obtener la solidez."""

    d_segun_diseno: float = Field(ge=0, le=100, description="Peso 20 %")
    d_oportunidad: float = Field(ge=0, le=100, description="Peso 30 %")
    d_periodicidad: float = Field(ge=0, le=100, description="Peso 10 %")
    d_asignacion: float = Field(ge=0, le=100, description="Peso 10 %")
    d_documentacion: float = Field(ge=0, le=100, description="Peso 10 %")
    d_constancia: float = Field(ge=0, le=100, description="Peso 20 %")
    e_materializacion: float = Field(ge=0, le=100, description="Peso 40 %")
    e_diseno_cobertura: float = Field(ge=0, le=100, description="Peso 35 %")
    e_evidencia: float = Field(ge=0, le=100, description="Peso 25 %")
    evaluado_por: str | None = Field(default=None, max_length=160)


class ControlSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    riesgo_id: int
    nombre: str
    descripcion: str | None = None
    tipo: str
    naturaleza: str
    frecuencia: str
    responsable: str | None = None
    correo_responsable: str | None = None
    responsable_id: int | None = None
    # Nombre y correo ya resueltos: la pantalla no tiene que saber si vienen de una cuenta
    # vinculada o de un texto escrito a mano.
    responsable_nombre: str | None = None
    responsable_correo: str | None = None
    evidencia_esperada: str | None = None

    d_segun_diseno: float | None = None
    d_oportunidad: float | None = None
    d_periodicidad: float | None = None
    d_asignacion: float | None = None
    d_documentacion: float | None = None
    d_constancia: float | None = None
    e_materializacion: float | None = None
    e_diseno_cobertura: float | None = None
    e_evidencia: float | None = None

    nivel_diseno: float | None = None
    nivel_ejecucion: float | None = None
    solidez: float | None = None
    efectividad: str | None = None

    fecha_ultima_evaluacion: date | None = None
    fecha_proxima_evaluacion: date | None = None
    evaluado_por: str | None = None
    estado: str
    activo: bool
    evidencias: int = 0   # cuántos documentos respaldan este control


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Consulta
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=list[ControlSalida], summary="Listar controles")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("control:ver")),
    riesgo_id: int | None = None,
    efectividad: str | None = Query(None, description="Fuerte, Moderado, Débil o Sin evaluar"),
    tipo: str | None = None,
    naturaleza: str | None = None,
    responsable: str | None = None,
    solo_sin_evaluar: bool = False,
    solo_vencidos: bool = Query(False, description="Controles con reevaluación atrasada"),
    incluir_inactivos: bool = False,
) -> Any:
    consulta = select(Control)
    if not incluir_inactivos:
        consulta = consulta.where(Control.activo == True)
    if riesgo_id:
        consulta = consulta.where(Control.riesgo_id == riesgo_id)
    if efectividad:
        consulta = consulta.where(Control.efectividad == efectividad)
    if tipo:
        consulta = consulta.where(Control.tipo == tipo)
    if naturaleza:
        consulta = consulta.where(Control.naturaleza == naturaleza)
    if responsable:
        consulta = consulta.where(Control.responsable.ilike(f"%{responsable}%"))
    if solo_sin_evaluar:
        consulta = consulta.where(Control.solidez.is_(None))
    if solo_vencidos:
        consulta = consulta.where(
            Control.fecha_proxima_evaluacion.is_not(None),
            Control.fecha_proxima_evaluacion < date.today(),
        )
    controles = db.execute(consulta.order_by(Control.codigo)).scalars().unique().all()
    return _con_evidencias(db, list(controles))


def _con_evidencias(db, controles: list[Control]) -> list[Control]:
    """
    Adjunta a cada control cuántos documentos lo respaldan.

    Se resuelve con una sola consulta agrupada y no con una por control, porque un
    inventario de controles puede tener cientos de filas y la diferencia se nota.
    """
    from app.modules.evidencias import service as evidencias

    conteo = evidencias.conteo_por_entidad(db, "control", [c.id for c in controles])
    for control in controles:
        control.evidencias = conteo.get(control.id, 0)
    return controles


@router.get("/variables", summary="Variables y pesos de la evaluación de controles")
def variables(_: Usuario = Depends(requiere("control:ver"))) -> dict:
    """Guía de calificación: qué se evalúa, con qué peso y con qué escala."""
    return {
        "diseno": [
            {
                "campo": f"d_{clave}",
                "variable": metodologia.ETIQUETAS_DISENO[clave],
                "peso": peso,
            }
            for clave, peso in metodologia.PESOS_DISENO.items()
        ],
        "ejecucion": [
            {
                "campo": f"e_{clave}",
                "variable": metodologia.ETIQUETAS_EJECUCION[clave],
                "peso": peso,
            }
            for clave, peso in metodologia.PESOS_EJECUCION.items()
        ],
        "escala_sugerida": [
            {"valor": valor, "etiqueta": etiqueta}
            for valor, etiqueta in metodologia.ESCALA_CALIFICACION
        ],
        "formulas": {
            "nivel_diseno": "Σ (calificación × peso) de las 6 variables de diseño",
            "nivel_ejecucion": "Σ (calificación × peso) de las 3 variables de ejecución",
            "solidez": "(nivel de diseño + nivel de ejecución) / 2",
        },
        "niveles_efectividad": {
            "Fuerte": f"solidez > {metodologia.EFECTIVIDAD_FUERTE:g} %",
            "Moderado": f"solidez > {metodologia.EFECTIVIDAD_MODERADA:g} %",
            "Débil": f"solidez ≤ {metodologia.EFECTIVIDAD_MODERADA:g} %",
        },
    }


# Se declara antes de las rutas con parámetro: FastAPI resuelve en orden de declaración,
# y sin esto «/mapa-calor» encajaría como el identificador de un registro.
# ═════════════════════════════════════════════════════════════════════════════
# Mapa de calor de controles
# ═════════════════════════════════════════════════════════════════════════════


BANDAS_SOLIDEZ = (
    (0, 25, "0 – 25"),
    (25, 50, "25 – 50"),
    (50, 75, "50 – 75"),
    (75, 95, "75 – 95"),
    (95, 100.01, "95 – 100"),
)


def _banda(valor: float) -> int:
    """Ubica una calificación de 0 a 100 en una de las cinco bandas."""
    for indice, (desde, hasta, _) in enumerate(BANDAS_SOLIDEZ, start=1):
        if desde <= valor < hasta:
            return indice
    return len(BANDAS_SOLIDEZ)


@router.get("/mapa-calor", summary="Mapa de calor de controles")
def mapa_calor(
    db: DbSession,
    _: Usuario = Depends(requiere("control:ver")),
    tipo: str | None = None,
) -> dict:
    """
    Cruza el nivel de diseño con el nivel de ejecución de cada control.

    Es el cruce que dice algo que ninguna de las dos cifras dice por separado: un control
    bien diseñado con ejecución baja es un problema de disciplina operativa, y uno mal
    diseñado con ejecución alta es esfuerzo desperdiciado en un control que no sirve. La
    solidez promedia ambas cosas y borra justamente esa distinción.
    """
    consulta = select(Control).where(Control.activo == True, Control.solidez.is_not(None))
    if tipo:
        consulta = consulta.where(Control.tipo == tipo)
    controles = db.execute(consulta.order_by(Control.codigo)).scalars().unique().all()

    celdas: dict[str, dict] = {}
    for control in controles:
        fila = _banda(control.nivel_ejecucion or 0)
        columna = _banda(control.nivel_diseno or 0)
        clave = f"{fila}-{columna}"
        celda = celdas.setdefault(clave, {
            "ejecucion": fila, "diseno": columna, "controles": [],
        })
        celda["controles"].append({
            "id": control.id,
            "codigo": control.codigo,
            "nombre": control.nombre,
            "riesgo_id": control.riesgo_id,
            "solidez": control.solidez,
            "efectividad": control.efectividad,
        })

    sin_evaluar = db.execute(
        select(func.count(Control.id)).where(
            Control.activo == True, Control.solidez.is_(None)
        )
    ).scalar_one()

    return {
        "bandas": [
            {"nivel": indice, "etiqueta": etiqueta, "desde": desde, "hasta": min(hasta, 100)}
            for indice, (desde, hasta, etiqueta) in enumerate(BANDAS_SOLIDEZ, start=1)
        ],
        "eje_x": "Nivel de diseño",
        "eje_y": "Nivel de ejecución",
        "celdas": list(celdas.values()),
        "total_ubicados": len(controles),
        "sin_evaluar": sin_evaluar,
        "lectura": (
            "Arriba a la derecha están los controles sólidos en ambas dimensiones. "
            "Abajo a la derecha, los bien diseñados que no se ejecutan como corresponde: "
            "el problema es de disciplina, no de diseño. Arriba a la izquierda, los que se "
            "ejecutan con esmero pero están mal diseñados, donde el esfuerzo se desperdicia."
        ),
    }


@router.get("/{control_id}", response_model=ControlSalida, summary="Consultar un control")
def obtener(control_id: int, db: DbSession, _: Usuario = Depends(requiere("control:ver"))) -> Any:
    return _con_evidencias(db, [svc.obtener(db, control_id)])[0]


@router.get("/{control_id}/evaluacion", summary="Desglose de la evaluación del control")
def ver_evaluacion(
    control_id: int, db: DbSession, _: Usuario = Depends(requiere("control:ver"))
) -> dict:
    """Muestra el aporte ponderado de cada variable, útil para sustentar la calificación."""
    return svc.detalle_evaluacion(svc.obtener(db, control_id))


# ═════════════════════════════════════════════════════════════════════════════
# Alta, modificación y evaluación
# ═════════════════════════════════════════════════════════════════════════════


@anidado.get("", response_model=list[ControlSalida], summary="Controles de un riesgo")
def listar_del_riesgo(
    riesgo_id: int, db: DbSession, _: Usuario = Depends(requiere("control:ver"))
) -> Any:
    riesgos.obtener(db, riesgo_id)
    controles = db.execute(
        select(Control).where(Control.riesgo_id == riesgo_id).order_by(Control.codigo)
    ).scalars().unique().all()
    return _con_evidencias(db, list(controles))


@anidado.post("", response_model=ControlSalida, status_code=201, summary="Agregar control a un riesgo")
def crear(
    riesgo_id: int,
    datos: ControlCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("control:crear")),
) -> Any:
    riesgo = riesgos.obtener(db, riesgo_id)
    control = svc.crear(db, riesgo, datos.model_dump(exclude_none=True))
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="control", entidad_id=control.id,
        descripcion=(
            f"Se agregó el control {control.codigo} — {control.nombre} "
            f"al riesgo {riesgo.codigo}."
        ),
        despues=auditoria.instantanea(control), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(control)
    return control


@router.patch("/{control_id}", response_model=ControlSalida, summary="Modificar un control")
def actualizar(
    control_id: int,
    datos: ControlActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("control:editar")),
) -> Any:
    control = svc.obtener(db, control_id)
    antes = auditoria.instantanea(control)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")
    svc.actualizar(db, control, cambios)
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="control", objeto=control, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(control)
    return control


@router.post("/{control_id}/evaluar", summary="Evaluar diseño y ejecución de un control")
def evaluar(
    control_id: int,
    datos: Evaluacion,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("control:evaluar")),
) -> dict:
    """
    Califica las nueve variables y propaga el resultado al riesgo residual.

    La respuesta incluye el efecto sobre el riesgo, que es el dato que interesa al
    evaluador: cuánto se movió el residual gracias al control.
    """
    control = svc.obtener(db, control_id)
    antes = auditoria.instantanea(control)
    riesgo = control.riesgo
    residual_antes = riesgo.score_residual
    criticidad_antes = riesgo.criticidad_residual

    calificaciones = datos.model_dump(exclude={"evaluado_por"})
    svc.evaluar(db, control, calificaciones, evaluado_por=datos.evaluado_por or autor.nombre)

    auditoria.registrar(
        db, usuario=autor, accion="evaluar", entidad="control", entidad_id=control.id,
        descripcion=(
            f"Evaluación de {control.codigo}: diseño {control.nivel_diseno}, "
            f"ejecución {control.nivel_ejecucion}, solidez {control.solidez} "
            f"({control.efectividad}). Residual de {riesgo.codigo}: "
            f"{residual_antes} → {riesgo.score_residual}."
        ),
        antes=antes, despues=auditoria.instantanea(control),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(control)
    db.refresh(riesgo)

    return {
        "control": svc.detalle_evaluacion(control),
        "efecto_en_el_riesgo": {
            "codigo": riesgo.codigo,
            "solidez_del_conjunto": riesgo.solidez_controles,
            "efectividad": riesgo.efectividad,
            "score_inherente": riesgo.score_inherente,
            "score_residual_antes": residual_antes,
            "score_residual_ahora": riesgo.score_residual,
            "criticidad_antes": criticidad_antes,
            "criticidad_ahora": riesgo.criticidad_residual,
            "valoracion": riesgo.valoracion,
        },
    }


@router.delete("/{control_id}", summary="Eliminar un control creado por error")
def eliminar_registro(
    control_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("registro:eliminar")),
) -> dict:
    """
    Borra el control y libera su código. Reservado a administración.

    Delega en el servicio compartido de registros, para que exista **una** forma de retirar
    algo y no dos con comportamientos distintos. Antes esta ruta hacía una baja lógica sin
    pedir sustento, lo que dejaba el código ocupado y la decisión sin explicación.

    Para apartar un control de la gestión conservando su historia, la operación es
    `POST /api/registros/control/{id}/desestimar`, que exige motivo y aprobación.
    """
    objeto = registros.obtener(db, "control", control_id)
    retrato = registros.eliminar(db, "control", objeto)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="control", entidad_id=control_id,
        descripcion=(
            f"Se eliminó definitivamente el control {retrato['codigo']} — "
            f"{retrato['resumen']}. El código queda disponible para volver a usarse."
        ),
        antes=retrato, origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": f"Se eliminó {retrato['codigo']}. Su código vuelve a estar disponible.",
        "codigo_liberado": retrato["codigo"],
    }
