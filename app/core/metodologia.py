"""
Motor metodológico del SGR — Gestión de Riesgo Operacional · ISO 31000:2018.

Concentra en un solo lugar las escalas, los pesos y las fórmulas de cálculo, de modo
que cualquier ajuste metodológico se haga aquí (o vía el módulo de configuración) y no
disperso en los módulos de negocio.

Fórmulas implementadas
──────────────────────
  Criticidad de impacto      por rangos de exposición en S/
  Riesgo inherente           factor_probabilidad × factor_impacto
  Exposición inherente S/    impacto_soles × factor_probabilidad
  Nivel de diseño            Σ (variable_i × peso_i)          6 variables
  Nivel de ejecución         Σ (variable_j × peso_j)          3 variables
  Solidez del control        (nivel_diseño + nivel_ejecución) / 2
  Solidez del conjunto       promedio de la solidez de los controles vigentes
  Probabilidad residual      factor_probabilidad × (1 − efectividad × 0.5)
  Riesgo residual            probabilidad_residual × factor_impacto
  Valoración                 comparación contra apetito y tolerancia
"""
from __future__ import annotations

from dataclasses import dataclass, field

# ─────────────────────────────────────────────────────────────────────────────
# 1. Escalas de probabilidad e impacto
# ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Nivel:
    nivel: int
    etiqueta: str
    factor: float
    criterio: str


# ─────────────────────────────────────────────────────────────────────────────
# Escalas de valoración
#
# Estos son los valores de referencia y sirven de punto de partida, pero NO son fijos: la
# entidad los edita en Administración → Escalas de valoración, porque cada entidad usa su
# propia progresión. La de referencia es geométrica —1, 2, 4, 16, 32— y otra entidad puede usar
# 1 a 5 lineal, y con eso cambia por completo la forma de la matriz.
#
# Lo que sí es fijo es que haya CINCO niveles. La cuadrícula del mapa de calor, las
# validaciones de entrada y las plantillas de importación están construidas sobre cinco, así
# que cambiar la cantidad no es un parámetro sino una modificación de alcance mayor. Cinco es
# además lo que usan la práctica de riesgo operacional y la ISO 31010.
# ─────────────────────────────────────────────────────────────────────────────

NIVELES_ESCALA = 5

ESCALA_PROBABILIDAD: tuple[Nivel, ...] = (
    Nivel(1, "Muy baja", 1, "Una vez cada 4 años o menos"),
    Nivel(2, "Baja", 2, "Una vez cada 2 a 3 años"),
    Nivel(3, "Media", 4, "Una vez al año"),
    Nivel(4, "Alta", 16, "Entre 2 y 4 veces al año"),
    Nivel(5, "Muy alta", 32, "5 o más veces al año"),
)

ESCALA_IMPACTO: tuple[Nivel, ...] = (
    Nivel(1, "Muy bajo", 1, "Impacto económico y reputacional insignificante"),
    Nivel(2, "Bajo", 5, "Impacto menor, absorbido por el proceso"),
    Nivel(3, "Medio", 10, "Impacto relevante en el proceso o servicio"),
    Nivel(4, "Alto", 15, "Impacto significativo en resultados o clientes"),
    Nivel(5, "Muy alto", 26, "Impacto severo, con efecto regulatorio o reputacional"),
)

# Escalas alternativas de uso frecuente, para ofrecerlas como punto de partida
PRESETS_ESCALAS: dict[str, dict] = {
    "geometrica_amplia": {
        "nombre": "Progresión geométrica amplia",
        "descripcion": "La severidad crece con fuerza en los niveles altos: el score máximo "
                       "llega a 832, así que la matriz castiga con fuerza los niveles altos.",
        "probabilidad": [n.factor for n in ESCALA_PROBABILIDAD],
        "impacto": [n.factor for n in ESCALA_IMPACTO],
    },
    "lineal": {
        "nombre": "Lineal 1 a 5",
        "descripcion": "El factor coincide con el nivel. Es la forma más difundida y la más "
                       "fácil de explicar: el score va de 1 a 25 y se lee directo del mapa.",
        "probabilidad": [1, 2, 3, 4, 5],
        "impacto": [1, 2, 3, 4, 5],
    },
    "geometrica_suave": {
        "nombre": "Geométrica suave (potencias de 2)",
        "descripcion": "Duplica en cada nivel: 1, 2, 4, 8, 16. Da más peso a los niveles "
                       "altos que la lineal, sin el salto brusco de la geométrica amplia.",
        "probabilidad": [1, 2, 4, 8, 16],
        "impacto": [1, 2, 4, 8, 16],
    },
}


