"""
Lógica de la matriz de riesgos.

`recalcular` es el corazón del módulo: toma la solidez del conjunto de controles vigentes
del riesgo, la pasa por el motor metodológico y deja escritos el riesgo inherente, el
residual y la valoración. Cualquier cambio en un riesgo o en sus controles debe terminar
llamando a esta función, de modo que la matriz nunca quede con cifras desactualizadas.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import Select, func, select, case
from sqlalchemy.orm import Session

from app.core import codigos, metodologia
from app.core.fechas import sumar_meses
from app.domain.models import ActivoInformacion, Control, PlanAccion, Riesgo
from app.modules.catalogos import service as cfg

ESTADOS = (
    "Identificado", "En evaluación", "Evaluado", "En tratamiento", "Monitoreado", "Cerrado",
)


# ─────────────────────────────────────────────────────────────────────────────
# Recálculo
# ─────────────────────────────────────────────────────────────────────────────



def controles_vigentes(riesgo: Riesgo) -> list:
    """Controles con evaluación completa que están en vigor."""
    return [
        c for c in riesgo.controles
        if c.activo and c.estado == "Vigente" and c.solidez is not None
    ]


def agregacion_de_controles(
    riesgo: Riesgo, modo: str | None = None, por_tipo: bool | None = None
) -> dict:
    """
    Cómo se combinan los controles del riesgo y cuánto mitigan.

    Devuelve la solidez equivalente del conjunto —comparable con la de un control
    individual— y la mitigación que corresponde a la probabilidad y al impacto por
    separado, según el tipo de cada control.

    El modo y el reparto por tipo son parámetros de la entidad; si no se indican, se usan
    los vigentes.
    """
    vigentes = controles_vigentes(riesgo)
    if not vigentes:
        return {
            "solidez": None, "mitigacion_probabilidad": None, "mitigacion_impacto": None,
            "modo": modo or metodologia.AGREGACION_DEFECTO, "controles": [],
        }

    solideces = [c.solidez for c in vigentes]
    modo = modo or metodologia.AGREGACION_DEFECTO

    if por_tipo:
        sobre_p, sobre_i = metodologia.separar_por_efecto(
            [(c.tipo, c.solidez) for c in vigentes]
        )
        mit_p = metodologia.mitigacion_del_conjunto(sobre_p, modo) or 0.0
        mit_i = metodologia.mitigacion_del_conjunto(sobre_i, modo) or 0.0
    else:
        # Modo heredado: todo el conjunto actúa sobre la probabilidad
        mit_p = metodologia.mitigacion_del_conjunto(solideces, modo) or 0.0
        mit_i = 0.0

    return {
        "solidez": metodologia.solidez_equivalente(solideces, modo),
        "mitigacion_probabilidad": mit_p,
        "mitigacion_impacto": mit_i,
        "modo": modo,
        "por_tipo": bool(por_tipo),
        "controles": [
            {"codigo": c.codigo, "tipo": c.tipo, "solidez": c.solidez,
             "efecto": "probabilidad" if c.tipo in metodologia.TIPOS_PREVENTIVOS
                       else "impacto"}
            for c in vigentes
        ],
    }


def recalcular_matriz(db: Session) -> dict:
    """
    Vuelve a valorar todos los riesgos con la calibración vigente.

    Cambiar un umbral, el modo de escala o el factor de mitigación altera la
    clasificación de la matriz entera: si no se recalcula, las pantallas siguen
    mostrando criticidades calculadas con reglas que ya no están en vigor. Devuelve
    el detalle de lo que cambió, para dejar constancia en la pista de auditoría.
    """
    riesgos = db.execute(select(Riesgo).where(Riesgo.activo == True)).scalars().unique().all()

    cambios: list[dict] = []
    for riesgo in riesgos:
        antes = (riesgo.score_inherente, riesgo.criticidad_inherente,
                 riesgo.score_residual, riesgo.criticidad_residual, riesgo.valoracion)
        recalcular(db, riesgo)
        despues = (riesgo.score_inherente, riesgo.criticidad_inherente,
                   riesgo.score_residual, riesgo.criticidad_residual, riesgo.valoracion)
        if antes != despues:
            cambios.append({
                "codigo": riesgo.codigo,
                "nombre": riesgo.nombre,
                "score_inherente": {"antes": antes[0], "ahora": despues[0]},
                "criticidad_inherente": {"antes": antes[1], "ahora": despues[1]},
                "score_residual": {"antes": antes[2], "ahora": despues[2]},
                "criticidad_residual": {"antes": antes[3], "ahora": despues[3]},
                "valoracion": {"antes": antes[4], "ahora": despues[4]},
            })

    db.flush()
    return {
        "riesgos_revisados": len(riesgos),
        "riesgos_con_cambios": len(cambios),
        "cambios": cambios,
    }


def recalcular(db: Session, riesgo: Riesgo, marcar_evaluacion: bool = False) -> Riesgo:
    """
    Recalcula la valoración completa del riesgo y la deja escrita en el registro.

    Con `marcar_evaluacion` se actualizan además las fechas del ciclo de evaluación,
    que es lo apropiado cuando el recálculo proviene de una evaluación explícita y no
    de un efecto colateral.
    """
    umbrales = cfg.umbrales(db)
    apetito, tolerancia = cfg.apetito_tolerancia(db)

    agregado = agregacion_de_controles(
        riesgo, cfg.modo_agregacion(db), cfg.efecto_por_tipo(db)
    )

    escala_p, escala_i = cfg.escalas(db)
    calculo = metodologia.evaluar_riesgo(
        nivel_probabilidad=riesgo.nivel_probabilidad,
        nivel_impacto=riesgo.nivel_impacto,
        solidez_controles=agregado["solidez"],
        impacto_soles=riesgo.impacto_soles,
        umbrales=umbrales,
        apetito=apetito,
        tolerancia=tolerancia,
        modo_escala=cfg.modo_escala(db),
        factor_mitigacion=cfg.factor_mitigacion(db),
        mitigacion_probabilidad=agregado["mitigacion_probabilidad"],
        mitigacion_impacto=agregado["mitigacion_impacto"],
        escala_probabilidad=escala_p,
        escala_impacto=escala_i,
    )

    riesgo.score_inherente = calculo.score_inherente
    riesgo.criticidad_inherente = calculo.criticidad_inherente
    riesgo.exposicion_inherente = calculo.exposicion_inherente
    riesgo.solidez_controles = calculo.solidez_controles
    riesgo.efectividad = calculo.efectividad
    riesgo.probabilidad_residual = calculo.probabilidad_residual
    riesgo.score_residual = calculo.score_residual
    riesgo.criticidad_residual = calculo.criticidad_residual
    riesgo.exposicion_residual = calculo.exposicion_residual
    riesgo.valoracion = calculo.valoracion

    if marcar_evaluacion:
        riesgo.fecha_ultima_evaluacion = date.today()
        riesgo.fecha_proxima_evaluacion = sumar_meses(
            date.today(), riesgo.frecuencia_evaluacion_meses
        )
        if riesgo.estado == "Identificado":
            riesgo.estado = "Evaluado"

    db.add(riesgo)
    return riesgo


def recalcular_por_control(db: Session, control: Control) -> Riesgo:
    """Propaga al riesgo el efecto de un cambio en uno de sus controles."""
    riesgo = control.riesgo or db.get(Riesgo, control.riesgo_id)
    db.refresh(riesgo)
    return recalcular(db, riesgo)


def plazo_sugerido(riesgo: Riesgo) -> date:
    """Fecha límite sugerida para el tratamiento, según la criticidad vigente."""
    nivel = riesgo.criticidad_residual or riesgo.criticidad_inherente or metodologia.NIVEL_BAJO
    if nivel in ("—", "Sin evaluar"):
        nivel = riesgo.criticidad_inherente or metodologia.NIVEL_BAJO
    return sumar_meses(date.today(), metodologia.plazo_tratamiento(nivel))


# ─────────────────────────────────────────────────────────────────────────────
# Consultas
# ─────────────────────────────────────────────────────────────────────────────


def consulta_base(
    tipo: str | None = None,
    proceso_id: int | None = None,
    area_id: int | None = None,
    criticidad: str | None = None,
    valoracion: str | None = None,
    estado: str | None = None,
    factor_ro: str | None = None,
    responsable: str | None = None,
    texto: str | None = None,
    solo_activos: bool = True,
    solo_sin_controles: bool = False,
    solo_vencidos: bool = False,
) -> Select:
    """Arma la consulta de la matriz con los filtros habituales de trabajo."""
    consulta = select(Riesgo)
    if solo_activos:
        consulta = consulta.where(Riesgo.activo == True)
    if tipo:
        consulta = consulta.where(Riesgo.tipo == tipo.upper())
    if proceso_id:
        consulta = consulta.where(Riesgo.proceso_id == proceso_id)
    if area_id:
        consulta = consulta.where(Riesgo.area_id == area_id)
    if criticidad:
        consulta = consulta.where(Riesgo.criticidad_residual == criticidad)
    if valoracion:
        consulta = consulta.where(Riesgo.valoracion == valoracion)
    if estado:
        consulta = consulta.where(Riesgo.estado == estado)
    if factor_ro:
        consulta = consulta.where(Riesgo.factor_ro == factor_ro)
    if responsable:
        consulta = consulta.where(Riesgo.responsable.ilike(f"%{responsable}%"))
    if texto:
        patron = f"%{texto}%"
        consulta = consulta.where(
            Riesgo.nombre.ilike(patron)
            | Riesgo.codigo.ilike(patron)
            | Riesgo.descripcion.ilike(patron)
            | Riesgo.causa.ilike(patron)
            | Riesgo.consecuencia.ilike(patron)
        )
    if solo_sin_controles:
        consulta = consulta.where(Riesgo.solidez_controles.is_(None))
    if solo_vencidos:
        consulta = consulta.where(
            Riesgo.fecha_proxima_evaluacion.is_not(None),
            Riesgo.fecha_proxima_evaluacion < date.today(),
        )

    return consulta.order_by(
        case((Riesgo.score_residual.is_(None), 1), else_=0),
        Riesgo.score_residual.desc(),
        Riesgo.codigo,
    )


def obtener(db: Session, riesgo_id: int) -> Riesgo:
    riesgo = db.get(Riesgo, riesgo_id)
    if riesgo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el riesgo indicado.")
    return riesgo


def por_codigo(db: Session, codigo: str) -> Riesgo:
    riesgo = db.execute(select(Riesgo).where(Riesgo.codigo == codigo)).scalar_one_or_none()
    if riesgo is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"No existe un riesgo con el código «{codigo}»."
        )
    return riesgo


# ─────────────────────────────────────────────────────────────────────────────
# Alta y validaciones
# ─────────────────────────────────────────────────────────────────────────────


def validar_coherencia(datos: dict, tipos: tuple | None = None) -> None:
    """
    Verifica que la clasificación sea coherente con la categoría del riesgo.

    Lo que manda no es el código de la categoría sino su PERFIL: una categoría de perfil
    operacional debe indicar su factor y su categoría de evento; una de perfil de información,
    la dimensión afectada. Así la validación sigue en pie cuando la entidad cambia su
    taxonomía, que es lo que ocurre entre una política y la siguiente.

    Es la validación que en el Excel quedaba a criterio del analista.
    """
    tipo = (datos.get("tipo") or "").upper()
    tipos = tipos or metodologia.TIPOS_RIESGO
    perfil = metodologia.perfil_de(tipo, tipos)
    problemas: list[str] = []

    if perfil is None:
        problemas.append(
            f"La categoría «{tipo}» no está en el catálogo de la entidad. "
            f"Categorías válidas: {', '.join(t.codigo for t in tipos)}."
        )

    if perfil == metodologia.PERFIL_OPERACIONAL:
        if not datos.get("factor_ro"):
            problemas.append(
                f"Un riesgo de la categoría «{metodologia.nombre_tipo(tipo, tipos)}» debe "
                "indicar el factor de riesgo (procesos, personal, tecnología o eventos "
                "externos)."
            )
        if not datos.get("tipo_evento"):
            problemas.append(
                f"Un riesgo de la categoría «{metodologia.nombre_tipo(tipo, tipos)}» debe "
                "indicar la categoría de evento de pérdida."
            )
    if perfil == metodologia.PERFIL_INFORMACION and not datos.get("dimension_si"):
        problemas.append(
            "Un riesgo de seguridad de la información debe indicar la dimensión afectada "
            "(confidencialidad, integridad o disponibilidad)."
        )

    # Un riesgo de seguridad de la información no se valora en dinero, sino por el daño al
    # activo que afecta: el impacto económico es propio del riesgo operacional y de
    # continuidad. Admitirlo acá invitaría a valorar dos veces con criterios distintos.
    if perfil == metodologia.PERFIL_INFORMACION and datos.get("impacto_soles"):
        problemas.append(
            "Un riesgo de seguridad de la información no se valora en soles: su impacto se "
            "ancla en el activo afectado. El impacto económico es propio del riesgo "
            "operacional y de continuidad del negocio."
        )

    if datos.get("factor_ro") and datos["factor_ro"] not in metodologia.FACTORES_RO:
        problemas.append(
            f"El factor «{datos['factor_ro']}» no pertenece al catálogo. "
            f"Valores válidos: {', '.join(metodologia.FACTORES_RO)}."
        )
    if datos.get("tipo_evento") and datos["tipo_evento"] not in metodologia.TIPOS_EVENTO:
        problemas.append(f"La categoría de evento «{datos['tipo_evento']}» no está en el catálogo.")
    if datos.get("dimension_si") and datos["dimension_si"] not in metodologia.DIMENSIONES_SI:
        problemas.append(f"La dimensión «{datos['dimension_si']}» no está en el catálogo.")
    if datos.get("estrategia") and datos["estrategia"] not in metodologia.ESTRATEGIAS_TRATAMIENTO:
        problemas.append(
            f"La estrategia «{datos['estrategia']}» no es válida. "
            f"Valores válidos: {', '.join(metodologia.ESTRATEGIAS_TRATAMIENTO)}."
        )

    if problemas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": "La clasificación del riesgo está incompleta.", "detalles": problemas},
        )


def resolver_activos(db: Session, ids: list[int] | None) -> list[ActivoInformacion]:
    """Comprueba que los activos indicados existan y los devuelve."""
    if not ids:
        return []
    activos = list(db.execute(
        select(ActivoInformacion).where(ActivoInformacion.id.in_(ids))
    ).scalars().unique().all())
    encontrados = {a.id for a in activos}
    faltan = [str(i) for i in ids if i not in encontrados]
    if faltan:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No existen los activos de información: {', '.join(faltan)}.",
        )
    return activos


def impacto_sugerido(riesgo: Riesgo, tipos: tuple | None = None) -> dict | None:
    """
    Impacto que sugiere el inventario de activos para un riesgo de seguridad.

    Devuelve el nivel sugerido, de dónde sale y si coincide con el que está registrado.
    No lo impone: el analista puede apartarse, pero entonces queda visible que lo hizo y
    contra qué.
    """
    perfil = metodologia.perfil_de(riesgo.tipo, tipos)
    if perfil is not None and perfil != metodologia.PERFIL_INFORMACION:
        return None
    if not riesgo.activos:
        return None

    dimension = riesgo.dimension_si or ""
    detalle = [
        {
            "codigo": a.codigo,
            "nombre": a.nombre,
            "valoracion": a.valoracion_de(dimension),
            "criticidad": a.criticidad,
        }
        for a in riesgo.activos
    ]
    sugerido = metodologia.impacto_sugerido_por_activos(
        dimension, [d["valoracion"] for d in detalle]
    )
    if sugerido is None:
        return None

    return {
        "dimension": dimension,
        "nivel_sugerido": sugerido,
        "etiqueta_sugerida": metodologia.etiqueta_impacto(sugerido),
        "nivel_registrado": riesgo.nivel_impacto,
        "coincide": riesgo.nivel_impacto == sugerido,
        "activos": detalle,
        "explicacion": (
            f"El impacto se ancla en la {dimension.lower()} del activo más expuesto de los "
            f"{len(detalle)} afectados, que la valora en {sugerido}. "
            + (
                "El nivel registrado coincide."
                if riesgo.nivel_impacto == sugerido
                else f"El nivel registrado es {riesgo.nivel_impacto}, distinto del sugerido: "
                     "revisa si el inventario de activos está actualizado o si hay una razón "
                     "para apartarse de él."
            )
        ),
    }


def crear(db: Session, datos: dict) -> Riesgo:
    tipos = cfg.tipos_riesgo(db)
    validar_coherencia(datos, tipos)

    codigo = datos.pop("codigo", None)
    if codigo:
        if db.execute(select(Riesgo).where(Riesgo.codigo == codigo)).scalar_one_or_none():
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Ya existe un riesgo con el código «{codigo}»."
            )
    else:
        codigo = codigos.siguiente_riesgo(
            db, datos["tipo"], prefijo=cfg.leer(db, "prefijo_riesgo", "R")
        )

    if not datos.get("frecuencia_evaluacion_meses"):
        datos["frecuencia_evaluacion_meses"] = int(
            cfg.leer_numero(db, "frecuencia_evaluacion_meses", 12)
        )

    activos = resolver_activos(db, datos.pop("activos", None))
    if metodologia.perfil_de(datos.get("tipo"), tipos) == metodologia.PERFIL_INFORMACION \
            and not activos:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Un riesgo de seguridad de la información debe indicar el activo "
                         "que afecta.",
                "detalles": [
                    "Su impacto no se mide en dinero, sino por el daño al activo, así que "
                    "sin activo no hay con qué anclarlo.",
                    "Registra primero el activo en Administración → Activos de información.",
                ],
            },
        )

    prefijo = cfg.leer(db, "prefijo_riesgo", "R")
    codigo_explicito = codigo if datos.get("codigo") or codigo else None

    def _crear():
        # El correlativo se recalcula en cada intento: si otro usuario tomó el mismo
        # mientras tanto, el reintento debe leer el siguiente y no repetir el que falló.
        # Un código indicado a mano no se recalcula: ahí el choque sí es un error del dato.
        asignado = codigo_explicito or codigos.siguiente_riesgo(db, datos["tipo"], prefijo)
        riesgo = Riesgo(codigo=asignado, **datos)
        if activos:
            riesgo.activos = activos
        db.add(riesgo)
        return riesgo

    riesgo = codigos.reintentar_por_codigo(
        db, _crear, intentos=1 if codigo_explicito else 6
    )
    recalcular(db, riesgo, marcar_evaluacion=True)
    return riesgo


def actualizar(db: Session, riesgo: Riesgo, cambios: dict) -> Riesgo:
    if "activos" in cambios:
        nuevos = resolver_activos(db, cambios.pop("activos"))
        if metodologia.perfil_de(riesgo.tipo, cfg.tipos_riesgo(db)) \
                == metodologia.PERFIL_INFORMACION and not nuevos:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Un riesgo de seguridad de la información no puede quedar sin activo "
                "afectado: es lo que ancla su impacto.",
            )
        riesgo.activos = nuevos
    fusionado = {
        "tipo": riesgo.tipo,
        "factor_ro": riesgo.factor_ro,
        "tipo_evento": riesgo.tipo_evento,
        "dimension_si": riesgo.dimension_si,
        "estrategia": riesgo.estrategia,
        **cambios,
    }
    validar_coherencia(fusionado, cfg.tipos_riesgo(db))

    if "estado" in cambios and cambios["estado"] not in ESTADOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Estado no válido. Valores admitidos: {', '.join(ESTADOS)}.",
        )

    afecta_calculo = any(
        campo in cambios
        for campo in ("nivel_probabilidad", "nivel_impacto", "impacto_soles")
    )
    for campo, valor in cambios.items():
        setattr(riesgo, campo, valor)

    db.flush()
    recalcular(db, riesgo, marcar_evaluacion=afecta_calculo)
    return riesgo


def puede_cerrarse(db: Session, riesgo: Riesgo) -> list[str]:
    """Impedimentos para cerrar un riesgo. Lista vacía significa que se puede cerrar."""
    abiertos = db.execute(
        select(func.count(PlanAccion.id)).where(
            PlanAccion.riesgo_id == riesgo.id,
            PlanAccion.estado.notin_(("Cerrado", "Cancelado")),
        )
    ).scalar_one()
    problemas: list[str] = []
    if abiertos:
        problemas.append(f"Tiene {abiertos} plan(es) de acción sin cerrar.")
    if riesgo.valoracion == metodologia.INACEPTABLE:
        problemas.append(
            "Su valoración es Inaceptable: primero debe tratarse o justificar su aceptación."
        )
    return problemas
