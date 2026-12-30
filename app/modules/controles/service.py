"""
Lógica de controles.

La evaluación de un control es el punto donde la metodología se vuelve operativa: seis
variables de diseño y tres de ejecución producen la solidez del control, y la solidez del
conjunto de controles de un riesgo determina su riesgo residual. Por eso toda evaluación
termina propagándose al riesgo mediante `riesgos.service.recalcular`.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import codigos, metodologia
from app.core.fechas import sumar_meses
from app.domain.models import Control, Riesgo
from app.modules.catalogos import service as cfg
from app.modules.riesgos import service as riesgos

ESTADOS = ("Vigente", "En implementación", "Suspendido", "Obsoleto")


def obtener(db: Session, control_id: int) -> Control:
    control = db.get(Control, control_id)
    if control is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el control indicado.")
    return control


def validar_taxonomia(datos: dict) -> None:
    problemas: list[str] = []
    if datos.get("tipo") and datos["tipo"] not in metodologia.TIPOS_CONTROL:
        problemas.append(
            f"El tipo «{datos['tipo']}» no es válido. "
            f"Valores admitidos: {', '.join(metodologia.TIPOS_CONTROL)}."
        )
    if datos.get("naturaleza") and datos["naturaleza"] not in metodologia.NATURALEZA_CONTROL:
        problemas.append(
            f"La naturaleza «{datos['naturaleza']}» no es válida. "
            f"Valores admitidos: {', '.join(metodologia.NATURALEZA_CONTROL)}."
        )
    if datos.get("frecuencia") and datos["frecuencia"] not in metodologia.FRECUENCIAS:
        problemas.append(
            f"La frecuencia «{datos['frecuencia']}» no es válida. "
            f"Valores admitidos: {', '.join(metodologia.FRECUENCIAS)}."
        )
    if datos.get("estado") and datos["estado"] not in ESTADOS:
        problemas.append(
            f"El estado «{datos['estado']}» no es válido. Valores admitidos: {', '.join(ESTADOS)}."
        )
    if problemas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": "La clasificación del control no es válida.", "detalles": problemas},
        )


def crear(db: Session, riesgo: Riesgo, datos: dict) -> Control:
    validar_taxonomia(datos)

    codigo = datos.pop("codigo", None)
    if codigo:
        if db.execute(select(Control).where(Control.codigo == codigo)).scalar_one_or_none():
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Ya existe un control con el código «{codigo}»."
            )
    else:
        codigo = codigos.siguiente_control(
            db, riesgo, prefijo=cfg.leer(db, "prefijo_control", "C")
        )

    control = Control(codigo=codigo, riesgo_id=riesgo.id, **datos)
    db.add(control)
    db.flush()
    calcular(db, control)
    riesgos.recalcular(db, riesgo)
    return control


def actualizar(db: Session, control: Control, cambios: dict) -> Control:
    validar_taxonomia(cambios)
    for campo, valor in cambios.items():
        setattr(control, campo, valor)
    db.flush()
    calcular(db, control)
    riesgos.recalcular_por_control(db, control)
    return control


# ─────────────────────────────────────────────────────────────────────────────
# Evaluación
# ─────────────────────────────────────────────────────────────────────────────


def calcular(db: Session, control: Control) -> Control:
    """
    Recalcula diseño, ejecución, solidez y efectividad del control.

    Si falta calificar alguna variable, el nivel correspondiente queda sin determinar,
    igual que en la matriz original: no se inventa un promedio con datos incompletos.
    """
    control.nivel_diseno = metodologia.nivel_diseno(control.variables_diseno)
    control.nivel_ejecucion = metodologia.nivel_ejecucion(control.variables_ejecucion)
    control.solidez = metodologia.solidez_control(control.nivel_diseno, control.nivel_ejecucion)
    control.efectividad = metodologia.nivel_efectividad(control.solidez)
    db.add(control)
    return control


def evaluar(db: Session, control: Control, calificaciones: dict, evaluado_por: str) -> Control:
    """Registra una evaluación completa del control y la propaga al riesgo."""
    for campo, valor in calificaciones.items():
        if valor is not None:
            setattr(control, campo, valor)

    calcular(db, control)

    if control.solidez is None:
        faltantes = _variables_faltantes(control)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "La evaluación está incompleta: no se puede determinar la solidez.",
                "faltan_calificar": faltantes,
                "nota": (
                    "Las nueve variables (seis de diseño y tres de ejecución) deben tener "
                    "calificación para obtener la solidez del control."
                ),
            },
        )

    control.fecha_ultima_evaluacion = date.today()
    control.evaluado_por = evaluado_por
    meses = int(cfg.leer_numero(db, "frecuencia_evaluacion_control_meses", 6))
    control.fecha_proxima_evaluacion = sumar_meses(date.today(), meses)

    db.add(control)
    db.flush()
    riesgos.recalcular_por_control(db, control)
    return control


def _variables_faltantes(control: Control) -> dict[str, list[str]]:
    faltan_diseno = [
        metodologia.ETIQUETAS_DISENO[clave]
        for clave, valor in control.variables_diseno.items()
        if valor is None
    ]
    faltan_ejecucion = [
        metodologia.ETIQUETAS_EJECUCION[clave]
        for clave, valor in control.variables_ejecucion.items()
        if valor is None
    ]
    return {"diseno": faltan_diseno, "ejecucion": faltan_ejecucion}


def detalle_evaluacion(control: Control) -> dict:
    """Desglose de la evaluación, mostrando el aporte ponderado de cada variable."""
    def desglose(variables: dict, pesos: dict, etiquetas: dict) -> list[dict]:
        return [
            {
                "variable": etiquetas[clave],
                "calificacion": variables[clave],
                "peso": pesos[clave],
                "aporte": (
                    round(variables[clave] * pesos[clave], 2)
                    if variables[clave] is not None else None
                ),
            }
            for clave in pesos
        ]

    return {
        "codigo": control.codigo,
        "diseno": {
            "variables": desglose(
                control.variables_diseno, metodologia.PESOS_DISENO, metodologia.ETIQUETAS_DISENO
            ),
            "nivel": control.nivel_diseno,
        },
        "ejecucion": {
            "variables": desglose(
                control.variables_ejecucion,
                metodologia.PESOS_EJECUCION,
                metodologia.ETIQUETAS_EJECUCION,
            ),
            "nivel": control.nivel_ejecucion,
        },
        "solidez": control.solidez,
        "efectividad": control.efectividad,
        "formula": "(nivel de diseño + nivel de ejecución) / 2",
        "fecha_ultima_evaluacion": control.fecha_ultima_evaluacion,
        "fecha_proxima_evaluacion": control.fecha_proxima_evaluacion,
        "faltan_calificar": _variables_faltantes(control) if control.solidez is None else None,
    }


