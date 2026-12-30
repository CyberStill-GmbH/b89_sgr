"""
Proyectos: las iniciativas bajo las que se ejecutan planes de acción.

Por qué existe este módulo y no un texto libre en el plan
─────────────────────────────────────────────────────────
El plan de acción ya admitía declarar su procedencia en `origen`, y ahí cabía escribir
«Proyecto Core Bancario». Funciona para UN plan. Deja de funcionar cuando son doce: cada
quien escribe la cadena a su manera —«Core Bancario», «Proy. Core», «CORE»—, y entonces no
hay forma de preguntar cómo va el proyecto, cuánto de su cartera está vencida, ni qué
riesgos quedan sin tratar si se cancela. El texto libre sirve para decir de dónde salió algo;
no sirve para agrupar ni para agregar.

Lo que este módulo NO hace
──────────────────────────
No convierte al proyecto en un quinto origen del plan. El control, el riesgo, el evento y el
indicador responden «¿qué debilidad trata este plan?». El proyecto responde «¿bajo qué
iniciativa se ejecuta?». Son ejes independientes y el plan lleva los dos. Si el proyecto
reemplazara al vínculo, colgar un plan de un proyecto lo dejaría sin decir qué trata, que es
exactamente la trazabilidad falsa que el módulo de planes evita.

El avance no se declara
───────────────────────
Se deriva de los planes que contiene. Un proyecto al 80 % con sus planes al 30 % es un
reporte que nadie puede sustentar ante el Comité, y si el campo existiera alguien lo llenaría
así. Es el mismo criterio con el que el semáforo de un indicador se calcula en lugar de
teclearse.
"""

from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import codigos
from app.domain.models import PlanAccion, Proyecto, Riesgo, Usuario
from app.modules.catalogos import service as cfg

ESTADOS = ("Planificado", "En ejecución", "En pausa", "Cerrado", "Cancelado")
PRIORIDADES = ("Alta", "Media", "Baja")


def obtener(db: Session, proyecto_id: int) -> Proyecto:
    proyecto = db.get(Proyecto, proyecto_id)
    if proyecto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el proyecto indicado.")
    return proyecto


def por_codigo(db: Session, codigo: str) -> Proyecto:
    proyecto = db.execute(
        select(Proyecto).where(Proyecto.codigo == codigo)
    ).scalar_one_or_none()
    if proyecto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No existe el proyecto «{codigo}».")
    return proyecto


def _validar_taxonomia(datos: dict) -> None:
    estado = datos.get("estado")
    if estado and estado not in ESTADOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"El estado debe ser uno de: {', '.join(ESTADOS)}.",
        )
    prioridad = datos.get("prioridad")
    if prioridad and prioridad not in PRIORIDADES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"La prioridad debe ser una de: {', '.join(PRIORIDADES)}.",
        )


def _validar_fechas(datos: dict, actual: Proyecto | None = None) -> None:
    inicio = datos.get("fecha_inicio", getattr(actual, "fecha_inicio", None))
    fin = datos.get("fecha_fin_prevista", getattr(actual, "fecha_fin_prevista", None))
    if inicio and fin and fin < inicio:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de fin prevista no puede ser anterior a la de inicio.",
        )


def _resolver_responsable(db: Session, datos: dict) -> None:
    """Si se señala una cuenta, el nombre y el correo se leen de ella y no se teclean."""
    if not datos.get("responsable_id"):
        return
    cuenta = db.get(Usuario, datos["responsable_id"])
    if cuenta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la cuenta indicada.")
    if not cuenta.activo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"La cuenta de {cuenta.nombre} está desactivada.",
                "detalles": [
                    "Su nombre seguiría en pantalla y los avisos del proyecto no le "
                    "llegarían a nadie.",
                ],
            },
        )
    # El nombre y el correo se COPIAN de la cuenta, no se borran.
    #
    # Borrarlos parecía más limpio —el dato vive en un sitio— pero rompía el enganche que crea
    # la asignación: ese enganche busca la cuenta por el NOMBRE guardado, que es como funciona
    # para riesgos, controles, planes e indicadores. Sin nombre no había vínculo, y el
    # responsable no veía su proyecto en «Mis pendientes». El síntoma era el peor posible:
    # el sistema decía que no tenía nada asignado a alguien que sí lo tenía.
    datos["responsable"] = cuenta.nombre
    datos["correo_responsable"] = cuenta.correo


