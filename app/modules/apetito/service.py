"""
Apetito y tolerancia de pérdida.

El sistema maneja dos límites que conviene no confundir, porque responden preguntas
distintas:

*Apetito por score* — clasifica **cada riesgo** de la matriz. Es un umbral sobre el score
residual y vive en los parámetros, junto a los umbrales de criticidad.

*Apetito de pérdida* — es el límite del **conjunto**: cuánta pérdida operacional acumulada
está dispuesta a asumir la entidad en un ejercicio. El Comité lo aprueba como un porcentaje
del patrimonio efectivo al cierre del año, y ese porcentaje y esa base cambian cada año.

Este módulo se ocupa del segundo. Guarda una declaración por año en lugar de un parámetro
que se sobrescribe, porque el apetito de un ejercicio es el que rige para las pérdidas de
ese ejercicio: sin la historia, una revisión posterior no podría explicar por qué una
pérdida se consideró aceptable cuando ocurrió.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.models import DeclaracionApetito, EventoRiesgo
from app.modules.catalogos import service as cfg

DENTRO = "Dentro del apetito"
SOBRE_APETITO = "Sobre el apetito"
SOBRE_TOLERANCIA = "Sobre la tolerancia"
SIN_DECLARAR = "Sin declarar"


def anio_actual() -> int:
    return date.today().year


# ─────────────────────────────────────────────────────────────────────────────
# Consulta
# ─────────────────────────────────────────────────────────────────────────────


def obtener(db: Session, anio: int) -> DeclaracionApetito | None:
    return db.execute(
        select(DeclaracionApetito).where(DeclaracionApetito.anio == anio)
    ).scalar_one_or_none()


def exigir(db: Session, anio: int) -> DeclaracionApetito:
    declaracion = obtener(db, anio)
    if declaracion is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {
                "error": f"No hay una declaración de apetito aprobada para {anio}.",
                "detalles": [
                    "El Comité debe aprobar el patrimonio efectivo del cierre y los "
                    "porcentajes de apetito y tolerancia del ejercicio.",
                ],
            },
        )
    return declaracion


def vigente(db: Session) -> DeclaracionApetito | None:
    """
    Declaración que rige hoy.

    Es la del año en curso. Si todavía no se aprobó, se devuelve la más reciente anterior
    y quien consulte lo sabrá porque su año no coincide con el actual: es preferible operar
    con el apetito del ejercicio pasado señalando el desfase, que quedarse sin referencia.
    """
    del_anio = obtener(db, anio_actual())
    if del_anio is not None:
        return del_anio
    return db.execute(
        select(DeclaracionApetito).order_by(DeclaracionApetito.anio.desc())
    ).scalars().first()


def historia(db: Session) -> list[DeclaracionApetito]:
    return list(db.execute(
        select(DeclaracionApetito).order_by(DeclaracionApetito.anio.desc())
    ).scalars().all())


# ─────────────────────────────────────────────────────────────────────────────
# Validación y alta
# ─────────────────────────────────────────────────────────────────────────────


def validar(datos: dict, existente: DeclaracionApetito | None = None) -> None:
    def valor(campo, defecto=None):
        if campo in datos:
            return datos[campo]
        return getattr(existente, campo, defecto) if existente else defecto

    problemas: list[str] = []

    anio = valor("anio")
    if anio is not None and not 2000 <= int(anio) <= anio_actual() + 5:
        problemas.append(
            f"El año {anio} está fuera de un rango razonable "
            f"(2000 a {anio_actual() + 5})."
        )

    monto = valor("monto_base")
    if monto is not None and monto <= 0:
        problemas.append("El monto base debe ser mayor que cero.")

    apetito = valor("apetito_pct")
    tolerancia = valor("tolerancia_pct")
    for etiqueta, pct in (("apetito", apetito), ("tolerancia", tolerancia)):
        if pct is not None and not 0 < pct <= 100:
            problemas.append(
                f"El porcentaje de {etiqueta} debe estar entre 0 y 100; se recibió {pct}."
            )
    if apetito is not None and tolerancia is not None and apetito > tolerancia:
        problemas.append(
            f"El apetito ({apetito} %) no puede superar la tolerancia ({tolerancia} %): "
            "la tolerancia es el límite máximo, y el apetito el nivel deseado por debajo de él."
        )

    if problemas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": "La declaración de apetito tiene inconsistencias.", "detalles": problemas},
        )


def crear(db: Session, datos: dict) -> DeclaracionApetito:
    validar(datos)
    if obtener(db, datos["anio"]) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"Ya existe una declaración para {datos['anio']}.",
                "detalles": [
                    "Modifícala en lugar de crear otra: por año hay una sola declaración "
                    "vigente, y su historial de cambios queda en la pista de auditoría.",
                ],
            },
        )
    declaracion = DeclaracionApetito(**datos)
    db.add(declaracion)
    db.flush()
    return declaracion


def actualizar(
    db: Session, declaracion: DeclaracionApetito, cambios: dict
) -> DeclaracionApetito:
    cambios.pop("anio", None)   # el año identifica la declaración y no se cambia
    validar(cambios, existente=declaracion)
    for campo, valor_nuevo in cambios.items():
        setattr(declaracion, campo, valor_nuevo)
    db.flush()
    return declaracion


def sugerencia(db: Session) -> dict:
    """
    Valores de partida para declarar un año nuevo.

    Toma los porcentajes de los parámetros y la base del año anterior, si existe: casi
    siempre los porcentajes se mantienen y lo que cambia es el patrimonio efectivo.
    """
    anterior = db.execute(
        select(DeclaracionApetito)
        .where(DeclaracionApetito.anio < anio_actual())
        .order_by(DeclaracionApetito.anio.desc())
    ).scalars().first()

    return {
        "anio": anio_actual(),
        "base_calculo": (
            anterior.base_calculo if anterior else "Patrimonio efectivo al cierre del año"
        ),
        "monto_base": anterior.monto_base if anterior else None,
        "apetito_pct": (
            anterior.apetito_pct if anterior
            else cfg.leer_numero(db, "apetito_perdida_pct", 0.45)
        ),
        "tolerancia_pct": (
            anterior.tolerancia_pct if anterior
            else cfg.leer_numero(db, "tolerancia_perdida_pct", 0.65)
        ),
        "referencia": (
            f"Declaración de {anterior.anio}: base S/ {anterior.monto_base:,.2f}, "
            f"apetito {anterior.apetito_pct} %, tolerancia {anterior.tolerancia_pct} %"
        ) if anterior else "No hay declaraciones anteriores.",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Consumo del apetito
# ─────────────────────────────────────────────────────────────────────────────


def perdida_del_anio(db: Session, anio: int) -> tuple[float, int]:
    """Pérdida neta acumulada y número de eventos ocurridos en el ejercicio."""
    fila = db.execute(
        select(func.sum(EventoRiesgo.perdida_neta), func.count(EventoRiesgo.id)).where(
            EventoRiesgo.fecha_ocurrencia.is_not(None),
            EventoRiesgo.fecha_ocurrencia >= date(anio, 1, 1),
            EventoRiesgo.fecha_ocurrencia <= date(anio, 12, 31),
        )
    ).one()
    return round(fila[0] or 0, 2), fila[1] or 0


def consumo(db: Session, anio: int | None = None) -> dict:
    """
    Cuánto del apetito se ha consumido en el ejercicio.

    Es la cifra que el Comité necesita ver: no cuánto se perdió en términos absolutos, sino
    qué proporción del límite que él mismo aprobó ya está usada, y si la pérdida acumulada
    cruzó el apetito o la tolerancia.
    """
    anio = anio or anio_actual()
    perdida, eventos = perdida_del_anio(db, anio)
    declaracion = obtener(db, anio)

    if declaracion is None:
        return {
            "anio": anio,
            "declarado": False,
            "perdida_acumulada": perdida,
            "eventos": eventos,
            "estado": SIN_DECLARAR,
            "advertencia": (
                f"No hay apetito de pérdida aprobado para {anio}, así que la pérdida "
                f"acumulada de S/ {perdida:,.2f} no se puede contrastar contra ningún límite."
            ),
        }

    apetito = declaracion.apetito_soles
    tolerancia = declaracion.tolerancia_soles

    if perdida > tolerancia:
        estado = SOBRE_TOLERANCIA
    elif perdida > apetito:
        estado = SOBRE_APETITO
    else:
        estado = DENTRO

    return {
        "anio": anio,
        "declarado": True,
        "base_calculo": declaracion.base_calculo,
        "monto_base": declaracion.monto_base,
        "apetito_pct": declaracion.apetito_pct,
        "tolerancia_pct": declaracion.tolerancia_pct,
        "apetito_soles": apetito,
        "tolerancia_soles": tolerancia,
        "perdida_acumulada": perdida,
        "eventos": eventos,
        "consumo_del_apetito_pct": round(perdida / apetito * 100, 1) if apetito else None,
        "consumo_de_la_tolerancia_pct": (
            round(perdida / tolerancia * 100, 1) if tolerancia else None
        ),
        "margen_hasta_el_apetito": round(apetito - perdida, 2),
        "margen_hasta_la_tolerancia": round(tolerancia - perdida, 2),
        "estado": estado,
        "aprobado_por": declaracion.aprobado_por,
        "fecha_aprobacion": declaracion.fecha_aprobacion,
        "acta": declaracion.acta,
        "lectura": {
            DENTRO: (
                "La pérdida acumulada está dentro del apetito aprobado. No requiere "
                "decisión del Comité."
            ),
            SOBRE_APETITO: (
                "La pérdida acumulada superó el apetito pero no la tolerancia. Corresponde "
                "informar al Comité y reforzar los controles de los riesgos que se están "
                "materializando."
            ),
            SOBRE_TOLERANCIA: (
                "La pérdida acumulada superó la tolerancia aprobada. Excede el límite que "
                "el Comité fijó para el ejercicio y exige una decisión formal."
            ),
        }[estado],
    }


def serie_historica(db: Session) -> list[dict]:
    """Apetito, tolerancia y pérdida efectiva de cada ejercicio declarado."""
    filas = []
    for declaracion in historia(db):
        perdida, eventos = perdida_del_anio(db, declaracion.anio)
        apetito = declaracion.apetito_soles
        filas.append({
            "anio": declaracion.anio,
            "base_calculo": declaracion.base_calculo,
            "monto_base": declaracion.monto_base,
            "apetito_pct": declaracion.apetito_pct,
            "tolerancia_pct": declaracion.tolerancia_pct,
            "apetito_soles": apetito,
            "tolerancia_soles": declaracion.tolerancia_soles,
            "perdida_acumulada": perdida,
            "eventos": eventos,
            "consumo_del_apetito_pct": round(perdida / apetito * 100, 1) if apetito else None,
            "excedio_apetito": perdida > apetito,
            "excedio_tolerancia": perdida > declaracion.tolerancia_soles,
            "aprobado_por": declaracion.aprobado_por,
            "fecha_aprobacion": declaracion.fecha_aprobacion,
            "acta": declaracion.acta,
        })
    return filas