def escalas_desde(datos: dict | None) -> tuple[tuple[Nivel, ...], tuple[Nivel, ...]]:
    """
    Construye las dos escalas a partir de lo que la entidad tenga configurado.

    Si falta un dato se usa el de referencia, para que una configuración incompleta degrade a la
    metodología de referencia en lugar de dejar el motor sin escala.
    """
    def armar(clave: str, defecto: tuple[Nivel, ...]) -> tuple[Nivel, ...]:
        filas = (datos or {}).get(clave)
        if not filas or len(filas) != NIVELES_ESCALA:
            return defecto
        niveles = []
        for indice, fila in enumerate(filas, start=1):
            base = defecto[indice - 1]
            niveles.append(Nivel(
                nivel=indice,
                etiqueta=str(fila.get("etiqueta") or base.etiqueta)[:40],
                factor=float(fila.get("factor", base.factor)),
                criterio=str(fila.get("criterio") or base.criterio)[:240],
            ))
        return tuple(niveles)

    return (
        armar("probabilidad", ESCALA_PROBABILIDAD),
        armar("impacto", ESCALA_IMPACTO),
    )


def validar_escala(filas: list[dict], nombre: str) -> list[str]:
    """
    Comprueba que una escala editada sea coherente. Devuelve los problemas encontrados.

    La condición que importa es la monotonía: si el nivel 4 tuviera un factor menor que el 3,
    subir la probabilidad de un riesgo bajaría su score, y toda la matriz dejaría de tener
    sentido sin que nada avisara.
    """
    problemas: list[str] = []
    if not isinstance(filas, list) or len(filas) != NIVELES_ESCALA:
        problemas.append(
            f"La escala de {nombre} debe tener exactamente {NIVELES_ESCALA} niveles; "
            f"se recibieron {len(filas) if isinstance(filas, list) else 0}."
        )
        return problemas

    anterior = None
    for indice, fila in enumerate(filas, start=1):
        try:
            factor = float(fila.get("factor"))
        except (TypeError, ValueError):
            problemas.append(f"El factor del nivel {indice} de {nombre} no es un número.")
            continue
        if factor <= 0:
            problemas.append(
                f"El factor del nivel {indice} de {nombre} debe ser mayor que cero."
            )
        if anterior is not None and factor <= anterior:
            problemas.append(
                f"El factor del nivel {indice} de {nombre} ({factor:g}) no supera al del "
                f"nivel {indice - 1} ({anterior:g}). Los factores deben crecer con el nivel: "
                "si no, subir el nivel de un riesgo bajaría su score."
            )
        anterior = factor
        if not str(fila.get("etiqueta") or "").strip():
            problemas.append(f"El nivel {indice} de {nombre} necesita una etiqueta.")
    return problemas


_PROB_POR_NIVEL = {n.nivel: n for n in ESCALA_PROBABILIDAD}
_IMP_POR_NIVEL = {n.nivel: n for n in ESCALA_IMPACTO}


# ─── Modo de escala ─────────────────────────────────────────────────────────
#
# Los umbrales 10/20/80 admiten dos lecturas, y la entidad debe elegir
# una porque la clasificación de toda la matriz depende de ello:
#
#   «factores»     El score es el producto de los factores de la escala de referencia (32 × 26 = 832
#                  como máximo). Es la lectura más directa, y produce una
#                  matriz severa: con umbral muy alto en 80, la fila de
#                  probabilidad alta ya cae en «Muy alto» casi en todo su recorrido.
#
#   «normalizada»  El score es el producto de los niveles (5 × 5 = 25 como máximo),
#                  que es la matriz 5×5 habitual. Con esta escala los umbrales
#                  10/20/80 dejan de tener sentido y hay que bajarlos.
#
# El sistema no decide por la entidad: soporta las dos y expone una simulación
# para que el Comité vea cuántos riesgos cambian de criticidad antes de resolver.

ESCALA_FACTORES = "factores"
ESCALA_NORMALIZADA = "normalizada"
MODOS_ESCALA = (ESCALA_FACTORES, ESCALA_NORMALIZADA)
ESCALA_DEFECTO = ESCALA_FACTORES

# Umbrales y apetito coherentes con cada modo, como punto de partida sugerido
PRESETS_ESCALA: dict[str, dict[str, float]] = {
    ESCALA_FACTORES: {
        "umbral_moderado": 10.0,
        "umbral_alto": 20.0,
        "umbral_muy_alto": 80.0,
        "apetito": 20.0,
        "tolerancia": 80.0,
        "score_maximo": 832.0,
    },
    ESCALA_NORMALIZADA: {
        "umbral_moderado": 4.0,
        "umbral_alto": 9.0,
        "umbral_muy_alto": 16.0,
        "apetito": 4.0,
        "tolerancia": 9.0,
        "score_maximo": 25.0,
    },
}


def score_maximo(
    modo: str = ESCALA_DEFECTO,
    escala_p: tuple[Nivel, ...] | None = None,
    escala_i: tuple[Nivel, ...] | None = None,
) -> float:
    """
    Score más alto que puede alcanzar un riesgo con las escalas vigentes.

    No es una constante: con la escala de referencia es 32 × 26 = 832, y con una escala lineal es
    5 × 5 = 25. Los umbrales de criticidad solo tienen sentido en relación con este número.
    """
    if modo == ESCALA_NORMALIZADA:
        return float(NIVELES_ESCALA * NIVELES_ESCALA)
    p = escala_p or ESCALA_PROBABILIDAD
    i = escala_i or ESCALA_IMPACTO
    return round(max(n.factor for n in p) * max(n.factor for n in i), 2)