def _resolver_patrocinador(db: Session, datos: dict) -> None:
    """Mismo criterio que el responsable: si hay cuenta, el nombre se lee de ella."""
    if not datos.get("patrocinador_id"):
        return
    cuenta = db.get(Usuario, datos["patrocinador_id"])
    if cuenta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la cuenta del patrocinador.")
    datos["patrocinador"] = cuenta.nombre


def _validar_presupuesto(datos: dict, actual: Proyecto | None = None) -> None:
    """
    El monto sólo tiene sentido si hay presupuesto aprobado.

    Guardar un importe con la marca en «no» produce un dato que se contradice a sí mismo, y
    en un reporte al Comité esa contradicción la resuelve quien lo lea, casi siempre mal.
    """
    tiene = datos.get("tiene_presupuesto", getattr(actual, "tiene_presupuesto", False))
    monto = datos.get("presupuesto", getattr(actual, "presupuesto", None))

    if not tiene:
        # Pasar a «sin presupuesto aprobado» limpia el monto en lugar de rechazarlo: es lo
        # que la persona acaba de decir, y conservarlo escondido sería peor.
        datos["presupuesto"] = None
        return
    if monto is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Indica el monto aprobado.",
                "detalles": [
                    "El proyecto declara tener presupuesto aprobado, así que el monto existe "
                    "en alguna parte. Dejarlo vacío deja el dato a medias.",
                ],
            },
        )


def _resolver_riesgos(db: Session, ids: list[int] | None) -> list[Riesgo] | None:
    if ids is None:
        return None
    riesgos: list[Riesgo] = []
    for rid in dict.fromkeys(ids):
        riesgo = db.get(Riesgo, rid)
        if riesgo is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"No existe el riesgo #{rid}."
            )
        riesgos.append(riesgo)
    return riesgos


def crear(db: Session, datos: dict) -> Proyecto:
    _validar_taxonomia(datos)
    _validar_fechas(datos)
    _validar_presupuesto(datos)
    _resolver_responsable(db, datos)
    _resolver_patrocinador(db, datos)
    riesgos = _resolver_riesgos(db, datos.pop("riesgos", None))

    codigo = datos.pop("codigo", None)
    if codigo:
        if db.execute(select(Proyecto).where(Proyecto.codigo == codigo)).scalar_one_or_none():
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Ya existe un proyecto con el código «{codigo}»."
            )
    else:
        codigo = codigos.siguiente_proyecto(db, prefijo=cfg.leer(db, "prefijo_proyecto", "PRY"))

    proyecto = Proyecto(codigo=codigo, **datos)
    if riesgos is not None:
        proyecto.riesgos = riesgos
    db.add(proyecto)
    db.flush()
    return proyecto


TERMINALES = ("Cerrado", "Cancelado")


def _motivo_util(texto: str | None) -> str | None:
    """
    Un motivo de una palabra no es un motivo.

    «ok», «listo», «ya» pasan cualquier validación de «campo obligatorio» y no responden
    nada. El mínimo no garantiza calidad, pero sí que quien escribe tenga que detenerse a
    redactar una frase, que es donde aparece la razón real.
    """
    limpio = (texto or "").strip()
    return limpio if len(limpio) >= 15 else None


