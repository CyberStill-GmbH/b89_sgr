"""
Lógica de planes de acción.

Dos reglas de la metodología quedan aquí codificadas y no dependen del criterio del analista:
el plazo de compromiso no puede exceder el que corresponde a la criticidad del riesgo
(3 meses para alto y muy alto, 6 para moderado), y la cantidad de reprogramaciones está
limitada, de modo que un plan no pueda postergarse indefinidamente sin dejar rastro.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import codigos, metodologia
from app.domain.models import (
    AvancePlan, Control, EventoRiesgo, Kri, PlanAccion, Proyecto, Riesgo,
)
from app.modules.catalogos import service as cfg
from app.modules.riesgos import service as riesgos

ESTADOS = ("Pendiente", "En curso", "Ejecutado", "Vencido", "Cerrado", "Cancelado")
PRIORIDADES = ("Baja", "Media", "Alta", "Crítica")
ABIERTOS = ("Pendiente", "En curso", "Ejecutado", "Vencido")


def obtener(db: Session, plan_id: int) -> PlanAccion:
    plan = db.get(PlanAccion, plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el plan de acción indicado.")
    return plan


# ─────────────────────────────────────────────────────────────────────────────
# Estado
# ─────────────────────────────────────────────────────────────────────────────


def estado_calculado(plan: PlanAccion) -> str:
    """
    Estado que corresponde al plan según su avance y sus fechas.

    Los estados terminales (Cerrado, Cancelado) se respetan: solo se cierran mediante
    validación explícita, nunca de forma automática.
    """
    # Con tareas dentro, el avance lo dicen ELLAS. Admitir además el reporte manual dejaría
    # dos fuentes para la misma cifra, y quien la lea tendría que adivinar cuál vale.
    from app.modules.tareas import service as tareas_svc
    if tareas_svc.plan_con_tareas(plan):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"El avance de {plan.codigo} lo determinan sus tareas.",
                "detalles": [
                    "Este plan tiene tareas, así que su porcentaje sale de cuántas están "
                    "hechas. Marca las tareas y el avance se mueve solo.",
                    "Si prefieres reportarlo a mano, elimina las tareas primero: las dos "
                    "vías a la vez producen una cifra que se contradice consigo misma.",
                ],
            },
        )

    if plan.estado in ("Cerrado", "Cancelado"):
        return plan.estado
    if plan.avance >= 100:
        return "Ejecutado"
    if plan.fecha_compromiso < date.today():
        return "Vencido"
    if plan.avance > 0:
        return "En curso"
    return "Pendiente"


def sincronizar_estado(db: Session, plan: PlanAccion) -> PlanAccion:
    plan.estado = estado_calculado(plan)
    db.add(plan)
    return plan


def refrescar_vencidos(db: Session) -> int:
    """
    Marca como vencidos los planes cuya fecha de compromiso ya pasó.

    Pensada para el vigilante periódico del módulo de notificaciones, de modo que el
    tablero muestre el estado real sin depender de que alguien abra cada plan.
    """
    planes = db.execute(
        select(PlanAccion).where(
            PlanAccion.estado.in_(("Pendiente", "En curso")),
            PlanAccion.fecha_compromiso < date.today(),
            PlanAccion.fecha_cierre_real.is_(None),
        )
    ).scalars().all()
    for plan in planes:
        plan.estado = "Vencido"
        db.add(plan)
    if planes:
        db.commit()
    return len(planes)


# ─────────────────────────────────────────────────────────────────────────────
# Validaciones
# ─────────────────────────────────────────────────────────────────────────────


def validar_plazo(db: Session, riesgo: Riesgo | None, fecha_compromiso: date) -> str | None:
    """
    Verifica el plazo contra el que corresponde a la criticidad del riesgo.

    Devuelve una advertencia cuando el plazo excede el máximo metodológico. No bloquea:
    hay situaciones legítimas de plazo mayor, pero deben quedar visibles y justificadas.
    """
    if riesgo is None:
        return None
    if fecha_compromiso < date.today():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de compromiso no puede ser anterior a hoy.",
        )
    limite = riesgos.plazo_sugerido(riesgo)
    if fecha_compromiso > limite:
        nivel = riesgo.criticidad_residual or riesgo.criticidad_inherente
        meses = metodologia.plazo_tratamiento(nivel or metodologia.NIVEL_BAJO)
        return (
            f"El plazo excede el máximo metodológico: un riesgo {str(nivel).lower()} admite "
            f"{meses} mes(es), es decir hasta el {limite:%d/%m/%Y}. "
            "Registra la justificación en el plan."
        )
    return None


def validar_taxonomia(datos: dict) -> None:
    if datos.get("prioridad") and datos["prioridad"] not in PRIORIDADES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Prioridad no válida. Valores admitidos: {', '.join(PRIORIDADES)}.",
        )
    if datos.get("estado") and datos["estado"] not in ESTADOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Estado no válido. Valores admitidos: {', '.join(ESTADOS)}.",
        )


def prioridad_sugerida(riesgo: Riesgo | None) -> str:
    """Prioridad que corresponde a la criticidad del riesgo tratado."""
    if riesgo is None:
        return "Media"
    nivel = riesgo.criticidad_residual or riesgo.criticidad_inherente
    return {
        metodologia.NIVEL_MUY_ALTO: "Crítica",
        metodologia.NIVEL_ALTO: "Alta",
        metodologia.NIVEL_MODERADO: "Media",
        metodologia.NIVEL_BAJO: "Baja",
    }.get(nivel or "", "Media")


# ─────────────────────────────────────────────────────────────────────────────
# Alta y modificación
# ─────────────────────────────────────────────────────────────────────────────


def resolver_vinculo(db: Session, datos: dict) -> tuple[Riesgo | None, Control | None]:
    """
    Determina a qué control y a qué riesgo pertenece el plan.

    Un plan de acción trata la debilidad de un control concreto, así que el control es el
    vínculo natural y el riesgo se deriva de él: no tiene sentido pedir las dos cosas y
    arriesgarse a que queden contradiciéndose.

    Se admite un plan colgado solo del riesgo para un caso real: cuando la acción consiste
    en **crear un control que todavía no existe**, no hay control al que asociarlo.

    Y se admite colgarlo de un **evento de pérdida** o de un **indicador**, que es de donde
    salen buena parte de los planes reales: ocurre algo o un KRI se pone en rojo, se analiza la
    causa y de ahí nace la acción correctiva.

    Por último se admite el **plan libre**: uno que no cuelga de nada de la matriz. Existen y no
    son excepciones raras —un hallazgo de auditoría interna, una observación de la SBS, un
    compromiso asumido en el Comité, un proyecto que arrastra acciones de control—. Obligar a
    colgarlos de un control cualquiera para que el sistema los admita produce trazabilidad
    falsa: un plan atribuido a algo que no lo originó es peor que un plan sin atribuir, porque
    la primera versión parece correcta.

    Un plan libre exige declarar **de dónde salió** en `origen`. Es lo único que se pide en
    lugar del vínculo, y es lo que responde la pregunta de una revisión.
    """
    evento = db.get(EventoRiesgo, datos["evento_id"]) if datos.get("evento_id") else None
    if datos.get("evento_id") and evento is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el evento indicado.")

    control = db.get(Control, datos["control_id"]) if datos.get("control_id") else None
    if datos.get("control_id") and control is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el control indicado.")

    riesgo = db.get(Riesgo, datos["riesgo_id"]) if datos.get("riesgo_id") else None
    if datos.get("riesgo_id") and riesgo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el riesgo indicado.")

    if control is not None:
        if riesgo is not None and riesgo.id != control.riesgo_id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": "El control indicado no pertenece al riesgo indicado.",
                    "detalles": [
                        f"El control {control.codigo} mitiga el riesgo #{control.riesgo_id}, "
                        f"no el #{riesgo.id}.",
                        "Basta con indicar el control: el riesgo se deriva de él.",
                    ],
                },
            )
        # El riesgo se toma del control, que es la fuente de verdad del vínculo
        riesgo = control.riesgo
        datos["riesgo_id"] = control.riesgo_id

    if evento is not None:
        # El riesgo sale del evento si no vino por otra vía: un evento se registró contra un
        # riesgo de la matriz, y ese es el que el plan trata.
        if riesgo is None and evento.riesgo_id:
            riesgo = evento.riesgo
            datos["riesgo_id"] = evento.riesgo_id
        datos.setdefault("origen", None)
        if not datos.get("origen"):
            datos["origen"] = "Evento de pérdida"

    kri = db.get(Kri, datos["kri_id"]) if datos.get("kri_id") else None
    if datos.get("kri_id") and kri is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el indicador indicado.")

    if kri is not None:
        # El riesgo sale del indicador si no vino por otra vía: un KRI vigila un riesgo de la
        # matriz, y ese es el que el plan trata.
        if riesgo is None and kri.riesgo_id:
            riesgo = db.get(Riesgo, kri.riesgo_id)
            datos["riesgo_id"] = kri.riesgo_id
        if not datos.get("origen"):
            datos["origen"] = "Indicador en alerta"

    # El proyecto es un eje APARTE: dice bajo qué iniciativa se ejecuta el plan, no qué
    # debilidad trata. Por eso no cuenta como vínculo y no exime de declarar la procedencia.
    # Lo que sí hace es responderla solo: si el plan no cuelga de nada de la matriz, el
    # nombre del proyecto ES de dónde salió, y escribirlo a mano sería pedir dos veces el
    # mismo dato —y admitir que se escriba distinto cada vez, que es lo que hace inútil un
    # texto libre para agrupar.
    proyecto = db.get(Proyecto, datos["proyecto_id"]) if datos.get("proyecto_id") else None
    if datos.get("proyecto_id") and proyecto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el proyecto indicado.")
    if proyecto is not None and not (datos.get("origen") or "").strip():
        datos["origen"] = f"Proyecto {proyecto.codigo} — {proyecto.nombre}"[:200]

    sin_vinculo = control is None and riesgo is None and evento is None and kri is None
    if sin_vinculo and not (datos.get("origen") or "").strip():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Indica de dónde nace el plan.",
                "detalles": [
                    "Lo habitual es asociarlo al control cuya debilidad corrige.",
                    "También puede colgar de un riesgo, de un evento de pérdida o de un "
                    "indicador en alerta.",
                    "Si nace de un proyecto, señálalo en «proyecto_id» y el origen se "
                    "completa solo con su código y nombre.",
                    "Y puede ser libre —un hallazgo de auditoría, una observación de la SBS, "
                    "un compromiso del Comité—: en ese caso escribe en «origen» de dónde "
                    "salió. Un plan sin vínculo y sin origen no se puede sustentar ante una "
                    "revisión.",
                ],
            },
        )
    return riesgo, control


def crear(db: Session, datos: dict) -> tuple[PlanAccion, str | None]:
    validar_taxonomia(datos)

    riesgo, control = resolver_vinculo(db, datos)

    advertencia = validar_plazo(db, riesgo, datos["fecha_compromiso"])

    codigo = datos.pop("codigo", None)
    if codigo:
        if db.execute(select(PlanAccion).where(PlanAccion.codigo == codigo)).scalar_one_or_none():
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Ya existe un plan con el código «{codigo}»."
            )
    else:
        codigo = codigos.siguiente_plan(db, prefijo=cfg.leer(db, "prefijo_plan", "PA"))

    if not datos.get("prioridad"):
        datos["prioridad"] = prioridad_sugerida(riesgo)
    if not datos.get("fecha_inicio"):
        datos["fecha_inicio"] = date.today()
    if not datos.get("origen"):
        datos["origen"] = (
            "Debilidad de control" if control is not None else "Evaluación de riesgos"
        )

    plan = PlanAccion(codigo=codigo, **datos)
    db.add(plan)
    db.flush()
    sincronizar_estado(db, plan)

    if riesgo and riesgo.estado in ("Identificado", "Evaluado"):
        riesgo.estado = "En tratamiento"
        db.add(riesgo)

    return plan, advertencia


def actualizar(db: Session, plan: PlanAccion, cambios: dict) -> tuple[PlanAccion, str | None]:
    validar_taxonomia(cambios)
    if plan.estado in ("Cerrado", "Cancelado"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El plan {plan.codigo} está {plan.estado.lower()}: no admite modificaciones.",
        )

    advertencia = None
    if "fecha_compromiso" in cambios:
        advertencia = validar_plazo(db, plan.riesgo, cambios["fecha_compromiso"])

    for campo, valor in cambios.items():
        setattr(plan, campo, valor)
    db.flush()
    sincronizar_estado(db, plan)
    return plan, advertencia


# ─────────────────────────────────────────────────────────────────────────────
# Avance y reprogramación
# ─────────────────────────────────────────────────────────────────────────────


def registrar_avance(
    db: Session,
    plan: PlanAccion,
    avance: float,
    comentario: str | None,
    registrado_por: str,
    nueva_fecha: date | None = None,
) -> tuple[AvancePlan, str | None]:
    """
    Registra un reporte de avance y, opcionalmente, una reprogramación.

    Cada reporte queda como asiento independiente en la bitácora del plan, con el avance
    anterior y el nuevo, de modo que se pueda reconstruir la evolución completa.
    """
    if plan.estado in ("Cerrado", "Cancelado"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El plan {plan.codigo} está {plan.estado.lower()}: no admite nuevos avances.",
        )
    if avance < plan.avance:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"El avance no puede retroceder: el plan ya registra {plan.avance:g} %. "
            "Si hubo un error, corrígelo mediante una modificación justificada.",
        )

    advertencia = None
    registro = AvancePlan(
        plan_id=plan.id,
        avance_anterior=plan.avance,
        avance_nuevo=avance,
        comentario=comentario,
        registrado_por=registrado_por,
        fecha_compromiso_anterior=plan.fecha_compromiso,
    )

    if nueva_fecha and nueva_fecha != plan.fecha_compromiso:
        maximo = int(cfg.leer_numero(db, "max_replanteos_plan", 2))
        if plan.replanteos >= maximo:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {
                    "error": (
                        f"El plan {plan.codigo} ya se reprogramó {plan.replanteos} vez/veces, "
                        f"que es el máximo admitido ({maximo})."
                    ),
                    "sugerencia": (
                        "Elévalo al Comité de Riesgos o cancélalo y formula un plan nuevo, "
                        "para que la postergación quede documentada."
                    ),
                },
            )
        if nueva_fecha < date.today():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "La nueva fecha de compromiso no puede ser anterior a hoy.",
            )
        advertencia = validar_plazo(db, plan.riesgo, nueva_fecha)
        registro.fecha_compromiso_nueva = nueva_fecha
        plan.fecha_compromiso = nueva_fecha
        plan.replanteos += 1

    plan.avance = avance
    if avance >= 100 and plan.fecha_cierre_real is None:
        plan.fecha_cierre_real = date.today()

    db.add_all([registro, plan])
    db.flush()
    sincronizar_estado(db, plan)
    return registro, advertencia


def _actualizar_estado_del_riesgo(db: Session, plan: PlanAccion) -> None:
    """
    Lleva el riesgo a Monitoreado cuando deja de tener planes abiertos.

    Se invoca tanto al cerrar como al cancelar un plan: en ambos casos el plan deja de
    estar abierto, y el riesgo no debe quedar indefinidamente «En tratamiento» si ya no
    hay ninguna acción pendiente.
    """
    riesgo = plan.riesgo
    if riesgo is None or riesgo.estado != "En tratamiento":
        return
    abiertos = [p for p in riesgo.planes if p.id != plan.id and p.estado in ABIERTOS]
    if not abiertos:
        riesgo.estado = "Monitoreado"
        db.add(riesgo)


def validar_cierre(
    db: Session, plan: PlanAccion, validado_por: str, conclusion: str
) -> PlanAccion:
    """Cierra el plan tras verificar su ejecución. Solo procede al 100 % de avance."""
    if plan.estado == "Cerrado":
        raise HTTPException(status.HTTP_409_CONFLICT, f"El plan {plan.codigo} ya está cerrado.")
    if plan.estado == "Cancelado":
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"El plan {plan.codigo} está cancelado: no se puede cerrar."
        )
    if plan.avance < 100:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El plan registra {plan.avance:g} % de avance. Solo se cierra al completar el 100 %.",
        )

    # Con tareas dentro, el 100 % ya implica que todas están hechas; pero una tarea puede
    # quedar «En curso» sin bajar el avance si otra se canceló justo antes. Se comprueba
    # igual: cerrar el plan dejaría esas tareas vivas y fuera de la vista de cualquiera.
    from app.modules.tareas import service as tareas_svc
    pendientes = tareas_svc.pendientes_del_plan(plan)
    if pendientes:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"El plan tiene {len(pendientes)} tarea(s) sin resolver.",
                "detalles": [
                    "Márcalas como hechas o canceladas antes de cerrar: "
                    + ", ".join(t.titulo[:40] for t in pendientes[:5])
                    + ("…" if len(pendientes) > 5 else ""),
                ],
            },
        )

    plan.estado = "Cerrado"
    plan.validado_por = validado_por
    plan.fecha_validacion = date.today()
    plan.conclusion = conclusion
    if plan.fecha_cierre_real is None:
        plan.fecha_cierre_real = date.today()
    db.add(plan)
    db.flush()
    _actualizar_estado_del_riesgo(db, plan)
    return plan


def cancelar(db: Session, plan: PlanAccion, motivo: str) -> PlanAccion:
    if plan.estado in ("Cerrado", "Cancelado"):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"El plan {plan.codigo} ya está {plan.estado.lower()}."
        )
    plan.estado = "Cancelado"
    plan.conclusion = f"Cancelado: {motivo}"
    db.add(plan)
    db.flush()
    _actualizar_estado_del_riesgo(db, plan)
    return plan


def por_vencer(db: Session, dias: int | None = None) -> list[PlanAccion]:
    """Planes abiertos cuyo compromiso vence dentro del plazo de aviso configurado."""
    from app.core.fechas import sumar_meses  # noqa: F401  (se mantiene la simetría de imports)

    if dias is None:
        dias = int(cfg.leer_numero(db, "dias_aviso_plan", 15))
    limite = date.fromordinal(date.today().toordinal() + dias)
    return list(
        db.execute(
            select(PlanAccion)
            .where(
                PlanAccion.estado.in_(("Pendiente", "En curso")),
                PlanAccion.fecha_compromiso >= date.today(),
                PlanAccion.fecha_compromiso <= limite,
            )
            .order_by(PlanAccion.fecha_compromiso)
        ).scalars().all()
    )
