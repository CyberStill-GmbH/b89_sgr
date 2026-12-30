"""
Codificación automática de los registros del sistema.

Cada entidad recibe un código legible y estable, con el formato que la entidad ya usa en
su matriz: los riesgos se numeran por tipo (R-SIC-001, R-REG-001, R-OPE-001) y los controles
se numeran dentro de su riesgo (C-OPE-001.1), de modo que el código diga a qué riesgo
pertenece el control sin necesidad de consultarlo.

El prefijo de cada entidad es un parámetro configurable, así que si la entidad cambia su
nomenclatura no hay que reprogramar nada.
"""
from __future__ import annotations

import re

from fastapi import HTTPException, status

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.models import Control, EventoRiesgo, Kri, PlanAccion, Proyecto, Riesgo


def _maximo_correlativo(codigos: list[str], patron: str) -> int:
    """Mayor correlativo presente en una lista de códigos, según el patrón indicado."""
    mayor = 0
    expresion = re.compile(patron)
    for codigo in codigos:
        coincidencia = expresion.fullmatch(codigo or "")
        if coincidencia:
            mayor = max(mayor, int(coincidencia.group(1)))
    return mayor


def siguiente_riesgo(db: Session, tipo: str, prefijo: str = "R") -> str:
    """Código del próximo riesgo de un tipo dado. Ejemplo: R-SIC-004."""
    tipo = tipo.upper()
    codigos = list(
        db.execute(select(Riesgo.codigo).where(Riesgo.tipo == tipo)).scalars().all()
    )
    correlativo = _maximo_correlativo(codigos, rf"{re.escape(prefijo)}-{tipo}-(\d+)") + 1
    return f"{prefijo}-{tipo}-{correlativo:03d}"


def siguiente_control(db: Session, riesgo: Riesgo, prefijo: str = "C") -> str:
    """
    Código del próximo control de un riesgo. Ejemplo: para R-OPE-002 devuelve C-OPE-002.3.

    El sufijo continúa desde el mayor existente, de modo que dar de baja un control no
    provoca que un control nuevo reutilice su código.
    """
    raiz = riesgo.codigo.split("-", 1)[1] if "-" in riesgo.codigo else riesgo.codigo
    base = f"{prefijo}-{raiz}"
    codigos = list(
        db.execute(select(Control.codigo).where(Control.riesgo_id == riesgo.id)).scalars().all()
    )
    correlativo = _maximo_correlativo(codigos, rf"{re.escape(base)}\.(\d+)") + 1
    return f"{base}.{correlativo}"


def _siguiente_global(db: Session, columna, prefijo: str, ancho: int = 3) -> str:
    codigos = list(db.execute(select(columna)).scalars().all())
    correlativo = _maximo_correlativo(codigos, rf"{re.escape(prefijo)}-(\d+)") + 1
    return f"{prefijo}-{correlativo:0{ancho}d}"


def siguiente_plan(db: Session, prefijo: str = "PA") -> str:
    """Código del próximo plan de acción. Ejemplo: PA-012."""
    return _siguiente_global(db, PlanAccion.codigo, prefijo)


def siguiente_proyecto(db: Session, prefijo: str = "PRY") -> str:
    """Código del próximo proyecto. Ejemplo: PRY-004."""
    return _siguiente_global(db, Proyecto.codigo, prefijo)


def siguiente_evento(db: Session, prefijo: str = "EV") -> str:
    """Código del próximo evento de pérdida. Ejemplo: EV-007."""
    return _siguiente_global(db, EventoRiesgo.codigo, prefijo)


def siguiente_kri(db: Session, prefijo: str = "KRI") -> str:
    """Código del próximo indicador. Ejemplo: KRI-05."""
    return _siguiente_global(db, Kri.codigo, prefijo, ancho=2)


# ═════════════════════════════════════════════════════════════════════════════
# Concurrencia
# ═════════════════════════════════════════════════════════════════════════════


def reintentar_por_codigo(db: Session, operacion, intentos: int = 6):
    """
    Ejecuta una operación que asigna un código, reintentando si otro proceso ganó la carrera.

    El correlativo se obtiene leyendo el mayor existente y sumando uno, así que dos personas
    registrando a la vez leen el mismo número y las dos intentan escribirlo. La restricción de
    unicidad impide el duplicado —nunca hay dos riesgos con el mismo código— pero una de las
    dos operaciones falla, y sin este reintento el usuario perdería su trabajo con un error
    que no explica nada.

    Cada intento va en un punto de guardado propio: al deshacerlo se descarta la fila fallida
    sin abortar el resto de la transacción, que puede traer cambios anteriores válidos.

    `operacion` recibe la sesión y devuelve el objeto creado.
    """
    import random
    import time

    from sqlalchemy.exc import IntegrityError, OperationalError

    for intento in range(1, intentos + 1):
        punto = db.begin_nested()
        try:
            resultado = operacion()
            db.flush()
            punto.commit()
            return resultado
        except (IntegrityError, OperationalError) as error:
            # IntegrityError es el choque de correlativo. OperationalError con «database is
            # locked» es SQLite negándose a escribir porque otra transacción tiene la base:
            # también es una carrera y también se resuelve reintentando.
            if isinstance(error, OperationalError) and "locked" not in str(error).lower():
                punto.rollback()
                raise
            punto.rollback()
            # Espera creciente con un componente aleatorio, para que dos procesos que
            # chocaron no vuelvan a intentarlo en el mismo instante.
            time.sleep(min(0.4, 0.02 * intento) + random.uniform(0, 0.03))
            if intento == intentos:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    {
                        "error": "No se pudo asignar un código único para el registro.",
                        "detalles": [
                            f"Se intentó {intentos} veces y en todas otro usuario tomó el "
                            "mismo correlativo.",
                            "Vuelve a intentarlo: es un choque momentáneo, no un problema "
                            "con los datos que ingresaste.",
                        ],
                    },
                ) from None
            # Se descarta lo leído para que el próximo intento vea el código ya tomado
            db.expire_all()
    return None