def _transicion_terminal(db: Session, proyecto: Proyecto, datos: dict) -> str | None:
    """
    Gobierna la entrada y la salida de los estados terminales.

    Estas dos transiciones son las únicas del tablero que no se pueden hacer arrastrando sin
    más. Cerrar un proyecto dice que la entidad dejó de trabajar en él, y si ese proyecto
    trataba riesgos, esos riesgos quedan sin tratar: la razón importa y no se recupera
    después. Reabrirlo dice que el cierre anterior fue incorrecto, y un cierre incorrecto es
    justo lo que una revisión quiere entender.

    Devuelve la línea que se suma al asiento de auditoría, o nada si no hubo transición.
    """
    nuevo = datos.get("estado")
    if nuevo is None or nuevo == proyecto.estado:
        return None

    # ── Entrada a un estado terminal ─────────────────────────────────────────
    if nuevo in TERMINALES:
        motivo = _motivo_util(datos.get("conclusion"))
        if not motivo:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": f"Explica por qué el proyecto pasa a «{nuevo}».",
                    "detalles": [
                        "No es lo mismo cerrar porque se cumplió el objetivo que cerrar "
                        "porque se quedó sin presupuesto, y si el proyecto trataba riesgos, "
                        "esos riesgos quedan sin tratar."
                        if nuevo == "Cerrado" else
                        "Cancelar deja sin tratar los riesgos que el proyecto atendía. "
                        "Quien lo revise después necesita saber si fue una decisión o un "
                        "abandono.",
                        "Escribe una frase, no una palabra: el motivo es lo que responde la "
                        "pregunta de una revisión meses después.",
                    ],
                },
            )
        datos["conclusion"] = motivo
        if nuevo == "Cerrado":
            _exigir_cartera_cerrada(proyecto)
        datos.setdefault("fecha_cierre_real", date.today())
        return f"Motivo: {motivo}"

    # ── Salida de un estado terminal ─────────────────────────────────────────
    if proyecto.estado in TERMINALES:
        motivo = _motivo_util(datos.pop("motivo_reapertura", None))
        if not motivo:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": (
                        f"Explica por qué el proyecto sale de «{proyecto.estado}» "
                        f"y vuelve a «{nuevo}»."
                    ),
                    "detalles": [
                        "Reabrir dice que el cierre anterior fue incorrecto o que apareció "
                        "trabajo que no se había previsto. Las dos cosas interesan a una "
                        "revisión, y sin el motivo no se distinguen.",
                        "Queda contado en la ficha: un proyecto que se cierra y se reabre "
                        "varias veces no se cerró nunca.",
                    ],
                },
            )
        proyecto.reaperturas += 1
        datos["fecha_cierre_real"] = None
        return f"Reapertura #{proyecto.reaperturas}. Motivo: {motivo}"

    return None


def _exigir_cartera_cerrada(proyecto: Proyecto) -> None:
    """
    Cerrar un proyecto con planes abiertos oculta trabajo pendiente.

    Los planes seguirían vivos y venciendo, pero fuera de la vista de cualquiera que mire la
    cartera cerrada. Cancelar NO exige esto: un proyecto se cancela precisamente cuando
    queda trabajo sin hacer, y pedir que primero se cierre cada plan haría imposible
    registrar la cancelación.
    """
    abiertos = [
        p for p in proyecto.planes if p.estado not in ("Cerrado", "Desestimado")
    ]
    if abiertos:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"El proyecto tiene {len(abiertos)} plan(es) sin cerrar.",
                "detalles": [
                    "Cerrar el proyecto los dejaría vivos pero fuera de la vista de la "
                    "cartera, que es como se pierde el seguimiento de un compromiso.",
                    "Cierra o desestima cada plan primero: "
                    + ", ".join(p.codigo for p in abiertos[:8])
                    + ("…" if len(abiertos) > 8 else ""),
                    "Si el trabajo no se va a hacer, el estado correcto es «Cancelado», que "
                    "no exige la cartera cerrada.",
                ],
            },
        )


