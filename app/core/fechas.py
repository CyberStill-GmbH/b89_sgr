"""
Fechas del sistema: cálculo de plazos y zona horaria.

El almacenamiento sigue siendo UTC y no se toca: es lo correcto y además evita que un cambio
de zona altere retroactivamente lo ya registrado. Lo que se corrige es la **presentación**.

El defecto era este: la base guarda instantes UTC sin marca de zona, la API los devolvía tal
cual —«2026-07-28T20:00:00», sin Z ni desplazamiento— y JavaScript interpreta una cadena de
fecha y hora sin desplazamiento como hora **local**. El resultado es que la pantalla mostraba
las 20:00 cuando en Lima eran las 15:00: cinco horas de más, en la dirección equivocada.

La corrección tiene dos partes. La primera es declarar la zona de la entidad como parámetro,
para que no quede supuesta. La segunda es que todo lo que se muestra —pantallas, reportes de
Word, libros de Excel— se formatee en esa zona, y no en la del equipo de quien mira: en una
entidad supervisada, la hora de un asiento de auditoría no puede depender de cómo tenga
configurado el reloj el usuario que abre la pantalla.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone

from app.core.config import settings


# ─────────────────────────────────────────────────────────────────────────────
# Cálculo de plazos
# ─────────────────────────────────────────────────────────────────────────────


def sumar_meses(desde: date, meses: int) -> date:
    """
    Suma meses calendario a una fecha, ajustando el día cuando el mes de llegada es más corto.

    Sin el ajuste, sumar un mes al 31 de enero daría una fecha inexistente. Se usa para los
    plazos del ciclo —reevaluación de riesgos, próxima evaluación de controles, revisiones de
    seguimiento— donde «dentro de tres meses» significa el mismo día del mes, no noventa días.
    """
    if desde is None:
        return None   # type: ignore[return-value]
    total = desde.month - 1 + int(meses)
    anio = desde.year + total // 12
    mes = total % 12 + 1
    dia = min(desde.day, calendar.monthrange(anio, mes)[1])
    return date(anio, mes, dia)


def periodo_de(momento: date, frecuencia: str | None) -> str:
    """
    Etiqueta del periodo al que corresponde una fecha, según la frecuencia de medición.

    Es lo que impide registrar dos mediciones del mismo periodo para un indicador: dos
    lecturas tomadas el 3 y el 27 de julio pertenecen ambas a «2026-07» en un indicador
    mensual, y la segunda debe reemplazar a la primera y no sumarse a ella.

    Las etiquetas se eligieron para que no se confundan entre sí al leerlas: la semana lleva
    W, el trimestre T y el semestre S.
    """
    if momento is None:
        momento = date.today()
    clave = (frecuencia or "Mensual").strip().lower()

    if clave == "diaria":
        return momento.strftime("%Y-%m-%d")
    if clave == "semanal":
        anio, semana, _ = momento.isocalendar()
        return f"{anio}-W{semana:02d}"
    if clave == "trimestral":
        return f"{momento.year}-T{(momento.month - 1) // 3 + 1}"
    if clave == "semestral":
        return f"{momento.year}-S{1 if momento.month <= 6 else 2}"
    if clave == "anual":
        return str(momento.year)
    # Mensual, permanente y cualquier otra: el mes es la unidad más habitual
    return momento.strftime("%Y-%m")


# ─────────────────────────────────────────────────────────────────────────────
# Zona horaria
# ─────────────────────────────────────────────────────────────────────────────

# Perú no aplica horario de verano, así que su desplazamiento es constante. Se conserva como
# respaldo por si la base de zonas horarias no está disponible: en Windows no viene con el
# sistema y depende del paquete «tzdata», y el sistema no puede quedarse sin poder mostrar
# una hora por eso.
RESPALDO_LIMA = timezone(timedelta(hours=-5), "America/Lima")


def zona() -> timezone:
    """Zona horaria de la entidad, según el parámetro de configuración."""
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(settings.ZONA_HORARIA)   # type: ignore[return-value]
    except Exception:  # noqa: BLE001
        return RESPALDO_LIMA


def desplazamiento_horas() -> float:
    """Desplazamiento respecto de UTC, en horas, en este momento."""
    ahora_local = datetime.now(zona())
    delta = ahora_local.utcoffset() or timedelta(0)
    return delta.total_seconds() / 3600


def a_local(momento: datetime | None) -> datetime | None:
    """
    Traduce un instante UTC de la base a la hora de la entidad.

    Acepta valores con y sin zona: los de la base vienen sin ella y se interpretan como UTC,
    que es como se guardaron.
    """
    if momento is None:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(zona())


def texto_local(momento: datetime | None, formato: str = "%d/%m/%Y %H:%M") -> str:
    """Instante formateado en la hora de la entidad, listo para mostrarse."""
    local = a_local(momento)
    return "—" if local is None else local.strftime(formato)


def ahora_local() -> datetime:
    """Momento actual en la hora de la entidad. Para fechar un documento que se emite."""
    return datetime.now(zona())

