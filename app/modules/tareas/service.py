"""
Tareas: la unidad de ejecución de un plan de acción o de un proyecto.

Las cuatro reglas que gobiernan este módulo
───────────────────────────────────────────
1. Un padre y sólo uno. O la tarea cuelga de un plan, o de un proyecto. Si colgara de los dos,
   su avance contaría dos veces —dentro del plan y suelta en la cartera— y el avance del
   proyecto dejaría de significar algo.

2. El plan que tiene tareas DERIVA su avance de ellas, y deja de admitir reporte manual. Las
   dos vías a la vez producirían una cifra que se contradice consigo misma, y quien la lea
   tendría que adivinar cuál vale.

3. La evidencia se exige tarea por tarea, no siempre. Pedir un archivo para «convocar la
   reunión» enseña a subir cualquier cosa con tal de avanzar, y entonces la evidencia deja de
   probar nada. Cuando el interruptor está encendido, la tarea no se puede dar por hecha sin
   el respaldo cargado.

4. Cerrar el padre exige las tareas resueltas. Cerrar un plan con tareas pendientes las deja
   vivas pero fuera de la vista, que es exactamente lo que el sistema evita al no dejar cerrar
   un proyecto con planes abiertos.
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.models import Evidencia, PlanAccion, Proyecto, Tarea, Usuario

ESTADOS = ("Pendiente", "En curso", "Hecha", "Cancelada")
RESUELTAS = ("Hecha", "Cancelada")


def obtener(db: Session, tarea_id: int) -> Tarea:
    tarea = db.get(Tarea, tarea_id)
    if tarea is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la tarea indicada.")
    return tarea


# ═════════════════════════════════════════════════════════════════════════════
# El avance del plan, derivado de sus tareas
# ═════════════════════════════════════════════════════════════════════════════


def recalcular_avance(db: Session, plan: PlanAccion) -> float:
    """
    Lleva el avance del plan a lo que dicen sus tareas y lo escribe.

    Una tarea vale 0 o 100: no tiene avance parcial a propósito. El porcentaje de una tarea
    suelta es una opinión —«va como al 70 %»— y promediar opiniones produce un número que
    parece medido y no lo está. Lo que se mide es cuántas están hechas.

    Las canceladas no cuentan. Si contaran como no hechas, cancelar una tarea que sobraba
    bajaría el avance del plan; y si contaran como hechas, cancelarlas sería la forma rápida
    de terminar cualquier cosa.
    """
    vivas = [t for t in plan.tareas if t.estado != "Cancelada" and cuenta_en_avance(t)]
    if not vivas:
        return plan.avance          # sin tareas, manda lo que se reportó a mano
    hechas = sum(1 for t in vivas if t.estado == "Hecha")
    plan.avance = round(hechas * 100 / len(vivas), 1)
    return plan.avance


def cuenta_en_avance(tarea) -> bool:
    """
    De las ocurrencias de una tarea periódica, sólo cuenta la del periodo VIGENTE.

    Si contaran todas, una tarea mensual a tres años dejaría el plan clavado cerca de cero
    para siempre: cada mes que pasa añade una unidad más al denominador. Y si no contara
    ninguna, marcar la revisión de este mes no movería nada y nadie la marcaría.

    Las ocurrencias de periodos anteriores no desaparecen: siguen abiertas y vencidas en la
    lista, y cuentan en el cumplimiento de la definición, que es donde ese historial importa.
    """
    if tarea.periodica_id is None:
        return True
    definicion = tarea.periodica
    if definicion is None:
        return True
    return tarea.periodo == periodo_de(date.today(), definicion.frecuencia)


def plan_con_tareas(plan: PlanAccion) -> bool:
    """Si el plan tiene alguna tarea vigente, su avance ya no se teclea."""
    return any(t.estado != "Cancelada" for t in plan.tareas)


# ═════════════════════════════════════════════════════════════════════════════
# Alta y cambios
# ═════════════════════════════════════════════════════════════════════════════


def _resolver_padre(db: Session, datos: dict) -> PlanAccion | Proyecto:
    plan_id = datos.get("plan_id")
    proyecto_id = datos.get("proyecto_id")

    if bool(plan_id) == bool(proyecto_id):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Una tarea cuelga de un plan de acción o de un proyecto, no de ambos.",
                "detalles": [
                    "Si colgara de los dos, su avance contaría dos veces: una dentro del plan "
                    "y otra suelta en la cartera del proyecto.",
                    "Si la tarea pertenece a un plan que ya está en la cartera, basta con "
                    "señalar el plan: el proyecto la ve a través de él.",
                ],
            },
        )

    if plan_id:
        padre = db.get(PlanAccion, plan_id)
        if padre is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el plan indicado.")
        if padre.estado in ("Cerrado", "Cancelado", "Desestimado"):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": f"El plan {padre.codigo} está «{padre.estado}».",
                    "detalles": [
                        "Añadirle trabajo nuevo lo reabriría de hecho sin que nadie lo haya "
                        "decidido, y su avance —que ya está en 100 %— pasaría a estar por "
                        "debajo sin explicación.",
                    ],
                },
            )
        return padre

    padre = db.get(Proyecto, proyecto_id)
    if padre is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el proyecto indicado.")
    if padre.estado in ("Cerrado", "Cancelado"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"El proyecto {padre.codigo} está «{padre.estado}».",
                "detalles": ["Reábrelo primero, con su motivo, antes de sumarle trabajo."],
            },
        )
    return padre


def _resolver_responsable(db: Session, datos: dict) -> None:
    """
    El nombre se COPIA de la cuenta, no se borra.

    El enganche que crea la asignación busca la cuenta por el nombre guardado, así que
    vaciarlo dejaría al responsable sin ver la tarea entre sus pendientes.
    """
    if not datos.get("responsable_id"):
        return
    cuenta = db.get(Usuario, datos["responsable_id"])
    if cuenta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la cuenta indicada.")
    if not cuenta.activo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"La cuenta de {cuenta.nombre} está desactivada y no recibiría los avisos.",
        )
    datos["responsable"] = cuenta.nombre
    datos["correo_responsable"] = cuenta.correo


def crear(db: Session, datos: dict) -> Tarea:
    padre = _resolver_padre(db, datos)
    _resolver_responsable(db, datos)

    if datos.get("estado") and datos["estado"] not in ESTADOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"El estado debe ser uno de: {', '.join(ESTADOS)}.",
        )

    # Se coloca al final de la lista de su padre.
    ultimo = db.execute(
        select(func.max(Tarea.orden)).where(
            Tarea.plan_id == datos.get("plan_id"),
            Tarea.proyecto_id == datos.get("proyecto_id"),
        )
    ).scalar_one_or_none()
    datos.setdefault("orden", (ultimo or 0) + 1)

    tarea = Tarea(**datos)
    db.add(tarea)
    db.flush()
    if isinstance(padre, PlanAccion):
        db.refresh(padre)
        recalcular_avance(db, padre)
    return tarea


def actualizar(db: Session, tarea_id: int, datos: dict) -> Tarea:
    tarea = obtener(db, tarea_id)
    # El padre no se cambia por acá: mover una tarea de un plan a otro cambia el avance de los
    # dos y merece su propia decisión, no un campo más en el formulario de edición.
    datos.pop("plan_id", None)
    datos.pop("proyecto_id", None)
    _resolver_responsable(db, datos)

    nuevo = datos.get("estado")
    if nuevo and nuevo not in ESTADOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"El estado debe ser uno de: {', '.join(ESTADOS)}.",
        )
    if nuevo == "Hecha" and tarea.estado != "Hecha":
        _exigir_evidencia(db, tarea)
        datos.setdefault("fecha_hecha", date.today())
    if nuevo and nuevo != "Hecha":
        datos["fecha_hecha"] = None

    for campo, valor in datos.items():
        setattr(tarea, campo, valor)
    db.flush()

    if tarea.plan is not None:
        db.refresh(tarea.plan)
        recalcular_avance(db, tarea.plan)
    return tarea


def _exigir_evidencia(db: Session, tarea: Tarea) -> None:
    """
    Una tarea marcada como «requiere evidencia» no se da por hecha sin respaldo cargado.

    Se comprueba al cerrar y no al crear porque el respaldo se produce al hacer el trabajo:
    exigirlo antes obligaría a inventar un archivo para poder registrar la tarea.
    """
    if not tarea.requiere_evidencia:
        return
    cuantas = db.execute(
        select(func.count()).select_from(Evidencia).where(
            Evidencia.entidad == "tarea", Evidencia.entidad_id == tarea.id
        )
    ).scalar_one()
    if cuantas:
        return
    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        {
            "error": "Esta tarea exige evidencia para darse por hecha.",
            "detalles": [
                "Adjunta el respaldo que demuestra que se hizo —una captura, un acta, el "
                "correo de conformidad— y vuelve a marcarla.",
                "Si el respaldo no existe ni va a existir, lo honesto es apagar «requiere "
                "evidencia» y dejar constancia de por qué, en lugar de subir cualquier "
                "archivo para poder avanzar.",
            ],
        },
    )


def eliminar(db: Session, tarea_id: int) -> PlanAccion | None:
    """Borra la tarea. Devuelve su plan, si lo tenía, para recalcular después."""
    tarea = obtener(db, tarea_id)
    plan = tarea.plan
    db.delete(tarea)
    db.flush()
    if plan is not None:
        db.refresh(plan)
        recalcular_avance(db, plan)
    return plan


# ═════════════════════════════════════════════════════════════════════════════
# Lo que el padre necesita saber antes de cerrarse
# ═════════════════════════════════════════════════════════════════════════════


def pendientes_del_plan(plan: PlanAccion) -> list[Tarea]:
    """Tareas sin resolver. Si quedan, el plan no se puede cerrar."""
    return [t for t in plan.tareas if t.estado not in RESUELTAS]


# ═════════════════════════════════════════════════════════════════════════════
# Tareas periódicas: la definición genera la ocurrencia de su periodo
# ═════════════════════════════════════════════════════════════════════════════
#
# La ocurrencia NO se crea de golpe para todo el año. Se crea cuando el periodo abre, y la
# siguiente cuando abre la siguiente. Así la lista sólo contiene trabajo que ya toca hacer, y
# el avance del plan no queda hundido por once ocurrencias futuras que nadie podía haber hecho.
#
# Un ciclo que nadie marcó se queda ABIERTO y vencido cuando llega el siguiente. Cerrarlo solo
# como «no ejecutada» sería el sistema tapando un incumplimiento; que se vea es el punto.

MESES_POR_FRECUENCIA = {"mensual": 1, "trimestral": 3, "semestral": 6, "anual": 12}
FRECUENCIAS = ("Mensual", "Trimestral", "Semestral", "Anual")


def periodo_de(fecha: date, frecuencia: str) -> str:
    """
    La etiqueta del periodo al que pertenece una fecha: «2026-03», «2026-T2», «2026-S1», «2026».

    Es lo que identifica una ocurrencia. Dos fechas del mismo periodo dan la misma etiqueta, y
    eso es lo que impide generar dos veces la tarea del mismo mes.
    """
    f = (frecuencia or "mensual").lower()
    if f == "anual":
        return f"{fecha.year}"
    if f == "semestral":
        return f"{fecha.year}-S{1 if fecha.month <= 6 else 2}"
    if f == "trimestral":
        return f"{fecha.year}-T{(fecha.month - 1) // 3 + 1}"
    return f"{fecha.year}-{fecha.month:02d}"


def inicio_del_periodo(fecha: date, frecuencia: str) -> date:
    """El primer día del periodo que contiene esa fecha."""
    f = (frecuencia or "mensual").lower()
    if f == "anual":
        return date(fecha.year, 1, 1)
    if f == "semestral":
        return date(fecha.year, 1 if fecha.month <= 6 else 7, 1)
    if f == "trimestral":
        return date(fecha.year, ((fecha.month - 1) // 3) * 3 + 1, 1)
    return date(fecha.year, fecha.month, 1)


def _sumar_meses(fecha: date, meses: int) -> date:
    total = fecha.month - 1 + meses
    return date(fecha.year + total // 12, total % 12 + 1, 1)


def periodos_pendientes(definicion, hasta_fecha: date | None = None) -> list[str]:
    """
    Los periodos que ya abrieron y todavía no tienen ocurrencia.

    Devuelve también los ANTERIORES al actual que quedaron sin generar —porque el sistema
    estuvo apagado un mes, por ejemplo—. Saltárselos dejaría un hueco silencioso en el
    historial de cumplimiento, y ese historial es lo que se enseña en una revisión.
    """
    hoy_ = hasta_fecha or date.today()
    tope = min(hoy_, definicion.hasta) if definicion.hasta else hoy_
    if definicion.desde > tope:
        return []

    meses = MESES_POR_FRECUENCIA.get((definicion.frecuencia or "mensual").lower(), 1)
    ya = {t.periodo for t in definicion.ocurrencias if t.periodo}

    faltan: list[str] = []
    cursor = inicio_del_periodo(definicion.desde, definicion.frecuencia)
    limite = inicio_del_periodo(tope, definicion.frecuencia)
    while cursor <= limite:
        etiqueta = periodo_de(cursor, definicion.frecuencia)
        if etiqueta not in ya:
            faltan.append(etiqueta)
        cursor = _sumar_meses(cursor, meses)
    return faltan


def generar_ocurrencias(db: Session, definicion=None) -> list[Tarea]:
    """
    Crea las ocurrencias que falten. Si no se indica definición, recorre todas las activas.

    Es idempotente: una ocurrencia por periodo y definición. Correrlo cien veces al día deja el
    mismo resultado que correrlo una vez, que es lo que permite llamarlo desde el vigilante
    periódico y también al abrir la pantalla, sin coordinar quién lo hace.
    """
    from app.domain.models import TareaPeriodica

    definiciones = (
        [definicion] if definicion is not None
        else list(db.execute(
            select(TareaPeriodica).where(TareaPeriodica.activa.is_(True))
        ).scalars().all())
    )

    creadas: list[Tarea] = []
    planes_tocados = set()
    for d in definiciones:
        meses = MESES_POR_FRECUENCIA.get((d.frecuencia or "mensual").lower(), 1)
        for etiqueta in periodos_pendientes(d):
            # La fecha límite se calcula desde el inicio de SU periodo, no desde hoy: una
            # ocurrencia atrasada que se genera tarde tiene que nacer ya vencida, no con
            # plazo nuevo, porque el plazo se venció de verdad.
            arranque = _inicio_desde_etiqueta(etiqueta, d.frecuencia)
            tarea = Tarea(
                titulo=f"{d.titulo} — {etiqueta}",
                descripcion=d.descripcion,
                plan_id=d.plan_id,
                proyecto_id=d.proyecto_id,
                responsable=d.responsable,
                correo_responsable=d.correo_responsable,
                responsable_id=d.responsable_id,
                requiere_evidencia=d.requiere_evidencia,
                fecha_limite=arranque + timedelta(days=max(0, d.dias_de_plazo)),
                periodica_id=d.id,
                periodo=etiqueta,
                orden=len(d.ocurrencias) + len(creadas) + 1,
            )
            db.add(tarea)
            creadas.append(tarea)
            if d.plan_id:
                planes_tocados.add(d.plan_id)
        del meses

    if creadas:
        db.flush()
        from app.domain.models import PlanAccion as _Plan
        for plan_id in planes_tocados:
            plan = db.get(_Plan, plan_id)
            if plan is not None:
                db.refresh(plan)
                recalcular_avance(db, plan)
    return creadas


def _inicio_desde_etiqueta(etiqueta: str, frecuencia: str) -> date:
    """Reconstruye el primer día del periodo a partir de su etiqueta."""
    f = (frecuencia or "mensual").lower()
    if f == "anual":
        return date(int(etiqueta), 1, 1)
    anio, resto = etiqueta.split("-")
    if f == "semestral":
        return date(int(anio), 1 if resto == "S1" else 7, 1)
    if f == "trimestral":
        return date(int(anio), (int(resto[1:]) - 1) * 3 + 1, 1)
    return date(int(anio), int(resto), 1)


def obtener_periodica(db: Session, definicion_id: int):
    from app.domain.models import TareaPeriodica

    definicion = db.get(TareaPeriodica, definicion_id)
    if definicion is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No existe la definición periódica indicada."
        )
    return definicion


def crear_periodica(db: Session, datos: dict):
    from app.domain.models import TareaPeriodica

    _resolver_padre(db, datos)          # mismas reglas de padre que una tarea suelta
    _resolver_responsable(db, datos)

    if (datos.get("frecuencia") or "Mensual") not in FRECUENCIAS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"La frecuencia debe ser una de: {', '.join(FRECUENCIAS)}.",
        )
    if datos.get("hasta") and datos["hasta"] < datos["desde"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de fin del ciclo no puede ser anterior a la de inicio.",
        )

    definicion = TareaPeriodica(**datos)
    db.add(definicion)
    db.flush()
    return definicion


def actualizar_periodica(db: Session, definicion_id: int, datos: dict):
    """
    Cambiar la definición NO reescribe las ocurrencias ya generadas.

    Es deliberado: la revisión de marzo se hizo con el responsable y el plazo que tenía en
    marzo, y reescribirla desde la plantilla falsearía el historial. Los cambios aplican a los
    periodos que todavía no abrieron.
    """
    definicion = obtener_periodica(db, definicion_id)
    _resolver_responsable(db, datos)

    if datos.get("frecuencia") and datos["frecuencia"] not in FRECUENCIAS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"La frecuencia debe ser una de: {', '.join(FRECUENCIAS)}.",
        )
    if datos.get("hasta") and datos["hasta"] < definicion.desde:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de fin del ciclo no puede ser anterior a la de inicio.",
        )

    for campo, valor in datos.items():
        setattr(definicion, campo, valor)
    db.flush()
    return definicion