def actualizar(db: Session, proyecto_id: int, datos: dict) -> tuple[Proyecto, str | None]:
    proyecto = obtener(db, proyecto_id)
    _validar_taxonomia(datos)
    _validar_fechas(datos, proyecto)
    _validar_presupuesto(datos, proyecto)
    _resolver_responsable(db, datos)
    _resolver_patrocinador(db, datos)

    riesgos = _resolver_riesgos(db, datos.pop("riesgos", None))
    if riesgos is not None:
        proyecto.riesgos = riesgos

    nota = _transicion_terminal(db, proyecto, datos)
    # Fuera de una transición terminal, estos dos campos no se tocan desde el formulario:
    # la conclusión pertenece al cierre y la reapertura la cuenta el sistema.
    if nota is None:
        datos.pop("conclusion", None)
        datos.pop("motivo_reapertura", None)

    for campo, valor in datos.items():
        setattr(proyecto, campo, valor)
    db.flush()
    return proyecto, nota


def listar(
    db: Session,
    *,
    texto: str | None = None,
    estado: str | None = None,
    prioridad: str | None = None,
    responsable_id: int | None = None,
    solo_vencidos: bool = False,
    limite: int = 100,
    desplazamiento: int = 0,
) -> tuple[list[Proyecto], int]:
    consulta = select(Proyecto)
    if texto:
        patron = f"%{texto.strip()}%"
        consulta = consulta.where(
            or_(
                Proyecto.nombre.ilike(patron),
                Proyecto.codigo.ilike(patron),
                Proyecto.descripcion.ilike(patron),
                Proyecto.objetivo.ilike(patron),
            )
        )
    if estado:
        consulta = consulta.where(Proyecto.estado == estado)
    if prioridad:
        consulta = consulta.where(Proyecto.prioridad == prioridad)
    if responsable_id:
        consulta = consulta.where(Proyecto.responsable_id == responsable_id)
    if solo_vencidos:
        consulta = consulta.where(
            Proyecto.fecha_cierre_real.is_(None),
            Proyecto.fecha_fin_prevista.is_not(None),
            Proyecto.fecha_fin_prevista < date.today(),
        )

    total = db.execute(
        select(func.count()).select_from(consulta.subquery())
    ).scalar_one()
    filas = db.execute(
        consulta.order_by(Proyecto.codigo.desc()).limit(limite).offset(desplazamiento)
    ).scalars().all()
    return list(filas), total


def resumen(db: Session) -> dict:
    """
    Estado de la cartera de proyectos.

    El avance y los vencidos se calculan sobre los planes, no sobre un campo declarado, así
    que este resumen no puede desmentir a la vista de detalle.
    """
    proyectos = db.execute(select(Proyecto)).scalars().all()
    vivos = [p for p in proyectos if p.estado not in ("Cerrado", "Cancelado")]
    return {
        "total": len(proyectos),
        "por_estado": {
            estado: sum(1 for p in proyectos if p.estado == estado) for estado in ESTADOS
        },
        "en_curso": len(vivos),
        "vencidos": sum(1 for p in vivos if p.vencido),
        "con_planes_vencidos": sum(1 for p in vivos if p.planes_vencidos),
        "avance_promedio": (
            round(sum(p.avance for p in vivos) / len(vivos), 1) if vivos else 0.0
        ),
        "planes_en_cartera": db.execute(
            select(func.count()).select_from(PlanAccion).where(
                PlanAccion.proyecto_id.is_not(None)
            )
        ).scalar_one(),
        # Separado del avance general a propósito: es lo que la entidad comprometió ante
        # alguien. Si se promediara con las tareas internas, un proyecto podría figurar al
        # 80 % con su único compromiso formal en 20 %.
        "avance_compromisos": (
            round(
                sum(p.avance_compromisos for p in vivos if p.avance_compromisos is not None)
                / max(1, sum(1 for p in vivos if p.avance_compromisos is not None)), 1
            )
            if any(p.avance_compromisos is not None for p in vivos) else None
        ),
        "tareas_pendientes": sum(
            1
            for p in vivos
            for t in p.tareas_sueltas
            if t.estado not in ("Hecha", "Cancelada")
        ) + sum(
            1
            for p in vivos
            for plan in p.planes
            for t in plan.tareas
            if t.estado not in ("Hecha", "Cancelada")
        ),
        "tareas_vencidas": sum(
            1
            for p in vivos
            for t in list(p.tareas_sueltas) + [x for pl in p.planes for x in pl.tareas]
            if t.vencida
        ),
    }


