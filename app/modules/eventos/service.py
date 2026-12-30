"""
Base de datos de eventos de pérdida.

Es el registro de lo que efectivamente ocurrió, y cumple dos funciones distintas: sirve
para el reporte regulatorio y realimenta la matriz, porque un riesgo que se materializa
con frecuencia tiene una probabilidad mal estimada. Por eso el módulo no solo almacena:
también señala cuándo la evidencia empírica contradice la valoración vigente.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import codigos, metodologia
from app.domain.models import EventoRiesgo, Riesgo
from app.modules.catalogos import service as cfg

# «Descartado» es el estado de un evento que se aparta de la gestión: un duplicado, o algo
# que al analizarlo resultó no ser un evento de pérdida. No se borra, porque un evento que
# desaparece de una base que alimenta el reporte regulatorio es peor que uno marcado como
# descartado: el segundo se puede explicar.
ESTADOS = ("Registrado", "En análisis", "Subsanado", "Cerrado", "Descartado")
# Estados a los que NO se llega por la edición genérica: cada uno tiene su endpoint con su
# permiso y su requisito (causa raíz / sustento). Ver `actualizar`.
ESTADOS_TERMINALES = ("Cerrado", "Descartado")
SEVERIDADES = ("Baja", "Media", "Alta", "Crítica")


def obtener(db: Session, evento_id: int) -> EventoRiesgo:
    evento = db.get(EventoRiesgo, evento_id)
    if evento is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el evento indicado.")
    return evento


# ─────────────────────────────────────────────────────────────────────────────
# Cálculo y clasificación
# ─────────────────────────────────────────────────────────────────────────────


def severidad_por_importe(db: Session, perdida: float) -> str:
    """
    Severidad del evento a partir de su pérdida neta.

    Reutiliza los rangos de impacto económico de la metodología, de modo que un evento y
    un riesgo con el mismo importe se clasifiquen igual y las cifras sean comparables.
    """
    criticidad = metodologia.criticidad_por_importe(perdida)
    return {
        metodologia.NIVEL_BAJO: "Baja",
        metodologia.NIVEL_MODERADO: "Media",
        metodologia.NIVEL_ALTO: "Alta",
        metodologia.NIVEL_MUY_ALTO: "Crítica",
    }.get(criticidad, "Baja")


def calcular(db: Session, evento: EventoRiesgo) -> EventoRiesgo:
    """Recalcula la pérdida neta y la severidad derivada."""
    evento.perdida_neta = round((evento.perdida_bruta or 0) - (evento.recuperacion or 0), 2)
    evento.severidad = severidad_por_importe(db, evento.perdida_neta)
    db.add(evento)
    return evento


def validar(datos: dict, existente: EventoRiesgo | None = None) -> None:
    """Verifica la coherencia de fechas, importes y taxonomía del evento."""
    problemas: list[str] = []

    def valor(campo, defecto=None):
        if campo in datos:
            return datos[campo]
        return getattr(existente, campo, defecto) if existente else defecto

    ocurrencia = valor("fecha_ocurrencia")
    descubrimiento = valor("fecha_descubrimiento")
    contabilizacion = valor("fecha_contabilizacion")
    cierre = valor("fecha_cierre")

    if ocurrencia and ocurrencia > date.today():
        problemas.append("La fecha de ocurrencia no puede estar en el futuro.")
    if ocurrencia and descubrimiento and descubrimiento < ocurrencia:
        problemas.append(
            "La fecha de descubrimiento no puede ser anterior a la de ocurrencia."
        )
    if descubrimiento and contabilizacion and contabilizacion < descubrimiento:
        problemas.append(
            "La fecha de contabilización no puede ser anterior a la de descubrimiento."
        )
    if cierre and descubrimiento and cierre < descubrimiento:
        problemas.append("La fecha de cierre no puede ser anterior a la de descubrimiento.")

    bruta = valor("perdida_bruta", 0) or 0
    recuperacion = valor("recuperacion", 0) or 0
    if recuperacion > bruta:
        problemas.append(
            f"La recuperación (S/ {recuperacion:,.2f}) no puede superar la pérdida bruta "
            f"(S/ {bruta:,.2f}). Si se recuperó más de lo perdido, revisa el registro."
        )

    tipo_evento = valor("tipo_evento")
    if tipo_evento and tipo_evento not in metodologia.TIPOS_EVENTO:
        problemas.append(
            f"La categoría «{tipo_evento}» no pertenece a las siete categorías admitidas."
        )
    factor = valor("factor_ro")
    if factor and factor not in metodologia.FACTORES_RO:
        problemas.append(f"El factor «{factor}» no pertenece al catálogo.")
    estado = valor("estado")
    if estado and estado not in ESTADOS:
        problemas.append(f"Estado no válido. Valores admitidos: {', '.join(ESTADOS)}.")

    if problemas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": "El registro del evento tiene inconsistencias.", "detalles": problemas},
        )


# ─────────────────────────────────────────────────────────────────────────────
# Alta y modificación
# ─────────────────────────────────────────────────────────────────────────────


def crear(db: Session, datos: dict) -> tuple[EventoRiesgo, list[str]]:
    validar(datos)

    riesgo = db.get(Riesgo, datos["riesgo_id"]) if datos.get("riesgo_id") else None
    if datos.get("riesgo_id") and riesgo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el riesgo indicado.")

    codigo = datos.pop("codigo", None)
    if codigo:
        if db.execute(
            select(EventoRiesgo).where(EventoRiesgo.codigo == codigo)
        ).scalar_one_or_none():
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Ya existe un evento con el código «{codigo}»."
            )
    else:
        codigo = codigos.siguiente_evento(db, prefijo=cfg.leer(db, "prefijo_evento", "EV"))

    # Si el evento hereda la clasificación de su riesgo, se completa sola.
    if riesgo:
        datos.setdefault("tipo", riesgo.tipo)
        datos.setdefault("factor_ro", riesgo.factor_ro)
        datos.setdefault("tipo_evento", riesgo.tipo_evento)
        datos.setdefault("proceso_id", riesgo.proceso_id)
        datos.setdefault("area_id", riesgo.area_id)

    datos.pop("severidad", None)  # se deriva del importe, no se declara
    evento = EventoRiesgo(codigo=codigo, **datos)
    db.add(evento)
    db.flush()
    calcular(db, evento)

    return evento, alertas_de_frecuencia(db, riesgo)


def actualizar(db: Session, evento: EventoRiesgo, cambios: dict) -> EventoRiesgo:
    if evento.estado == "Cerrado" and "estado" not in cambios:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El evento {evento.codigo} está cerrado. Reábrelo antes de modificarlo.",
        )

    # Los estados terminales NO se alcanzan por la edición genérica (CWE-285/CWE-840): cada uno
    # tiene su endpoint, con su permiso y su requisito propios. «Cerrado» exige `evento:cerrar`
    # y causa raíz (POST /{id}/cerrar); «Descartado» exige `evento:desestimar` con sustento.
    # Admitirlos por el PATCH —que solo pide `evento:editar`— saltaba ambos controles.
    estado_pedido = cambios.get("estado")
    if estado_pedido in ESTADOS_TERMINALES and estado_pedido != evento.estado:
        destino = ("POST /api/eventos/{id}/cerrar (requiere evento:cerrar y causa raíz)"
                   if estado_pedido == "Cerrado"
                   else "la opción de desestimar (requiere evento:desestimar y sustento)")
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            {
                "error": f"No se puede dejar el evento en «{estado_pedido}» desde esta pantalla.",
                "detalles": [f"Usa {destino}."],
            },
        )
    validar(cambios, existente=evento)
    cambios.pop("severidad", None)
    for campo, valor in cambios.items():
        setattr(evento, campo, valor)
    db.flush()
    calcular(db, evento)
    return evento


def cerrar(
    db: Session, evento: EventoRiesgo, causa_raiz: str, leccion: str | None
) -> EventoRiesgo:
    """
    Cierra el evento exigiendo el análisis de causa raíz.

    El cierre sin causa raíz es la forma más común de perder el valor de la base de
    eventos: queda el importe pero no el aprendizaje.
    """
    if evento.estado == "Cerrado":
        raise HTTPException(status.HTTP_409_CONFLICT, f"El evento {evento.codigo} ya está cerrado.")
    evento.causa_raiz = causa_raiz
    if leccion:
        evento.leccion_aprendida = leccion
    evento.estado = "Cerrado"
    evento.fecha_cierre = date.today()
    db.add(evento)
    return evento


# ─────────────────────────────────────────────────────────────────────────────
# Realimentación a la matriz
# ─────────────────────────────────────────────────────────────────────────────


def alertas_de_frecuencia(db: Session, riesgo: Riesgo | None) -> list[str]:
    """
    Compara la frecuencia observada con la probabilidad estimada del riesgo.

    Si en los últimos doce meses el riesgo se materializó más veces de lo que su nivel de
    probabilidad admite, la estimación quedó desactualizada y conviene reevaluar.
    """
    if riesgo is None:
        return []

    desde = date(date.today().year - 1, date.today().month, 1)
    ocurrencias = db.execute(
        select(func.count(EventoRiesgo.id)).where(
            EventoRiesgo.riesgo_id == riesgo.id,
            EventoRiesgo.fecha_ocurrencia.is_not(None),
            EventoRiesgo.fecha_ocurrencia >= desde,
        )
    ).scalar_one()

    # Máximo de ocurrencias anuales que admite cada nivel de la escala de probabilidad
    techo_anual = {1: 0.25, 2: 0.5, 3: 1, 4: 4, 5: 999}
    limite = techo_anual.get(riesgo.nivel_probabilidad, 999)

    alertas: list[str] = []
    if ocurrencias > limite:
        alertas.append(
            f"El riesgo {riesgo.codigo} registra {ocurrencias} evento(s) en los últimos doce "
            f"meses, pero su probabilidad está estimada como "
            f"«{metodologia.etiqueta_probabilidad(riesgo.nivel_probabilidad)}» "
            f"({metodologia.ESCALA_PROBABILIDAD[riesgo.nivel_probabilidad - 1].criterio.lower()}). "
            "Conviene reevaluar la probabilidad."
        )

    perdida_acumulada = db.execute(
        select(func.sum(EventoRiesgo.perdida_neta)).where(EventoRiesgo.riesgo_id == riesgo.id)
    ).scalar_one() or 0
    if riesgo.impacto_soles and perdida_acumulada > riesgo.impacto_soles:
        alertas.append(
            f"La pérdida acumulada del riesgo {riesgo.codigo} (S/ {perdida_acumulada:,.2f}) "
            f"supera el impacto estimado (S/ {riesgo.impacto_soles:,.2f}). "
            "Conviene revisar la estimación de impacto."
        )
    return alertas


def resumen_por_riesgo(db: Session, riesgo_id: int) -> dict:
    """Historial de materialización de un riesgo, para la vista de detalle."""
    filas = db.execute(
        select(
            func.count(EventoRiesgo.id),
            func.sum(EventoRiesgo.perdida_bruta),
            func.sum(EventoRiesgo.recuperacion),
            func.sum(EventoRiesgo.perdida_neta),
            func.max(EventoRiesgo.fecha_ocurrencia),
        ).where(EventoRiesgo.riesgo_id == riesgo_id)
    ).one()
    return {
        "eventos": filas[0] or 0,
        "perdida_bruta": round(filas[1] or 0, 2),
        "recuperacion": round(filas[2] or 0, 2),
        "perdida_neta": round(filas[3] or 0, 2),
        "ultima_ocurrencia": filas[4],
    }