NIVEL_BAJO = "Bajo"
NIVEL_MODERADO = "Moderado"
NIVEL_ALTO = "Alto"
NIVEL_MUY_ALTO = "Muy alto"

# Plazo máximo de implementación del tratamiento, en meses, según criticidad
PLAZO_TRATAMIENTO_MESES = {
    NIVEL_MUY_ALTO: 3,
    NIVEL_ALTO: 3,
    NIVEL_MODERADO: 6,
    NIVEL_BAJO: 12,
}

# Rangos de criticidad por exposición económica, en soles
RANGOS_IMPACTO_SOLES: tuple[tuple[float, str], ...] = (
    (23_971.0, NIVEL_BAJO),
    (47_942.0, NIVEL_MODERADO),
    (191_768.0, NIVEL_ALTO),
)



def factor_probabilidad(nivel: int, escala: tuple[Nivel, ...] | None = None) -> float:
    """Factor del nivel indicado. Sin escala explícita se usa la de referencia."""
    if escala:
        return escala[_validar(nivel, "probabilidad") - 1].factor
    return _PROB_POR_NIVEL[_validar(nivel, "probabilidad")].factor


def factor_impacto(nivel: int, escala: tuple[Nivel, ...] | None = None) -> float:
    if escala:
        return escala[_validar(nivel, "impacto") - 1].factor
    return _IMP_POR_NIVEL[_validar(nivel, "impacto")].factor


def ponderador_probabilidad(
    nivel: int, modo: str = ESCALA_DEFECTO, escala: tuple[Nivel, ...] | None = None
) -> float:
    """
    Valor con el que la probabilidad entra al score, según el modo de escala.

    En modo «factores» es el factor de la escala de referencia (1, 2, 4, 16, 32); en modo
    «normalizada» es el propio nivel (1 a 5). La exposición económica siempre usa
    el factor, porque su cálculo es monetario y no depende de esta elección.
    """
    if modo == ESCALA_NORMALIZADA:
        return float(_validar(nivel, "probabilidad"))
    return factor_probabilidad(nivel, escala)


def ponderador_impacto(
    nivel: int, modo: str = ESCALA_DEFECTO, escala: tuple[Nivel, ...] | None = None
) -> float:
    if modo == ESCALA_NORMALIZADA:
        return float(_validar(nivel, "impacto"))
    return factor_impacto(nivel, escala)


def etiqueta_probabilidad(nivel: int, escala: tuple[Nivel, ...] | None = None) -> str:
    if escala:
        return escala[_validar(nivel, "probabilidad") - 1].etiqueta
    return _PROB_POR_NIVEL[_validar(nivel, "probabilidad")].etiqueta


def etiqueta_impacto(nivel: int, escala: tuple[Nivel, ...] | None = None) -> str:
    if escala:
        return escala[_validar(nivel, "impacto") - 1].etiqueta
    return _IMP_POR_NIVEL[_validar(nivel, "impacto")].etiqueta


def _validar(nivel: int, cual: str) -> int:
    if nivel not in (1, 2, 3, 4, 5):
        raise ValueError(f"El nivel de {cual} debe estar entre 1 y 5; se recibió {nivel!r}.")
    return nivel


# ─────────────────────────────────────────────────────────────────────────────
# 2. Umbrales de criticidad del riesgo (score)
# ─────────────────────────────────────────────────────────────────────────────

UMBRAL_MODERADO = 10.0   # score > 10  → Moderado
UMBRAL_ALTO = 20.0       # score > 20  → Alto
UMBRAL_MUY_ALTO = 80.0   # score > 80  → Muy alto

def criticidad(score: float | None, umbrales: dict[str, float] | None = None) -> str:
    """Traduce un score de riesgo (inherente o residual) a su nivel de criticidad."""
    if score is None:
        return "—"
    u = umbrales or {}
    moderado = float(u.get("moderado", UMBRAL_MODERADO))
    alto = float(u.get("alto", UMBRAL_ALTO))
    muy_alto = float(u.get("muy_alto", UMBRAL_MUY_ALTO))
    if score > muy_alto:
        return NIVEL_MUY_ALTO
    if score > alto:
        return NIVEL_ALTO
    if score > moderado:
        return NIVEL_MODERADO
    return NIVEL_BAJO


def criticidad_por_importe(soles: float | None) -> str:
    """Criticidad del impacto a partir de su estimación monetaria."""
    if soles is None or soles <= 0:
        return "—"
    for techo, nivel in RANGOS_IMPACTO_SOLES:
        if soles <= techo:
            return nivel
    return NIVEL_MUY_ALTO


def plazo_tratamiento(nivel_criticidad: str) -> int:
    return PLAZO_TRATAMIENTO_MESES.get(nivel_criticidad, 12)


# ─────────────────────────────────────────────────────────────────────────────
# 3. Evaluación de controles — diseño, ejecución y solidez
# ─────────────────────────────────────────────────────────────────────────────

PESOS_DISENO: dict[str, float] = {
    "segun_diseno": 0.20,
    "oportunidad": 0.30,
    "periodicidad": 0.10,
    "asignacion": 0.10,
    "documentacion": 0.10,
    "constancia": 0.20,
}