# ═════════════════════════════════════════════════════════════════════════════
# La cartera: qué planes pertenecen al proyecto
# ═════════════════════════════════════════════════════════════════════════════
#
# Se puede armar desde los dos lados y es a propósito. Desde el plan, cuando alguien lo
# registra y ya sabe a qué iniciativa pertenece. Y desde el proyecto, que es el caso real
# más frecuente: la iniciativa nace después, sobre trabajo que ya estaba repartido en planes
# sueltos, y obligar a entrar en cada uno para señalarla es cómo un proyecto termina con la
# mitad de su cartera fuera.


def planes_disponibles(db: Session, proyecto_id: int) -> list[PlanAccion]:
    """
    Planes que se pueden sumar a este proyecto.

    Sólo los que no pertenecen a NINGÚN proyecto. Un plan pertenece a una iniciativa o a
    ninguna: si pudiera estar en dos, su avance contaría dos veces y el avance de los dos
    proyectos dejaría de significar algo.

    Los cerrados y desestimados se excluyen: sumar trabajo terminado a una cartera nueva
    sólo sirve para inflar su avance.
    """
    return list(db.execute(
        select(PlanAccion)
        .where(
            PlanAccion.proyecto_id.is_(None),
            PlanAccion.estado.notin_(("Cerrado", "Cancelado", "Desestimado")),
        )
        .order_by(PlanAccion.codigo)
    ).scalars().all())


def sumar_planes(db: Session, proyecto_id: int, ids: list[int]) -> list[PlanAccion]:
    """Suma planes a la cartera. Devuelve los que efectivamente se movieron."""
    proyecto = obtener(db, proyecto_id)
    if proyecto.estado in TERMINALES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"El proyecto está «{proyecto.estado}».",
                "detalles": [
                    "Sumarle trabajo nuevo a una cartera cerrada la reabriría de hecho sin "
                    "que nadie lo haya decidido. Reábrelo primero, con su motivo.",
                ],
            },
        )

    movidos: list[PlanAccion] = []
    for pid in dict.fromkeys(ids):
        plan = db.get(PlanAccion, pid)
        if plan is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No existe el plan #{pid}.")
        if plan.proyecto_id == proyecto_id:
            continue
        if plan.proyecto_id is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {
                    "error": f"El plan {plan.codigo} ya pertenece a otro proyecto.",
                    "detalles": [
                        "Retíralo de aquél primero. Un plan en dos carteras contaría su "
                        "avance dos veces.",
                    ],
                },
            )
        plan.proyecto_id = proyecto_id
        # El origen sólo se completa si el plan no tenía ninguno: pisar el origen de un plan
        # que ya decía de dónde salió —un hallazgo de auditoría, por ejemplo— borraría el
        # dato que justifica su existencia.
        if not (plan.origen or "").strip():
            plan.origen = f"Proyecto {proyecto.codigo} — {proyecto.nombre}"[:200]
        movidos.append(plan)

    db.flush()
    return movidos


def retirar_plan(db: Session, proyecto_id: int, plan_id: int) -> PlanAccion:
    """
    Saca un plan de la cartera. El plan NO se borra ni se cierra: sigue vivo y sigue
    colgando de lo que trata. Sólo deja de contar en el avance del proyecto.
    """
    proyecto = obtener(db, proyecto_id)
    plan = db.get(PlanAccion, plan_id)
    if plan is None or plan.proyecto_id != proyecto_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Ese plan no está en la cartera del proyecto."
        )
    plan.proyecto_id = None
    # Si su origen era el proyecto, el plan se quedaría sin decir de dónde salió. Se conserva
    # la referencia como texto: el vínculo se retira, el hecho histórico no.
    if plan.origen and plan.origen.startswith(f"Proyecto {proyecto.codigo}"):
        plan.origen = f"Nació del proyecto {proyecto.codigo}, retirado de su cartera"[:200]
    db.flush()
    return plan
