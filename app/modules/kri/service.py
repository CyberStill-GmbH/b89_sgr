"""
Indicadores clave de riesgo (KRI).

Un KRI es útil solo si tiene umbrales accionables y se mide con la periodicidad prevista.
El módulo se ocupa de las dos cosas: valida que los umbrales sean coherentes con el
sentido del indicador y calcula cuándo vence la próxima medición, para que el módulo de
notificaciones pueda avisar antes de que el indicador quede sin datos.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import codigos
from app.core.fechas import periodo_de, sumar_meses
from app.domain.models import Kri, MedicionKri
from app.modules.catalogos import service as cfg

SENTIDOS = ("ascendente", "descendente")
SEMAFOROS = ("Verde", "Ámbar", "Rojo")

# Meses que representa cada frecuencia, para calcular el vencimiento de la medición
MESES_POR_FRECUENCIA = {
    "diaria": 0,
    "semanal": 0,
    "mensual": 1,
    "trimestral": 3,
    "semestral": 6,
    "anual": 12,
}


def obtener(db: Session, kri_id: int) -> Kri:
    kri = db.get(Kri, kri_id)
    if kri is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el indicador indicado.")
    return kri


# ─────────────────────────────────────────────────────────────────────────────
# Validación de umbrales
# ─────────────────────────────────────────────────────────────────────────────


def validar_umbrales(datos: dict, existente: Kri | None = None) -> None:
    """
    Verifica que los umbrales estén ordenados según el sentido del indicador.

    En un indicador ascendente (más alto es peor, como el número de incidentes) el orden
    debe ser verde ≤ ámbar ≤ rojo. En uno descendente (más bajo es peor, como la
    disponibilidad) el orden se invierte. Un umbral mal ordenado produce semáforos
    silenciosamente incorrectos, y por eso se rechaza al guardar.
    """
    def valor(campo, defecto=None):
        if campo in datos:
            return datos[campo]
        return getattr(existente, campo, defecto) if existente else defecto

    sentido = (valor("sentido") or "ascendente").lower()
    if sentido not in SENTIDOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El sentido debe ser «ascendente» (más alto es peor) o «descendente» "
            "(más bajo es peor).",
        )

    verde, ambar, rojo = valor("umbral_verde"), valor("umbral_ambar"), valor("umbral_rojo")
    if None in (verde, ambar, rojo):
        return

    if sentido == "ascendente" and not (verde <= ambar <= rojo):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Los umbrales no son coherentes con un indicador ascendente.",
                "esperado": "verde ≤ ámbar ≤ rojo, porque un valor más alto es peor",
                "recibido": {"verde": verde, "ámbar": ambar, "rojo": rojo},
            },
        )
    if sentido == "descendente" and not (verde >= ambar >= rojo):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Los umbrales no son coherentes con un indicador descendente.",
                "esperado": "verde ≥ ámbar ≥ rojo, porque un valor más bajo es peor",
                "recibido": {"verde": verde, "ámbar": ambar, "rojo": rojo},
            },
        )


def crear(db: Session, datos: dict) -> Kri:
    validar_umbrales(datos)
    codigo = datos.pop("codigo", None)
    if codigo:
        if db.execute(select(Kri).where(Kri.codigo == codigo)).scalar_one_or_none():
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Ya existe un indicador con el código «{codigo}»."
            )
    else:
        codigo = codigos.siguiente_kri(db, prefijo=cfg.leer(db, "prefijo_kri", "KRI"))
    kri = Kri(codigo=codigo, **datos)
    db.add(kri)
    db.flush()
    return kri


def actualizar(db: Session, kri: Kri, cambios: dict) -> Kri:
    validar_umbrales(cambios, existente=kri)
    for campo, valor in cambios.items():
        setattr(kri, campo, valor)
    db.flush()
    return kri


# ─────────────────────────────────────────────────────────────────────────────
# Mediciones
# ─────────────────────────────────────────────────────────────────────────────


def registrar_medicion(
    db: Session,
    kri: Kri,
    valor: float,
    fecha: date | None,
    comentario: str | None,
    registrado_por: str,
    periodo: str | None = None,
    sobrescribir: bool = False,
) -> tuple[MedicionKri, str, bool]:
    """
    Registra una medición y devuelve el semáforo resultante.

    El periodo se deriva de la fecha y la frecuencia del indicador, de modo que no se
    puedan cargar dos mediciones del mismo mes por error. El tercer valor devuelto indica
    si el indicador entró en rojo con esta medición, que es lo que dispara la alerta.
    """
    fecha = fecha or date.today()
    if fecha > date.today():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "No se puede registrar una medición con fecha futura.",
        )

    periodo = periodo or periodo_de(fecha, kri.frecuencia)
    existente = db.execute(
        select(MedicionKri).where(MedicionKri.kri_id == kri.id, MedicionKri.periodo == periodo)
    ).scalar_one_or_none()

    if existente and not sobrescribir:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": (
                    f"El indicador {kri.codigo} ya tiene una medición del periodo {periodo} "
                    f"(valor {existente.valor:g}, {existente.estado})."
                ),
                "sugerencia": "Usa sobrescribir=true si necesitas corregirla.",
            },
        )

    semaforo = kri.semaforo(valor)
    estado_anterior = estado_actual(kri)

    if existente:
        existente.valor = valor
        existente.fecha = fecha
        existente.estado = semaforo
        existente.comentario = comentario
        existente.registrado_por = registrado_por
        medicion = existente
    else:
        medicion = MedicionKri(
            kri_id=kri.id,
            periodo=periodo,
            fecha=fecha,
            valor=valor,
            estado=semaforo,
            comentario=comentario,
            registrado_por=registrado_por,
        )
        db.add(medicion)

    db.flush()
    db.refresh(kri)

    # La alerta depende del estado vigente del indicador, no de la medición recién cargada:
    # una medición retroactiva en rojo no debe alertar si la última medición sigue en verde.
    entro_en_rojo = estado_actual(kri) == "Rojo" and estado_anterior != "Rojo"
    return medicion, semaforo, entro_en_rojo


def corregir_medicion(
    db: Session,
    kri: Kri,
    medicion: MedicionKri,
    valor: float,
    comentario: str | None,
    corregido_por: str,
) -> tuple[MedicionKri, str, str]:
    """
    Corrige el valor de una medición ya registrada. Devuelve (medición, antes, después).

    Es una operación distinta de registrar, y por eso tiene su propia función en lugar de
    reutilizar `sobrescribir`:

    · **No cambia el periodo ni la fecha.** Una corrección arregla un número mal tecleado; si
      además se pudiera mover de periodo, dejaría de ser una corrección y sería un borrado y un
      alta encubiertos, sin que el historial lo delate.

    · **No dispara la alerta de rojo.** Corregir un 97 que debía ser 9,7 puede meter el
      indicador en rojo, pero el aviso «entró en rojo» se emite cuando el riesgo se deteriora,
      no cuando alguien arregla una errata de la semana pasada. Lo que sí queda es el rastro.

    · **Recalcula el semáforo.** Un valor nuevo con el estado viejo es la peor combinación
      posible: la tabla diría «Verde» junto a un número que está en rojo, y nadie miraría dos
      veces.
    """
    if valor == medicion.valor:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"La medición ya tiene el valor {valor:g}. No hay nada que corregir.",
        )

    antes = medicion.estado
    medicion.valor = valor
    medicion.estado = kri.semaforo(valor)
    if comentario is not None:
        medicion.comentario = comentario
    # Se conserva quién la registró: el rastro de quién la corrigió va a la pista de auditoría,
    # donde no se puede sobrescribir. Pisar «registrado_por» borraría al primero.
    db.flush()
    db.refresh(kri)
    return medicion, antes, medicion.estado


def ultima_medicion(kri: Kri) -> MedicionKri | None:
    """Medición más reciente. La relación ya viene ordenada por fecha descendente."""
    return kri.mediciones[0] if kri.mediciones else None


def estado_actual(kri: Kri) -> str:
    """
    El semáforo vigente, calculado a partir del valor y de los umbrales de HOY.

    No se lee el estado guardado. La columna `estado` conserva lo que se calculó el día del
    registro, y en cuanto alguien mueve un umbral —o cambia la regla— deja de concordar con lo
    que el indicador declara. Un valor de 94 junto a un umbral rojo de 83 mostrando «Rojo» es
    contradictorio a simple vista, y obliga a recordar que hay un dato guardado detrás.

    El semáforo es una función del valor y de los umbrales: se calcula, no se archiva.
    """
    ultima = ultima_medicion(kri)
    return kri.semaforo(ultima.valor) if ultima else "Sin medición"


def tendencia(kri: Kri) -> str:
    """
    Dirección del indicador comparando las dos últimas mediciones.

    Se expresa en términos de riesgo, no de magnitud: «Deteriora» significa que el
    indicador empeoró, sea que el número haya subido o bajado, según su sentido.
    """
    if len(kri.mediciones) < 2:
        return "Sin tendencia"
    actual, anterior = kri.mediciones[0].valor, kri.mediciones[1].valor
    if actual == anterior:
        return "Estable"
    empeora = actual > anterior if kri.sentido == "ascendente" else actual < anterior
    return "Deteriora" if empeora else "Mejora"


def proxima_medicion(kri: Kri) -> date | None:
    """Fecha en que corresponde la siguiente medición, según la frecuencia declarada."""
    ultima = ultima_medicion(kri)
    if ultima is None:
        return date.today()
    frecuencia = (kri.frecuencia or "mensual").lower()
    if frecuencia == "diaria":
        return date.fromordinal(ultima.fecha.toordinal() + 1)
    if frecuencia == "semanal":
        return date.fromordinal(ultima.fecha.toordinal() + 7)
    meses = MESES_POR_FRECUENCIA.get(frecuencia, 1)
    return sumar_meses(ultima.fecha, meses)


def medicion_vencida(kri: Kri) -> bool:
    proxima = proxima_medicion(kri)
    return bool(proxima and proxima < date.today())


def enriquecer(kri: Kri) -> Kri:
    """
    Adjunta al indicador los datos derivados de sus mediciones.

    Se calculan al momento de la consulta y no se persisten, para que nunca queden
    desincronizados respecto de las mediciones registradas.
    """
    ultima = ultima_medicion(kri)
    kri.valor_actual = ultima.valor if ultima else None
    kri.periodo_actual = ultima.periodo if ultima else None
    kri.fecha_medicion = ultima.fecha if ultima else None
    kri.estado_actual = estado_actual(kri)
    kri.tendencia = tendencia(kri)
    kri.total_mediciones = len(kri.mediciones)
    kri.fecha_proxima_medicion = proxima_medicion(kri)
    kri.medicion_vencida = medicion_vencida(kri)
    return kri


def serie(kri: Kri, limite: int = 24) -> list[dict]:
    """Serie histórica en orden cronológico, lista para graficar."""
    mediciones = sorted(kri.mediciones, key=lambda m: (m.fecha, m.id))[-limite:]
    return [
        {
            # El identificador va en la serie porque la tabla de mediciones necesita a qué
            # apuntar para corregir una. Sin él, la fila se ve y no se puede señalar.
            "id": m.id,
            "periodo": m.periodo,
            "fecha": m.fecha,
            "valor": m.valor,
            # Se calcula con los umbrales vigentes, no se lee el guardado: así la tabla y el
            # gráfico siempre concuerdan con los umbrales que la ficha muestra arriba.
            "estado": kri.semaforo(m.valor),
            "comentario": m.comentario,
            "registrado_por": m.registrado_por,
        }
        for m in mediciones
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Tablero
# ─────────────────────────────────────────────────────────────────────────────


def tablero(db: Session, tipo: str | None = None) -> dict:
    """Estado del conjunto de indicadores, para el tablero de seguimiento."""
    consulta = select(Kri).where(Kri.activo == True)
    if tipo:
        consulta = consulta.where(Kri.tipo == tipo.upper())
    kris = [enriquecer(k) for k in db.execute(consulta).scalars().unique().all()]

    conteo = {"Verde": 0, "Ámbar": 0, "Rojo": 0, "Sin medición": 0}
    for k in kris:
        conteo[k.estado_actual] = conteo.get(k.estado_actual, 0) + 1

    return {
        "total": len(kris),
        "por_estado": conteo,
        "en_alerta": [
            {
                "id": k.id,
                "codigo": k.codigo,
                "nombre": k.nombre,
                "tipo": k.tipo,
                "valor_actual": k.valor_actual,
                "unidad": k.unidad,
                "estado": k.estado_actual,
                "tendencia": k.tendencia,
                "umbral_ambar": k.umbral_ambar,
                "umbral_rojo": k.umbral_rojo,
                "responsable": k.responsable,
                "riesgo_id": k.riesgo_id,
            }
            for k in kris
            if k.estado_actual in ("Ámbar", "Rojo")
        ],
        "mediciones_vencidas": [
            {
                "id": k.id,
                "codigo": k.codigo,
                "nombre": k.nombre,
                "frecuencia": k.frecuencia,
                "ultima_medicion": k.fecha_medicion,
                "vencia": k.fecha_proxima_medicion,
                "responsable": k.responsable,
            }
            for k in kris
            if k.medicion_vencida
        ],
        "deteriorando": [
            {"id": k.id, "codigo": k.codigo, "nombre": k.nombre, "estado": k.estado_actual}
            for k in kris
            if k.tendencia == "Deteriora"
        ],
    }


def en_rojo(db: Session) -> list[Kri]:
    """Indicadores cuya última medición quedó en rojo. Lo usa el vigilante periódico."""
    kris = db.execute(select(Kri).where(Kri.activo == True)).scalars().unique().all()
    return [k for k in kris if estado_actual(k) == "Rojo"]


def sin_medir(db: Session) -> list[Kri]:
    kris = db.execute(select(Kri).where(Kri.activo == True)).scalars().unique().all()
    return [k for k in kris if medicion_vencida(k)]