PESOS_EJECUCION: dict[str, float] = {
    "materializacion": 0.40,
    "diseno_cobertura": 0.35,
    "evidencia": 0.25,
}

ETIQUETAS_DISENO: dict[str, str] = {
    "segun_diseno": "Según su diseño",
    "oportunidad": "Oportunidad",
    "periodicidad": "Periodicidad",
    "asignacion": "Asignación de responsable",
    "documentacion": "Documentación",
    "constancia": "Constancia de ejecución",
}

ETIQUETAS_EJECUCION: dict[str, str] = {
    "materializacion": "Materialización del riesgo",
    "diseno_cobertura": "Diseño y cobertura",
    "evidencia": "Evidencia de ejecución",
}

# Cada variable se califica de 0 a 100. La escala cualitativa sugerida al evaluador:
ESCALA_CALIFICACION: tuple[tuple[int, str], ...] = (
    (100, "Cumple totalmente"),
    (75, "Cumple en gran medida"),
    (50, "Cumple parcialmente"),
    (25, "Cumple de forma deficiente"),
    (0, "No cumple"),
)

EFECTIVIDAD_FUERTE = 95.0    # > 95 % → Fuerte
EFECTIVIDAD_MODERADA = 50.0  # > 50 % → Moderado


def nivel_diseno(variables: dict[str, float | None]) -> float | None:
    """Nivel de diseño del control. Devuelve None si falta calificar alguna variable."""
    return _ponderado(variables, PESOS_DISENO)


def nivel_ejecucion(variables: dict[str, float | None]) -> float | None:
    """Nivel de ejecución del control. Devuelve None si falta calificar alguna variable."""
    return _ponderado(variables, PESOS_EJECUCION)


def _ponderado(variables: dict[str, float | None], pesos: dict[str, float]) -> float | None:
    total = 0.0
    for clave, peso in pesos.items():
        valor = variables.get(clave)
        if valor is None:
            return None  # replica el SI(CONTAR(...)<n;" ") del Excel: sin evaluación completa, sin nota
        total += float(valor) * peso
    return round(total, 2)


def solidez_control(diseno: float | None, ejecucion: float | None) -> float | None:
    """Solidez individual del control: promedio simple de diseño y ejecución."""
    if diseno is None or ejecucion is None:
        return None
    return round((diseno + ejecucion) / 2, 2)



def nivel_efectividad(solidez: float | None) -> str:
    if solidez is None:
        return "Sin evaluar"
    if solidez > EFECTIVIDAD_FUERTE:
        return "Fuerte"
    if solidez > EFECTIVIDAD_MODERADA:
        return "Moderado"
    return "Débil"


# ─────────────────────────────────────────────────────────────────────────────
# 4. Cálculo integral del riesgo
# ─────────────────────────────────────────────────────────────────────────────

# Proporción de la probabilidad que un control perfecto puede llegar a eliminar.
#
# Con 0.5 —el valor de partida— un control impecable solo reduce el riesgo
# a la mitad: un inherente de 240 baja a 120, que sigue siendo «Muy alto», de modo
# que prácticamente ningún riesgo alto puede alcanzar un residual aceptable. Con 1.0
# un control perfecto lleva el residual a cero. Es una decisión de política de riesgo,
# no de programación, y por eso es un parámetro.
FACTOR_MITIGACION = 0.5


@dataclass
class Calculo:
    """Resultado completo de la valoración de un riesgo."""

    factor_probabilidad: float
    factor_impacto: float
    score_inherente: float
    criticidad_inherente: str
    exposicion_inherente: float | None
    solidez_controles: float | None
    efectividad: str
    probabilidad_residual: float | None
    score_residual: float | None
    criticidad_residual: str
    exposicion_residual: float | None
    valoracion: str
    plazo_meses: int
    advertencias: list[str] = field(default_factory=list)


# ═════════════════════════════════════════════════════════════════════════════
# Agregación de controles
#
# Ninguna norma prescribe una fórmula para combinar varios controles sobre un mismo
# riesgo: ni el Reglamento para la Gestión del Riesgo Operacional (Res. SBS 2116-2009),
# ni el Reglamento para la Gestión de la Seguridad de la Información y la Ciberseguridad
# (Res. SBS 504-2021), ni COSO. Lo que sí aportan son principios, y de ellos salen los
# tres modos que el sistema admite:
#
#   «promedio»  Media de la solidez de los controles vigentes. Es la lectura literal del
#               escala de referencia y se conserva por continuidad, pero tiene una consecuencia
#               perversa: documentar honestamente un control débil baja el promedio y
#               EMPEORA el riesgo residual. Premia ocultar controles.
#
#   «capas»     Defensa en profundidad. Cada control actúa sobre el riesgo que dejó pasar
#               el anterior, así que sus efectos se componen:
#                   mitigación = 1 − Π (1 − solidez_i)
#               Un control débil siempre aporta algo y nunca perjudica, y el aporte de
#               cada control adicional es decreciente. Es el criterio de defensa en
#               profundidad de NIST y de la familia ISO/IEC 27000, que es justamente el
#               marco de referencia que invoca la Res. SBS 504-2021 en sus considerandos.
#
#   «mejor»     Solo cuenta el control más sólido. Es el criterio más conservador: asume
#               que los demás no aportan asegurameniento independiente. Útil cuando los
#               controles son variantes del mismo mecanismo y no capas distintas.
#
# COSO (Marco Integrado de Control Interno, 2013) sostiene el modo «capas» por dos vías:
# su Principio 10 pide seleccionar «una combinación de tipos de actividades de control»,
# lo que solo tiene sentido si la combinación aporta más que cada parte; y su tratamiento
# de deficiencias admite que un control compensatorio mitigue a otro, que es composición
# y no promedio.

