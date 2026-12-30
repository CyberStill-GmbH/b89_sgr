"""Rutas del apetito de pérdida (/api/apetito)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.deps import DbSession, requiere
from app.domain.models import Usuario
from app.modules.apetito import service as svc
from app.modules.auditoria import service as auditoria

router = APIRouter(prefix="/api/apetito", tags=["Apetito de pérdida"])


class DeclaracionCrear(BaseModel):
    anio: int = Field(description="Ejercicio al que corresponde la declaración")
    monto_base: float = Field(gt=0, description="Patrimonio efectivo al cierre del año, en soles")
    apetito_pct: float = Field(gt=0, le=100, description="Porcentaje del monto base")
    tolerancia_pct: float = Field(gt=0, le=100, description="Porcentaje del monto base")
    base_calculo: str = Field(
        default="Patrimonio efectivo al cierre del año", max_length=120,
        description="Qué magnitud se está usando como base",
    )
    aprobado_por: str | None = Field(default=None, max_length=160)
    fecha_aprobacion: date | None = None
    acta: str | None = Field(default=None, max_length=160, description="Referencia del acta")
    observaciones: str | None = None


class DeclaracionActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monto_base: float | None = Field(default=None, gt=0)
    apetito_pct: float | None = Field(default=None, gt=0, le=100)
    tolerancia_pct: float | None = Field(default=None, gt=0, le=100)
    base_calculo: str | None = Field(default=None, max_length=120)
    aprobado_por: str | None = Field(default=None, max_length=160)
    fecha_aprobacion: date | None = None
    acta: str | None = Field(default=None, max_length=160)
    observaciones: str | None = None


class DeclaracionSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    anio: int
    base_calculo: str
    monto_base: float
    apetito_pct: float
    tolerancia_pct: float
    apetito_soles: float
    tolerancia_soles: float
    aprobado_por: str | None = None
    fecha_aprobacion: date | None = None
    acta: str | None = None
    observaciones: str | None = None


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _resumen(declaracion) -> str:
    return (
        f"{declaracion.anio}: base {declaracion.base_calculo} "
        f"S/ {declaracion.monto_base:,.2f}, apetito {declaracion.apetito_pct} % "
        f"(S/ {declaracion.apetito_soles:,.2f}), tolerancia {declaracion.tolerancia_pct} % "
        f"(S/ {declaracion.tolerancia_soles:,.2f})"
    )


# ═════════════════════════════════════════════════════════════════════════════
# Consulta
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=list[DeclaracionSalida], summary="Historia de declaraciones")
def listar(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> Any:
    """
    Todas las declaraciones aprobadas, de la más reciente a la más antigua.

    Se conserva una por ejercicio porque el apetito de un año es el que rige para las
    pérdidas de ese año: sobrescribirlo dejaría sin explicación las decisiones pasadas.
    """
    return svc.historia(db)


@router.get("/vigente", summary="Declaración que rige hoy")
def ver_vigente(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    declaracion = svc.vigente(db)
    if declaracion is None:
        return {
            "declarado": False,
            "anio_actual": svc.anio_actual(),
            "mensaje": (
                "Todavía no hay ninguna declaración de apetito de pérdida. "
                "Regístrala con el patrimonio efectivo aprobado por el Comité."
            ),
            "sugerencia": svc.sugerencia(db),
        }
    return {
        "declarado": True,
        "anio_actual": svc.anio_actual(),
        "declaracion": DeclaracionSalida.model_validate(declaracion),
        "corresponde_al_ejercicio_actual": declaracion.anio == svc.anio_actual(),
        "advertencia": None if declaracion.anio == svc.anio_actual() else (
            f"La declaración vigente es la de {declaracion.anio}. Todavía no se aprobó el "
            f"apetito de {svc.anio_actual()}, así que se está operando con la del ejercicio "
            "anterior."
        ),
    }


@router.get("/consumo", summary="Cuánto del apetito se ha consumido")
def ver_consumo(
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
    anio: int | None = Query(None, description="Por defecto, el ejercicio en curso"),
) -> dict:
    """
    Contrasta la pérdida acumulada del ejercicio contra el apetito y la tolerancia.

    Es la cifra que el Comité necesita: no cuánto se perdió en términos absolutos, sino qué
    proporción del límite que él mismo aprobó ya está consumida.
    """
    return svc.consumo(db, anio)


@router.get("/serie", summary="Apetito frente a pérdida efectiva por ejercicio")
def serie(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    """Un año por fila: qué se aprobó y qué se perdió realmente."""
    filas = svc.serie_historica(db)
    return {
        "ejercicios": filas,
        "excedieron_el_apetito": [f["anio"] for f in filas if f["excedio_apetito"]],
        "excedieron_la_tolerancia": [f["anio"] for f in filas if f["excedio_tolerancia"]],
    }


@router.get("/sugerencia", summary="Valores de partida para un ejercicio nuevo")
def sugerencia(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    """
    Propone los valores del año en curso a partir del anterior.

    Lo habitual es que los porcentajes se mantengan y lo que cambie sea el patrimonio
    efectivo, así que se ofrecen los porcentajes vigentes ya cargados.
    """
    return svc.sugerencia(db)


@router.get("/{anio}", response_model=DeclaracionSalida, summary="Declaración de un ejercicio")
def obtener(
    anio: int, db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))
) -> Any:
    return svc.exigir(db, anio)


# ═════════════════════════════════════════════════════════════════════════════
# Alta y modificación
# ═════════════════════════════════════════════════════════════════════════════


@router.post("", response_model=DeclaracionSalida, status_code=201,
             summary="Declarar el apetito de un ejercicio")
def crear(
    datos: DeclaracionCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> Any:
    """
    Registra la declaración aprobada por el Comité para un ejercicio.

    El monto base es el patrimonio efectivo al cierre del año, que cambia de un ejercicio a
    otro; los porcentajes suelen mantenerse. Los montos en soles se derivan y no se declaran.
    """
    declaracion = svc.crear(db, datos.model_dump(exclude_none=True))
    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="declaracion_apetito",
        entidad_id=declaracion.id,
        descripcion=f"Se declaró el apetito de pérdida de {_resumen(declaracion)}."
                    + (f" Acta: {declaracion.acta}." if declaracion.acta else ""),
        despues=auditoria.instantanea(declaracion),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(declaracion)
    return declaracion


@router.patch("/{anio}", response_model=DeclaracionSalida,
              summary="Modificar la declaración de un ejercicio")
def actualizar(
    anio: int,
    datos: DeclaracionActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> Any:
    """
    Corrige una declaración ya registrada.

    El año no se modifica: identifica la declaración. Para otro ejercicio, se registra una
    declaración nueva y ambas quedan en la historia.
    """
    declaracion = svc.exigir(db, anio)
    antes = auditoria.instantanea(declaracion)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")

    anterior = _resumen(declaracion)
    svc.actualizar(db, declaracion, cambios)
    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="declaracion_apetito",
        entidad_id=declaracion.id,
        descripcion=(
            f"Se modificó el apetito de pérdida. Antes — {anterior}. "
            f"Ahora — {_resumen(declaracion)}."
        ),
        antes=antes, despues=auditoria.instantanea(declaracion),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(declaracion)
    return declaracion
