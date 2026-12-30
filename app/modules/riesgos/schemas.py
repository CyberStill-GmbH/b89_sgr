"""Esquemas del módulo de riesgos."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from app.domain.models import Riesgo


# El largo lo manda el modelo. Escribirlo a mano acá es cómo el esquema y la base
# acaban discrepando: si el esquema admite menos, la API rechaza un dato que la base
# aceptaría; si admite más, guarda y luego revienta al devolverlo.
LARGO_NOMBRE = Riesgo.__table__.c.nombre.type.length

class RiesgoBase(BaseModel):
    nombre: str = Field(min_length=5, max_length=LARGO_NOMBRE)
    descripcion: str | None = Field(default=None, description="Descripción del evento de riesgo")
    causa: str | None = None
    consecuencia: str | None = None

    factor_ro: str | None = Field(default=None, max_length=60)
    tipo_evento: str | None = Field(default=None, max_length=120)
    dimension_si: str | None = Field(default=None, max_length=120)
    categoria: str | None = Field(default=None, max_length=120)

    proceso_id: int | None = None
    subproceso_id: int | None = None
    area_id: int | None = None
    responsable: str | None = Field(default=None, max_length=160)
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None

    nivel_probabilidad: int = Field(default=3, ge=1, le=5)
    nivel_impacto: int = Field(default=3, ge=1, le=5)
    impacto_soles: float | None = Field(
        default=None, ge=0,
        description="Solo para riesgo operacional y de continuidad. Un riesgo de seguridad "
                    "de la información se valora por el activo que afecta, no en dinero.",
    )
    sustento_impacto: str | None = Field(
        default=None,
        description="Cómo se llegó a ese importe: supuestos, fuentes y cálculo. Opcional.",
    )
    activos: list[int] | None = Field(
        default=None,
        description="Activos de información afectados. Obligatorio en riesgo SI: su impacto "
                    "se ancla en la valoración del activo.",
    )

    estrategia: str | None = Field(default=None, max_length=30)
    justificacion_estrategia: str | None = None
    frecuencia_evaluacion_meses: int | None = Field(default=None, ge=1, le=60)
    observaciones: str | None = None


class RiesgoCrear(RiesgoBase):
    tipo: str = Field(description="Código de la categoría de riesgo, p. ej. OPE o SIC")
    codigo: str | None = Field(
        default=None, max_length=24, description="Si se omite, el sistema lo genera."
    )

    @field_validator("tipo")
    @classmethod
    def validar_tipo(cls, valor: str) -> str:
        """
        Acá solo se comprueba la FORMA del código.

        Que la categoría exista se valida en el servicio, que es quien puede leer el catálogo
        de la entidad. Fijar la lista acá obligaría a tocar código cada vez que la entidad
        cambia su política de riesgos, que es justamente lo que se quería evitar.
        """
        valor = valor.upper().strip()
        if not (2 <= len(valor) <= 4) or not valor.isalpha():
            raise ValueError(
                "El código de la categoría son de dos a cuatro letras, como OPE o SIC."
            )
        return valor


class RiesgoActualizar(BaseModel):
    """Todos los campos son opcionales: solo se modifica lo que se envía."""

    model_config = ConfigDict(extra="forbid")

    nombre: str | None = Field(default=None, min_length=5, max_length=LARGO_NOMBRE)
    descripcion: str | None = None
    causa: str | None = None
    consecuencia: str | None = None
    factor_ro: str | None = None
    tipo_evento: str | None = None
    dimension_si: str | None = None
    categoria: str | None = None
    proceso_id: int | None = None
    subproceso_id: int | None = None
    area_id: int | None = None
    responsable: str | None = None
    correo_responsable: EmailStr | None = None
    responsable_id: int | None = None
    nivel_probabilidad: int | None = Field(default=None, ge=1, le=5)
    nivel_impacto: int | None = Field(default=None, ge=1, le=5)
    impacto_soles: float | None = Field(default=None, ge=0)
    sustento_impacto: str | None = None
    activos: list[int] | None = None
    estrategia: str | None = None
    justificacion_estrategia: str | None = None
    estado: str | None = None
    frecuencia_evaluacion_meses: int | None = Field(default=None, ge=1, le=60)
    observaciones: str | None = None


class ControlResumen(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    nombre: str
    tipo: str
    naturaleza: str
    frecuencia: str
    responsable: str | None = None
    nivel_diseno: float | None = None
    nivel_ejecucion: float | None = None
    solidez: float | None = None
    efectividad: str | None = None
    estado: str
    fecha_ultima_evaluacion: date | None = None


class PlanResumen(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    accion: str
    origen: str
    prioridad: str
    responsable: str | None = None
    fecha_compromiso: date
    avance: float
    estado: str
    dias_restantes: int | None = None
    vencido: bool = False
    replanteos: int = 0
    # Qué control corrige el plan. Vacío cuando la acción consiste en crear uno nuevo.
    control_id: int | None = None


class RiesgoSalida(BaseModel):
    """Riesgo con su valoración calculada. Los campos de cálculo son de solo lectura."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    tipo: str
    nombre: str
    descripcion: str | None = None
    causa: str | None = None
    consecuencia: str | None = None

    factor_ro: str | None = None
    tipo_evento: str | None = None
    dimension_si: str | None = None
    categoria: str | None = None

    proceso_id: int | None = None
    subproceso_id: int | None = None
    # Los nombres, no solo los identificadores: la ficha y el reporte tienen que poder decir
    # a qué tramo pertenece el riesgo sin resolver una segunda consulta por su cuenta.
    proceso_nombre: str | None = None
    subproceso_nombre: str | None = None
    area_id: int | None = None
    responsable: str | None = None
    correo_responsable: str | None = None
    responsable_id: int | None = None
    # Nombre y correo ya resueltos: la pantalla no tiene que saber si vienen de una cuenta
    # vinculada o de un texto escrito a mano.
    responsable_nombre: str | None = None
    responsable_correo: str | None = None

    # ── Valoración inherente ─────────────────────────────────────────────────
    nivel_probabilidad: int
    nivel_impacto: int
    impacto_soles: float | None = None
    sustento_impacto: str | None = None
    score_inherente: float | None = None
    criticidad_inherente: str | None = None
    exposicion_inherente: float | None = None

    # ── Valoración residual ──────────────────────────────────────────────────
    solidez_controles: float | None = None
    efectividad: str | None = None
    probabilidad_residual: float | None = None
    score_residual: float | None = None
    criticidad_residual: str | None = None
    exposicion_residual: float | None = None
    valoracion: str | None = None

    # ── Tratamiento y ciclo ──────────────────────────────────────────────────
    estrategia: str | None = None
    justificacion_estrategia: str | None = None
    estado: str
    fecha_identificacion: date
    fecha_ultima_evaluacion: date | None = None
    fecha_proxima_evaluacion: date | None = None
    frecuencia_evaluacion_meses: int
    aprobado_por: str | None = None
    fecha_aprobacion: date | None = None
    activo: bool
    observaciones: str | None = None


class ActivoAfectado(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    nombre: str
    confidencialidad: int
    integridad: int
    disponibilidad: int
    criticidad: str


class RiesgoDetalle(RiesgoSalida):
    """Riesgo con sus controles y planes de acción, para la vista de detalle."""

    controles: list[ControlResumen] = []
    planes: list[PlanResumen] = []
    activos: list[ActivoAfectado] = []
    # Impacto que sugiere el inventario de activos, solo en riesgo de seguridad
    impacto_por_activo: dict | None = None


class Aprobacion(BaseModel):
    aprobado_por: str = Field(min_length=3, max_length=160)
    observaciones: str | None = None


class Reevaluacion(BaseModel):
    nivel_probabilidad: int = Field(ge=1, le=5)
    nivel_impacto: int = Field(ge=1, le=5)
    impacto_soles: float | None = Field(default=None, ge=0)
    # Si el importe cambia al reevaluar, su memoria de cálculo cambia con él: dejar la anterior
    # sería peor que no tener ninguna, porque explicaría un número que ya no está.
    sustento_impacto: str | None = None
    justificacion: str = Field(min_length=10, description="Sustento del cambio de valoración")