AGREGACION_PROMEDIO = "promedio"
AGREGACION_CAPAS = "capas"
AGREGACION_MEJOR = "mejor"
MODOS_AGREGACION = (AGREGACION_PROMEDIO, AGREGACION_CAPAS, AGREGACION_MEJOR)
AGREGACION_DEFECTO = AGREGACION_CAPAS


def mitigacion_del_conjunto(
    solideces: list[float],
    modo: str = AGREGACION_DEFECTO,
    tope: float = 1.0,
) -> float | None:
    """
    Proporción del riesgo que el conjunto de controles llega a mitigar, de 0 a 1.

    `tope` es el alcance máximo que la entidad admite para la mitigación: con 0.5, un
    conjunto impecable reduce la mitad del riesgo y no más.
    """
    valores = [s for s in solideces if s is not None]
    if not valores:
        return None

    if modo == AGREGACION_MEJOR:
        bruta = max(valores) / 100
    elif modo == AGREGACION_PROMEDIO:
        bruta = (sum(valores) / len(valores)) / 100
    else:
        # Defensa en profundidad: cada capa actúa sobre lo que la anterior dejó pasar
        restante = 1.0
        for solidez in valores:
            restante *= 1 - (solidez / 100)
        bruta = 1 - restante

    return round(min(1.0, max(0.0, bruta)) * tope, 6)


def solidez_equivalente(
    solideces: list[float], modo: str = AGREGACION_DEFECTO
) -> float | None:
    """
    Solidez del conjunto expresada de 0 a 100, para mostrarla junto a la de cada control.

    Es la mitigación bruta sin aplicar el tope: así la cifra sigue siendo comparable con
    la solidez individual de un control, que también va de 0 a 100.
    """
    bruta = mitigacion_del_conjunto(solideces, modo, tope=1.0)
    return None if bruta is None else round(bruta * 100, 2)


# ─────────────────────────────────────────────────────────────────────────────
# Efecto según el tipo de control
#
# Un control preventivo evita que el evento ocurra: actúa sobre la PROBABILIDAD.
# Uno detectivo no lo evita, lo descubre: limita cuánto daño alcanza a producir antes de
# ser advertido, así que actúa sobre el IMPACTO. Uno correctivo actúa después, reduciendo
# la consecuencia: también sobre el impacto.
#
# Es la clasificación que usa COSO y la práctica de riesgo operacional. Tratar los tres
# como si redujeran lo mismo distorsiona la valoración: un arqueo de caja no impide el
# faltante, y contarlo como si lo impidiera sobreestima la mitigación de la probabilidad.
# ─────────────────────────────────────────────────────────────────────────────

TIPOS_PREVENTIVOS = ("Preventivo",)
TIPOS_SOBRE_IMPACTO = ("Detectivo", "Correctivo")


def separar_por_efecto(controles: list[tuple[str, float]]) -> tuple[list[float], list[float]]:
    """
    Reparte los controles según sobre qué actúan.

    Recibe pares (tipo, solidez) y devuelve las solideces que reducen probabilidad y las
    que reducen impacto.
    """
    sobre_probabilidad = [s for tipo, s in controles if tipo in TIPOS_PREVENTIVOS]
    sobre_impacto = [s for tipo, s in controles if tipo in TIPOS_SOBRE_IMPACTO]
    return sobre_probabilidad, sobre_impacto


def impacto_sugerido_por_activos(dimension: str, valoraciones: list[int]) -> int | None:
    """
    Nivel de impacto que sugiere el inventario de activos para un riesgo de seguridad.

    Un riesgo de seguridad de la información no se valora en dinero: se valora por el daño
    al activo que afecta. La escala de valoración de activos y la de impacto de la escala de referencia son
    ambas de 1 a 5, así que la traducción es directa.

    Se toma el **máximo** entre los activos afectados —no el promedio— por la misma razón
    que la criticidad de un activo es el máximo de sus dimensiones: si el riesgo alcanza a
    tres activos y uno de ellos es crítico, el impacto es el de ese.

    Y se lee la dimensión que el riesgo afecta, no la criticidad general del activo: si el
    riesgo compromete la confidencialidad, su impacto se ancla en la confidencialidad, no
    en una disponibilidad alta que el riesgo no toca.
    """
    if not valoraciones:
        return None
    return max(1, min(5, max(valoraciones)))


