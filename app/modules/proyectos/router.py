"""Rutas de proyectos (/api/proyectos)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.deps import DbSession, requiere
from app.domain.models import Proyecto, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.proyectos import service as svc

router = APIRouter(prefix="/api/proyectos", tags=["Proyectos"])

# El largo lo manda el modelo: escribirlo a mano acá es cómo el esquema y la base discrepan.
LARGO_NOMBRE = Proyecto.__table__.c.nombre.type.length


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Esquemas
# ═════════════════════════════════════════════════════════════════════════════


class ProyectoCrear(BaseModel):
    nombre: str = Field(min_length=5, max_length=LARGO_NOMBRE)
    codigo: str | None = Field(default=None, max_length=24)
    descripcion: str | None = None
    objetivo: str | None = Field(
        default=None,
        description="Qué justifica el proyecto dentro del sistema de riesgos",
    )

    responsable: str | None = Field(default=None, max_length=300)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = Field(
        default=None, description="Cuenta del responsable; si se indica, manda sobre el texto"
    )
    patrocinador: str | None = Field(default=None, max_length=300)
    patrocinador_id: int | None = Field(
        default=None, description="Cuenta del patrocinador; si se indica, manda sobre el texto"
    )
    area_id: int | None = None

    prioridad: str = Field(default="Media")
    estado: str = Field(default="Planificado")

    fecha_inicio: date | None = None
    fecha_fin_prevista: date | None = None

    # Dos pasos: primero si tiene presupuesto aprobado, y sólo entonces cuánto. Un importe
    # vacío no distingue «no tiene» de «nadie lo llenó».
    tiene_presupuesto: bool = False
    presupuesto: float | None = Field(default=None, ge=0)
    moneda: str = Field(default="PEN", max_length=6)

    riesgos: list[int] | None = Field(
        default=None, description="Riesgos de la matriz que este proyecto trata"
    )


class ProyectoActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str | None = Field(default=None, min_length=5, max_length=LARGO_NOMBRE)
    descripcion: str | None = None
    objetivo: str | None = None
    responsable: str | None = Field(default=None, max_length=300)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    patrocinador: str | None = Field(default=None, max_length=300)
    patrocinador_id: int | None = None
    area_id: int | None = None
    prioridad: str | None = None
    estado: str | None = None
    fecha_inicio: date | None = None
    fecha_fin_prevista: date | None = None
    fecha_cierre_real: date | None = None
    tiene_presupuesto: bool | None = None
    presupuesto: float | None = Field(default=None, ge=0)
    moneda: str | None = Field(default=None, max_length=6)
    riesgos: list[int] | None = None
    # Obligatorio al pasar a «Cerrado» o «Cancelado»; se ignora fuera de esa transición.
    conclusion: str | None = Field(
        default=None, description="Por qué se cierra o se cancela el proyecto"
    )
    # Obligatorio al sacar el proyecto de un estado terminal. No se guarda como campo: queda
    # en la pista de auditoría y se cuenta en «reaperturas».
    motivo_reapertura: str | None = Field(
        default=None, description="Por qué el proyecto vuelve a estar en curso"
    )


class PlanEnCartera(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    accion: str
    estado: str
    avance: float
    prioridad: str
    fecha_compromiso: date
    vencido: bool
    responsable_nombre: str | None = None
    riesgo_id: int | None = None
    control_id: int | None = None


class RiesgoTratado(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    nombre: str
    nivel_residual: str | None = None


class ProyectoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    nombre: str
    descripcion: str | None = None
    objetivo: str | None = None
    responsable_nombre: str | None = None
    responsable_correo: str | None = None
    responsable_id: int | None = None
    patrocinador_nombre: str | None = None
    patrocinador_id: int | None = None
    area_id: int | None = None
    prioridad: str
    estado: str
    fecha_inicio: date | None = None
    fecha_fin_prevista: date | None = None
    fecha_cierre_real: date | None = None
    tiene_presupuesto: bool = False
    presupuesto: float | None = None
    moneda: str
    conclusion: str | None = None
    reaperturas: int = 0
    # Derivados: no se guardan, se calculan sobre los planes.
    avance: float
    planes_vencidos: int
    vencido: bool
    planes: list[PlanEnCartera] = []
    riesgos: list[RiesgoTratado] = []


# ═════════════════════════════════════════════════════════════════════════════
# Rutas
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=list[ProyectoSalida], summary="Listar proyectos")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("proyecto:ver")),
    texto: str | None = None,
    estado: str | None = None,
    prioridad: str | None = None,
    responsable_id: int | None = None,
    solo_vencidos: bool = False,
    limite: int = Query(default=100, ge=1, le=500),
    desplazamiento: int = Query(default=0, ge=0),
) -> Any:
    filas, _total = svc.listar(
        db, texto=texto, estado=estado, prioridad=prioridad,
        responsable_id=responsable_id, solo_vencidos=solo_vencidos,
        limite=limite, desplazamiento=desplazamiento,
    )
    return filas


@router.get("/resumen", summary="Estado de la cartera de proyectos")
def resumen(db: DbSession, _: Usuario = Depends(requiere("proyecto:ver"))) -> dict:
    return svc.resumen(db)


@router.get("/codigo/{codigo}", response_model=ProyectoSalida, summary="Consultar por código")
def por_codigo(
    codigo: str, db: DbSession, _: Usuario = Depends(requiere("proyecto:ver"))
) -> Any:
    return svc.por_codigo(db, codigo)


@router.get("/{proyecto_id}", response_model=ProyectoSalida, summary="Consultar un proyecto")
def obtener(
    proyecto_id: int, db: DbSession, _: Usuario = Depends(requiere("proyecto:ver"))
) -> Any:
    return svc.obtener(db, proyecto_id)


@router.post("", response_model=ProyectoSalida, status_code=201, summary="Registrar un proyecto")
def crear(
    datos: ProyectoCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("proyecto:crear")),
) -> Any:
    proyecto = svc.crear(db, datos.model_dump(exclude_none=True))
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="proyecto", entidad_id=proyecto.id,
        descripcion=(
            f"Se registró el proyecto {proyecto.codigo} — {proyecto.nombre}. "
            f"Estado {proyecto.estado}, prioridad {proyecto.prioridad}"
            + (f", trata {len(proyecto.riesgos)} riesgo(s)" if proyecto.riesgos else "")
            + "."
        ),
        despues=auditoria.instantanea(proyecto), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(proyecto)
    return proyecto


@router.patch(
    "/{proyecto_id}", response_model=ProyectoSalida, summary="Modificar un proyecto"
)
def actualizar(
    proyecto_id: int,
    datos: ProyectoActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("proyecto:editar")),
) -> Any:
    proyecto = svc.obtener(db, proyecto_id)
    antes = auditoria.instantanea(proyecto)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")
    _proyecto, nota = svc.actualizar(db, proyecto_id, cambios)
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="proyecto", objeto=proyecto, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    # El motivo de un cierre o de una reapertura va como asiento propio: el registro de
    # cambios dice QUÉ cambió, y esto dice POR QUÉ, que es lo que pregunta una revisión.
    if nota:
        auditoria.registrar(
            db, usuario=autor, accion="actualizar", entidad="proyecto",
            entidad_id=proyecto.id,
            descripcion=f"{proyecto.codigo} → {proyecto.estado}. {nota}",
            origen_ip=_ip(request), confirmar=False,
        )
    db.commit()
    db.refresh(proyecto)
    return proyecto


# ═════════════════════════════════════════════════════════════════════════════
# La cartera de planes
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/{proyecto_id}/planes-disponibles", summary="Planes que se pueden sumar")
def planes_disponibles(
    proyecto_id: int, db: DbSession, _: Usuario = Depends(requiere("proyecto:editar"))
) -> Any:
    svc.obtener(db, proyecto_id)
    return [
        {
            "id": p.id, "codigo": p.codigo, "accion": p.accion, "estado": p.estado,
            "avance": p.avance, "fecha_compromiso": p.fecha_compromiso,
            "responsable_nombre": p.responsable_nombre, "origen": p.origen,
        }
        for p in svc.planes_disponibles(db, proyecto_id)
    ]


class PlanesASumar(BaseModel):
    planes: list[int] = Field(min_length=1)


@router.post("/{proyecto_id}/planes", response_model=ProyectoSalida,
             summary="Sumar planes a la cartera")
def sumar_planes(
    proyecto_id: int,
    datos: PlanesASumar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("proyecto:editar")),
) -> Any:
    proyecto = svc.obtener(db, proyecto_id)
    movidos = svc.sumar_planes(db, proyecto_id, datos.planes)
    if movidos:
        auditoria.registrar(
            db, usuario=autor, accion="actualizar", entidad="proyecto",
            entidad_id=proyecto.id,
            descripcion=(
                f"Se sumaron {len(movidos)} plan(es) a la cartera de {proyecto.codigo}: "
                + ", ".join(p.codigo for p in movidos)
            ),
            origen_ip=_ip(request), confirmar=False,
        )
    db.commit()
    db.refresh(proyecto)
    return proyecto


@router.delete("/{proyecto_id}/planes/{plan_id}", response_model=ProyectoSalida,
               summary="Retirar un plan de la cartera")
def retirar_plan(
    proyecto_id: int,
    plan_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("proyecto:editar")),
) -> Any:
    proyecto = svc.obtener(db, proyecto_id)
    plan = svc.retirar_plan(db, proyecto_id, plan_id)
    auditoria.registrar(
        db, usuario=autor, accion="actualizar", entidad="proyecto", entidad_id=proyecto.id,
        descripcion=(
            f"El plan {plan.codigo} salió de la cartera de {proyecto.codigo}. "
            f"El plan sigue vigente: sólo deja de contar en el avance del proyecto."
        ),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(proyecto)
    return proyecto


@router.delete("/{proyecto_id}", status_code=204, summary="Eliminar un proyecto")
def eliminar(
    proyecto_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("proyecto:eliminar")),
) -> None:
    """
    Borrado definitivo, reservado al administrador.

    No es la vía normal de retirar un proyecto: para eso está «Cancelado», que conserva el
    registro, su motivo y su rastro. Esto es para el proyecto creado por error —un duplicado,
    un nombre mal escrito— que no debería quedar en el historial de la entidad.

    Por eso exige la cartera vacía: si borrar arrastrara los planes, un descuido eliminaría
    compromisos asumidos ante el Comité, y eso no se recupera.
    """
    proyecto = svc.obtener(db, proyecto_id)
    if proyecto.planes:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"{proyecto.codigo} todavía tiene {len(proyecto.planes)} plan(es).",
                "detalles": [
                    "Retíralos de la cartera primero. Borrar el proyecto con planes dentro "
                    "haría desaparecer compromisos que alguien asumió.",
                    "Si el proyecto no se va a ejecutar pero el registro debe conservarse, "
                    "el estado correcto es «Cancelado», no borrarlo.",
                ],
            },
        )
    retrato = auditoria.instantanea(proyecto)
    codigo, nombre = proyecto.codigo, proyecto.nombre
    db.delete(proyecto)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="proyecto", entidad_id=proyecto_id,
        descripcion=(
            f"Se eliminó definitivamente el proyecto {codigo} — {nombre}. "
            f"El código queda libre para reutilizarse."
        ),
        antes=retrato, origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