def evaluar_riesgo(
    nivel_probabilidad: int,
    nivel_impacto: int,
    solidez_controles: float | None = None,
    impacto_soles: float | None = None,
    umbrales: dict[str, float] | None = None,
    apetito: float | None = None,
    tolerancia: float | None = None,
    modo_escala: str = ESCALA_DEFECTO,
    factor_mitigacion: float = FACTOR_MITIGACION,
    mitigacion_probabilidad: float | None = None,
    mitigacion_impacto: float | None = None,
    escala_probabilidad: tuple[Nivel, ...] | None = None,
    escala_impacto: tuple[Nivel, ...] | None = None,
) -> Calculo:
    """
    Valora un riesgo de punta a punta: inherente, efectividad, residual y valoración.

    `modo_escala` y `factor_mitigacion` son las dos calibraciones que la entidad
    define; el motor no las supone. La exposición en soles se calcula siempre con el
    factor de la escala de referencia, porque es una cifra monetaria y no una posición en la escala.
    """
    if modo_escala not in MODOS_ESCALA:
        modo_escala = ESCALA_DEFECTO
    factor_mitigacion = min(1.0, max(0.0, float(factor_mitigacion)))

    pp = ponderador_probabilidad(nivel_probabilidad, modo_escala, escala_probabilidad)
    pi = ponderador_impacto(nivel_impacto, modo_escala, escala_impacto)
    # La exposición en soles siempre usa el factor de la escala, no el ponderador: la
    # exposición es una cantidad de dinero y no depende de cómo se lea la criticidad.
    fp = factor_probabilidad(nivel_probabilidad, escala_probabilidad)

    score_inh = round(pp * pi, 2)
    crit_inh = criticidad(score_inh, umbrales)
    exp_inh = round(impacto_soles * fp, 2) if impacto_soles else None

    advertencias: list[str] = []
    if solidez_controles is None:
        prob_res = score_res = None
        crit_res = "Sin evaluar"
        exp_res = None
        advertencias.append(
            "El riesgo no tiene controles con evaluación completa: no se puede calcular el residual."
        )
    else:
        # Los controles preventivos reducen la probabilidad; los detectivos y correctivos
        # reducen el impacto. Si no se reparten —modo heredado—, todo pesa sobre la
        # probabilidad, que es la lectura literal de la escala de referencia.
        if mitigacion_probabilidad is None and mitigacion_impacto is None:
            mitigacion_probabilidad = solidez_controles / 100
            mitigacion_impacto = 0.0
        mit_p = min(1.0, max(0.0, mitigacion_probabilidad or 0.0))
        mit_i = min(1.0, max(0.0, mitigacion_impacto or 0.0))

        # El tope se aplica al efecto TOTAL sobre el score, no a cada dimensión por
        # separado: así «factor de mitigación 0.5» sigue significando exactamente lo mismo
        # —los controles pueden eliminar hasta la mitad del riesgo— sin importar cómo se
        # reparta entre probabilidad e impacto.
        score_bruto = (pp * (1 - mit_p)) * (pi * (1 - mit_i))
        reduccion_bruta = 1 - (score_bruto / score_inh) if score_inh else 0.0
        reduccion = min(1.0, max(0.0, reduccion_bruta)) * factor_mitigacion

        prob_res = round(pp * (1 - mit_p * factor_mitigacion), 4)
        score_res = round(score_inh * (1 - reduccion), 2)
        crit_res = criticidad(score_res, umbrales)
        exp_res = round(impacto_soles * fp * (1 - reduccion), 2) if impacto_soles else None

    base = score_res if score_res is not None else score_inh
    valoracion = valorar(base, apetito, tolerancia, umbrales)

    if crit_inh in (NIVEL_ALTO, NIVEL_MUY_ALTO) and solidez_controles is None:
        advertencias.append(
            f"Riesgo inherente {crit_inh.lower()} sin controles evaluados: requiere atención inmediata."
        )

    return Calculo(
        factor_probabilidad=pp,
        factor_impacto=pi,
        score_inherente=score_inh,
        criticidad_inherente=crit_inh,
        exposicion_inherente=exp_inh,
        solidez_controles=solidez_controles,
        efectividad=nivel_efectividad(solidez_controles),
        probabilidad_residual=prob_res,
        score_residual=score_res,
        criticidad_residual=crit_res,
        exposicion_residual=exp_res,
        valoracion=valoracion,
        plazo_meses=plazo_tratamiento(crit_res if score_res is not None else crit_inh),
        advertencias=advertencias,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 5. Valoración contra apetito y tolerancia
# ─────────────────────────────────────────────────────────────────────────────

APETITO_DEFECTO = 20.0     # score hasta el cual el riesgo es aceptable
TOLERANCIA_DEFECTO = 80.0  # desviación máxima admitida sobre el apetito

ACEPTABLE = "Aceptable"
MONITOREO = "Sujeto a monitoreo"
INACEPTABLE = "Inaceptable"


def valorar(
    score: float | None,
    apetito: float | None = None,
    tolerancia: float | None = None,
    umbrales: dict[str, float] | None = None,
) -> str:
    """
    Clasifica el riesgo frente al apetito: Aceptable / Sujeto a monitoreo / Inaceptable.

    Por debajo del apetito el riesgo se asume; entre apetito y tolerancia se monitorea;
    por encima de la tolerancia se exige tratamiento.
    """
    if score is None:
        return "Sin valorar"
    u = umbrales or {}
    ape = float(apetito if apetito is not None else u.get("alto", APETITO_DEFECTO))
    tol = float(tolerancia if tolerancia is not None else u.get("muy_alto", TOLERANCIA_DEFECTO))
    if score <= ape:
        return ACEPTABLE
    if score <= tol:
        return MONITOREO
    return INACEPTABLE


# ─────────────────────────────────────────────────────────────────────────────
# 6. Taxonomías institucionales
# ─────────────────────────────────────────────────────────────────────────────

# ── Categorías de riesgo ─────────────────────────────────────────────────────
#
# El tipo de riesgo NO es una etiqueta: gobierna cómo se comporta el formulario y cómo se
# valora. Por eso cada categoría declara su PERFIL, y el motor decide sobre el perfil y nunca
# sobre el código de la categoría.
#
# Esa separación es la que permite que la entidad use su propia taxonomía. Las categorías de
# B89 son las siete de la Política de Gestión Integral de Riesgos (POL-GIR-01, punto 7.1); una
# entidad con otra política declara las suyas en Administración → Categorías de riesgo, y el
# motor sigue funcionando porque lo que lee es el perfil.
#
# Los tres perfiles corresponden a las tres formas de valorar que el sistema sabe hacer:
#
#   operacional  El riesgo exige factor —procesos, personal, tecnología, eventos externos— y
#                categoría de evento de pérdida de Basilea. Se valora en dinero.
#   informacion  El riesgo se ancla a uno o más activos de información y a la dimensión
#                afectada (confidencialidad, integridad, disponibilidad). NO se valora en
#                dinero: su impacto lo deriva del activo, y admitir ambas cosas invitaría a
#                valorar dos veces con criterios distintos.
#   simple       Ni factor ni activo. Se valora en dinero. Es el perfil de las categorías que
#                no heredan la mecánica de riesgo operacional ni la de seguridad.

PERFIL_OPERACIONAL = "operacional"
PERFIL_INFORMACION = "informacion"
PERFIL_SIMPLE = "simple"

PERFILES_TIPO: tuple[tuple[str, str], ...] = (
    (PERFIL_OPERACIONAL, "Exige factor de riesgo y categoría de evento de pérdida. "
                         "Se valora en soles."),
    (PERFIL_INFORMACION, "Exige activo de información y dimensión afectada. Su impacto se "
                         "deriva del activo y no se valora en soles."),
    (PERFIL_SIMPLE, "Sin factor ni activo. Se valora en soles."),
)


@dataclass(frozen=True)
class TipoRiesgo:
    codigo: str          # 2 a 4 letras: es lo que entra en el código R-XXX-000
    nombre: str
    perfil: str


TIPOS_RIESGO: tuple[TipoRiesgo, ...] = (
    TipoRiesgo("OPE", "Operacional", PERFIL_OPERACIONAL),
    TipoRiesgo("TEC", "Tecnológico", PERFIL_OPERACIONAL),
    TipoRiesgo("SIC", "Seguridad de la Información y Ciberseguridad", PERFIL_INFORMACION),
    TipoRiesgo("REG", "Regulatorio y Cumplimiento", PERFIL_OPERACIONAL),
    TipoRiesgo("FIN", "Financiero y Liquidez", PERFIL_SIMPLE),
    TipoRiesgo("TER", "Intragrupo y Terceros", PERFIL_SIMPLE),
    TipoRiesgo("REP", "Reputacional", PERFIL_SIMPLE),
)


def tipos_desde(datos: list | None) -> tuple[TipoRiesgo, ...]:
    """
    Construye el catálogo de categorías a partir de lo que la entidad tenga configurado.

    Una configuración vacía o ilegible degrada al catálogo de referencia en lugar de dejar el
    sistema sin categorías, que impediría registrar cualquier riesgo.
    """
    if not datos:
        return TIPOS_RIESGO
    perfiles = {p for p, _ in PERFILES_TIPO}
    catalogo: list[TipoRiesgo] = []
    vistos: set[str] = set()
    for fila in datos:
        if not isinstance(fila, dict):
            continue
        codigo = str(fila.get("codigo") or "").upper().strip()[:4]
        nombre = str(fila.get("nombre") or "").strip()[:120]
        perfil = str(fila.get("perfil") or PERFIL_SIMPLE).strip()
        if not codigo or not nombre or codigo in vistos:
            continue
        catalogo.append(TipoRiesgo(codigo, nombre, perfil if perfil in perfiles
                                   else PERFIL_SIMPLE))
        vistos.add(codigo)
    return tuple(catalogo) or TIPOS_RIESGO


def perfil_de(codigo: str, tipos: tuple[TipoRiesgo, ...] | None = None) -> str | None:
    """El perfil de una categoría, o nada si el código no está en el catálogo."""
    codigo = (codigo or "").upper().strip()
    for tipo in (tipos or TIPOS_RIESGO):
        if tipo.codigo == codigo:
            return tipo.perfil
    return None


def nombre_tipo(codigo: str, tipos: tuple[TipoRiesgo, ...] | None = None) -> str:
    codigo = (codigo or "").upper().strip()
    for tipo in (tipos or TIPOS_RIESGO):
        if tipo.codigo == codigo:
            return tipo.nombre
    return codigo

FACTORES_RO: tuple[str, ...] = (
    "Procesos internos",
    "Personal",
    "Tecnología de información",
    "Eventos externos",
)

# Siete categorías de eventos de pérdida (Basilea II, recogidas por la SBS)
TIPOS_EVENTO: tuple[str, ...] = (
    "Fraude interno",
    "Fraude externo",
    "Relaciones laborales y seguridad en el puesto de trabajo",
    "Clientes, productos y prácticas empresariales",
    "Daños a activos materiales",
    "Interrupción del negocio y fallas en los sistemas",
    "Ejecución, entrega y gestión de procesos",
)

# Dimensiones de seguridad de la información
DIMENSIONES_SI: tuple[str, ...] = ("Confidencialidad", "Integridad", "Disponibilidad")

ESTRATEGIAS_TRATAMIENTO: tuple[str, ...] = ("Evitar", "Reducir", "Transferir", "Asumir")

TIPOS_CONTROL: tuple[str, ...] = ("Preventivo", "Detectivo", "Correctivo")
NATURALEZA_CONTROL: tuple[str, ...] = ("Manual", "Semiautomático", "Automático")
FRECUENCIAS: tuple[str, ...] = (
    "Permanente",
    "Diaria",
    "Semanal",
    "Mensual",
    "Trimestral",
    "Semestral",
    "Anual",
    "Por evento",
)


def resumen(
    escala_p: tuple[Nivel, ...] | None = None,
    escala_i: tuple[Nivel, ...] | None = None,
) -> dict:
    """
    Descripción legible de la metodología, para exponerla en la API y los reportes.

    Recibe las escalas vigentes de la entidad; sin ellas describe las de referencia.
    """
    return {
        # El nombre de la metodología lo define la entidad en sus parámetros; acá solo
        # se describe la mecánica del cálculo, que es lo que no cambia.
        "metodologia": "Gestión de Riesgo Operacional · ISO 31000:2018",
        "escala_probabilidad": [
            {"nivel": n.nivel, "etiqueta": n.etiqueta, "factor": n.factor, "criterio": n.criterio}
            for n in (escala_p or ESCALA_PROBABILIDAD)
        ],
        "escala_impacto": [
            {"nivel": n.nivel, "etiqueta": n.etiqueta, "factor": n.factor, "criterio": n.criterio}
            for n in (escala_i or ESCALA_IMPACTO)
        ],
        "umbrales_criticidad": {
            "Bajo": f"score ≤ {UMBRAL_MODERADO:g}",
            "Moderado": f"{UMBRAL_MODERADO:g} < score ≤ {UMBRAL_ALTO:g}",
            "Alto": f"{UMBRAL_ALTO:g} < score ≤ {UMBRAL_MUY_ALTO:g}",
            "Muy alto": f"score > {UMBRAL_MUY_ALTO:g}",
        },
        "rangos_impacto_soles": [
            {"hasta": techo, "criticidad": nivel} for techo, nivel in RANGOS_IMPACTO_SOLES
        ],
        "pesos_diseno": {ETIQUETAS_DISENO[k]: v for k, v in PESOS_DISENO.items()},
        "pesos_ejecucion": {ETIQUETAS_EJECUCION[k]: v for k, v in PESOS_EJECUCION.items()},
        "escala_calificacion": [{"valor": v, "etiqueta": e} for v, e in ESCALA_CALIFICACION],
        "niveles_efectividad": {
            "Fuerte": f"> {EFECTIVIDAD_FUERTE:g} %",
            "Moderado": f"> {EFECTIVIDAD_MODERADA:g} %",
            "Débil": f"≤ {EFECTIVIDAD_MODERADA:g} %",
        },
        "formulas": {
            "inherente": "factor_probabilidad × factor_impacto",
            "exposicion_inherente": "impacto_soles × factor_probabilidad",
            "diseno": "Σ (variable × peso), 6 variables",
            "ejecucion": "Σ (variable × peso), 3 variables",
            "solidez_control": "(nivel_diseño + nivel_ejecución) / 2",
            "solidez_conjunto": "promedio de la solidez de los controles vigentes",
            "probabilidad_residual": f"factor_probabilidad × (1 − efectividad × {FACTOR_MITIGACION})",
            "residual": "probabilidad_residual × factor_impacto",
        },
        "plazos_tratamiento_meses": PLAZO_TRATAMIENTO_MESES,
        "taxonomias": {
            "tipos_riesgo": {t.codigo: t.nombre for t in TIPOS_RIESGO},
            "factores_ro": list(FACTORES_RO),
            "tipos_evento": list(TIPOS_EVENTO),
            "dimensiones_si": list(DIMENSIONES_SI),
            "estrategias": list(ESTRATEGIAS_TRATAMIENTO),
            "tipos_control": list(TIPOS_CONTROL),
            "naturaleza_control": list(NATURALEZA_CONTROL),
            "frecuencias": list(FRECUENCIAS),
        },
    }
