"""
Catálogos institucionales y parámetros del sistema.

`sembrar` deja el sistema utilizable en el primer arranque: crea los roles base y los
parámetros metodológicos por defecto, sin sobrescribir nada que ya exista.
"""
from __future__ import annotations

import json


from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import cache, metodologia, security
from app.core.config import settings
from app.domain.models import Configuracion, Rol

# ─────────────────────────────────────────────────────────────────────────────
# Parámetros por defecto
# ─────────────────────────────────────────────────────────────────────────────

# Valores que estuvieron guardados en instalaciones anteriores y deben reemplazarse. Cambiar
# el valor por defecto de un parámetro no basta: la siembra solo escribe los que faltan, así
# que una base ya creada conserva el texto antiguo indefinidamente. Fue exactamente lo que
# pasó con la referencia metodológica: se corrigió en el código y siguió apareciendo en
# pantalla porque la fila ya existía.
VALORES_A_REEMPLAZAR: dict[str, tuple[tuple[str, ...], str]] = {
    "metodologia": (
        (
            "MPP de Gestión de Riesgo Operacional v022 / ISO 31000:2018",
            "MPP de Gestión de Riesgo Operacional v022",
        ),
        "Gestión de Riesgo Operacional · ISO 31000:2018",
    ),
}


PARAMETROS_BASE: tuple[tuple[str, str, str, str], ...] = (
    # (clave, valor, grupo, descripción)
    ("entidad", settings.ENTIDAD, "general", "Razón social de la entidad."),
    ("metodologia", settings.METODOLOGIA, "general", "Marco metodológico declarado."),
    ("moneda", "PEN", "general", "Moneda de registro de impactos y pérdidas."),
    # ─── Calibración metodológica que la entidad debe resolver ───
    ("escala_criticidad", metodologia.ESCALA_DEFECTO, "calibracion",
     "Cómo se calcula el score: «factores» usa los factores de la escala configurada; "
     "«normalizada» usa los niveles 1 a 5 (hasta 25). Determina la lectura de los umbrales."),
    # Umbrales de criticidad del score
    ("umbral_moderado", str(metodologia.UMBRAL_MODERADO), "umbrales",
     "Score por encima del cual el riesgo es Moderado."),
    ("umbral_alto", str(metodologia.UMBRAL_ALTO), "umbrales",
     "Score por encima del cual el riesgo es Alto."),
    ("umbral_muy_alto", str(metodologia.UMBRAL_MUY_ALTO), "umbrales",
     "Score por encima del cual el riesgo es Muy alto."),
    # Apetito y tolerancia
    ("apetito", str(metodologia.APETITO_DEFECTO), "apetito",
     "Score máximo aceptable sin tratamiento (apetito de riesgo)."),
    ("tolerancia", str(metodologia.TOLERANCIA_DEFECTO), "apetito",
     "Score máximo tolerado antes de declarar el riesgo inaceptable."),
    ("apetito_perdida_pct", "0.45", "apetito",
     "Porcentaje sugerido al declarar un ejercicio nuevo. El apetito de pérdida vigente se "
     "aprueba por año en Administración → Apetito de pérdida, sobre el patrimonio efectivo."),
    ("tolerancia_perdida_pct", "0.65", "apetito",
     "Porcentaje sugerido al declarar un ejercicio nuevo. La tolerancia vigente se aprueba "
     "por año, sobre el patrimonio efectivo al cierre."),
    # Rangos de impacto económico
    ("rangos_impacto_soles", json.dumps(
        [{"hasta": t, "criticidad": n} for t, n in metodologia.RANGOS_IMPACTO_SOLES]),
     "umbrales", "Rangos de criticidad según la estimación de impacto en soles."),
    # Efectividad de controles
    ("efectividad_fuerte", str(metodologia.EFECTIVIDAD_FUERTE), "controles",
     "Solidez por encima de la cual el control es Fuerte."),
    ("efectividad_moderada", str(metodologia.EFECTIVIDAD_MODERADA), "controles",
     "Solidez por encima de la cual el control es Moderado."),
    ("escalas_valoracion", json.dumps({
        "probabilidad": [
            {"etiqueta": n.etiqueta, "factor": n.factor, "criterio": n.criterio}
            for n in metodologia.ESCALA_PROBABILIDAD
        ],
        "impacto": [
            {"etiqueta": n.etiqueta, "factor": n.factor, "criterio": n.criterio}
            for n in metodologia.ESCALA_IMPACTO
        ],
     }, ensure_ascii=False), "escalas",
     "Las dos escalas de cinco niveles con su etiqueta, su factor y su criterio. Cada entidad "
     "usa su propia progresión: una puede ser geométrica y otra lineal de 1 a 5. Se edita en Administración → Escalas de valoración."),
    ("tipos_riesgo", json.dumps(
        [{"codigo": t.codigo, "nombre": t.nombre, "perfil": t.perfil}
         for t in metodologia.TIPOS_RIESGO], ensure_ascii=False), "taxonomia",
     "Las categorías de riesgo de la entidad. Cada una declara su PERFIL, que es lo que el "
     "motor lee: «operacional» exige factor y categoría de evento de pérdida; «informacion» "
     "exige activo y dimensión afectada y no se valora en soles; «simple» no exige ninguno de "
     "los dos. El código entra en el correlativo del riesgo (R-OPE-001), así que cambiarlo en "
     "una categoría que ya tiene riesgos registrados los deja con el código anterior."),
    ("agregacion_controles", metodologia.AGREGACION_DEFECTO, "calibracion",
     "Cómo se combinan varios controles sobre un mismo riesgo: «capas» (defensa en "
     "profundidad, recomendado), «promedio» (media simple) o «mejor» (solo el "
     "control más sólido)."),
    ("efecto_por_tipo_control", "true", "calibracion",
     "Si es verdadero, los controles preventivos reducen la probabilidad y los detectivos y "
     "correctivos reducen el impacto, como clasifica COSO. Si es falso, todos reducen la "
     "probabilidad, que es la lectura más simple."),
    ("factor_mitigacion", str(metodologia.FACTOR_MITIGACION), "calibracion",
     "Proporción de la probabilidad que un control perfecto puede eliminar, de 0 a 1. "
     "Con 0.5 un control impecable solo reduce el riesgo a la mitad; con 1 lo lleva a cero."),
    ("pesos_diseno", json.dumps(metodologia.PESOS_DISENO), "controles",
     "Pesos de las variables de evaluación de diseño."),
    ("pesos_ejecucion", json.dumps(metodologia.PESOS_EJECUCION), "controles",
     "Pesos de las variables de evaluación de ejecución."),
    # Ciclo de gestión
    ("frecuencia_evaluacion_meses", "12", "ciclo",
     "Periodicidad por defecto para reevaluar un riesgo."),
    ("frecuencia_evaluacion_control_meses", "6", "ciclo",
     "Periodicidad por defecto para reevaluar un control."),
    ("dias_aviso_plan", "15", "ciclo",
     "Días de antelación para avisar del vencimiento de un plan de acción."),
    ("dias_aviso_evaluacion", "30", "ciclo",
     "Días de antelación para avisar de una reevaluación pendiente."),
    ("max_replanteos_plan", "2", "ciclo",
     "Cantidad máxima de reprogramaciones admitidas para un plan de acción."),
    # Prefijos de codificación
    ("prefijo_riesgo", "R", "codificacion", "Prefijo de los códigos de riesgo (R-SIC-001)."),
    ("prefijo_control", "C", "codificacion", "Prefijo de los códigos de control."),
    ("prefijo_plan", "PA", "codificacion", "Prefijo de los códigos de plan de acción."),
    ("prefijo_evento", "EV", "codificacion", "Prefijo de los códigos de evento de pérdida."),
    ("prefijo_kri", "KRI", "codificacion", "Prefijo de los códigos de indicador."),
    # ── Política de acceso ───────────────────────────────────────────────────
    #
    # Estos cinco viven acá y no solo en el archivo de configuración porque son decisiones de
    # política, no de instalación: quien las ajusta es el responsable de seguridad, no quien
    # instaló el sistema, y hacerlo no debería exigir editar un archivo ni reiniciar el
    # servicio. El valor del .env sigue sirviendo como punto de partida la primera vez.
    (
        "inactividad_minutos", str(settings.INACTIVIDAD_MINUTOS), "acceso",
        "Minutos de inactividad tras los cuales la sesión se cierra sola. El refresco "
        "automático de la campana no cuenta como actividad. Con 0 se desactiva.",
    ),
    (
        "max_intentos_fallidos", str(settings.MAX_INTENTOS_FALLIDOS), "acceso",
        "Intentos fallidos consecutivos de una cuenta antes de bloquearla.",
    ),
    (
        "bloqueo_minutos", str(settings.BLOQUEO_MINUTOS), "acceso",
        "Cuántos minutos dura el bloqueo de una cuenta por intentos fallidos.",
    ),
    (
        "sesion_maxima_minutos", str(settings.TOKEN_MINUTES), "acceso",
        "Duración máxima de una sesión aunque se esté usando. Vence el primero de los dos "
        "plazos: este o el de inactividad.",
    ),
    (
        "escalamiento_dias", "2", "acceso",
        "Días después del vencimiento en que el aviso copia al jefe directo del encargado. "
        "Admite varios separados por coma —«2,5,10»— para insistir escalando. Escribe «0» para "
        "desactivarlo; dejarlo vacío no lo desactiva, porque un parámetro en blanco vuelve al "
        "valor de fábrica.",
    ),
    (
        "login_max_por_origen", str(settings.LOGIN_MAX_POR_IP), "acceso",
        "Intentos fallidos admitidos por dirección de origen antes de frenar. Protege de que "
        "alguien tantee muchas cuentas distintas desde un mismo sitio.",
    ),
)


# ─────────────────────────────────────────────────────────────────────────────
# Siembra inicial
# ─────────────────────────────────────────────────────────────────────────────


def sembrar(db: Session) -> dict[str, int]:
    """Crea roles base y parámetros por defecto. Idempotente."""
    creados = {"roles": 0, "parametros": 0}

    existentes = set(db.execute(select(Rol.nombre)).scalars().all())

    for nombre, definicion in security.ROLES_BASE.items():
        if nombre in existentes:
            continue
        db.add(
            Rol(
                nombre=nombre,
                descripcion=definicion["descripcion"],
                permisos=definicion["permisos"],
                del_sistema=True,
            )
        )
        creados["roles"] += 1

    claves = {c for (c,) in db.execute(select(Configuracion.clave)).all()}
    for clave, valor, grupo, descripcion in PARAMETROS_BASE:
        if clave in claves:
            continue
        db.add(Configuracion(clave=clave, valor=valor, grupo=grupo, descripcion=descripcion))
        creados["parametros"] += 1

    creados["roles_sincronizados"] = sincronizar_roles_base(db)
    normalizacion = normalizar_usuarios(db)
    creados["usuarios_normalizados"] = normalizacion["normalizados"]
    creados["colisiones_de_usuario"] = normalizacion["colisiones"]
    creados["reemplazados"] = reemplazar_obsoletos(db)

    if (creados["roles"] or creados["parametros"] or creados["reemplazados"]
            or creados["roles_sincronizados"] or creados["usuarios_normalizados"]):
        db.commit()
    return creados

def sincronizar_roles_base(db: Session) -> int:
    """
    Alinea los permisos de los roles base con lo que define el código.

    Los permisos de cada rol se guardan en la base, y la siembra solo crea los roles que
    faltan: un rol ya existente conserva la lista con que se creó. Eso significa que renombrar
    o añadir un permiso en el código no llega a una instalación en marcha, y el rol se queda
    con nombres de permiso que ya no existen —o sin los nuevos— sin que nada avise.

    Es el mismo problema que tuvieron los parámetros con la referencia metodológica, y aquí es
    más grave: un permiso obsoleto en un rol no da error, simplemente no concede nada, así que
    el usuario descubre que no puede hacer algo sin que el sistema pueda explicarle por qué.

    Solo se tocan los roles marcados como del sistema. Los roles propios de la entidad son
    suyos y no se alteran.
    """
    sincronizados = 0
    for nombre, definicion in security.ROLES_BASE.items():
        rol = db.execute(
            select(Rol).where(Rol.nombre == nombre, Rol.del_sistema == True)
        ).scalar_one_or_none()
        if rol is None:
            continue
        esperados = list(definicion["permisos"])
        if sorted(rol.permisos or []) != sorted(esperados):
            rol.permisos = esperados
            rol.descripcion = definicion["descripcion"]
            db.add(rol)
            sincronizados += 1
    return sincronizados


def normalizar_usuarios(db: Session) -> dict:
    """
    Pasa a minúsculas los nombres de usuario de una instalación anterior.

    El nombre no distingue mayúsculas desde ahora, pero una base creada antes puede tener
    «Ana.Torres», y peor: puede tener «Ana.Torres» Y «ana.torres» como dos cuentas distintas,
    porque nada lo impedía.

    Los que se pueden normalizar sin colisión se normalizan. Los que colisionan **no se tocan**:
    fusionar dos cuentas es una decisión con consecuencias —cuál conserva los permisos, qué pasa
    con lo que cada una registró— y no corresponde tomarla en un arranque silencioso. Se
    informan para que alguien las resuelva.
    """
    from app.domain.models import Usuario

    filas = list(db.execute(select(Usuario)).scalars().all())
    por_minuscula: dict[str, list[Usuario]] = {}
    for fila in filas:
        por_minuscula.setdefault((fila.usuario or "").lower(), []).append(fila)

    normalizados, colisiones = 0, []
    for minuscula, cuentas in por_minuscula.items():
        if len(cuentas) > 1:
            colisiones.append({
                "nombre": minuscula,
                "cuentas": [{"id": c.id, "usuario": c.usuario, "nombre": c.nombre}
                            for c in cuentas],
            })
            continue
        cuenta = cuentas[0]
        if cuenta.usuario != minuscula:
            cuenta.usuario = minuscula
            db.add(cuenta)
            normalizados += 1

    return {"normalizados": normalizados, "colisiones": colisiones}


def reemplazar_obsoletos(db: Session) -> int:
    """
    Sustituye los valores de parámetros que quedaron obsoletos en instalaciones anteriores.

    La siembra es idempotente y solo escribe lo que falta, así que cambiar el valor por
    defecto de un parámetro no afecta a una base que ya existe: la fila antigua sobrevive.
    Solo se reemplaza si el valor guardado coincide exactamente con uno de los conocidos como
    obsoletos; si la entidad lo personalizó, su texto se respeta.
    """
    reemplazados = 0
    for clave, (obsoletos, nuevo) in VALORES_A_REEMPLAZAR.items():
        fila = db.execute(
            select(Configuracion).where(Configuracion.clave == clave)
        ).scalar_one_or_none()
        if fila is not None and (fila.valor or "").strip() in obsoletos:
            fila.valor = nuevo
            db.add(fila)
            reemplazados += 1
    return reemplazados



# ─────────────────────────────────────────────────────────────────────────────
# Lectura de parámetros
# ─────────────────────────────────────────────────────────────────────────────



def leer(db: Session, clave: str, defecto: str | None = None) -> str | None:
    # No se cachea aquí: `leer` sirve también valores que un reporte necesita AL INSTANTE tras
    # cambiarlos (calibración, umbrales, metodología). La caché anti-saturación se aplica, de
    # forma acotada, solo a los parámetros de política que se leen en CADA petición
    # (ver `valor_de_acceso`), que son los que de verdad golpean la base.
    fila = db.execute(
        select(Configuracion).where(Configuracion.clave == clave)
    ).scalar_one_or_none()
    return fila.valor if fila else defecto


def leer_numero(db: Session, clave: str, defecto: float) -> float:
    valor = leer(db, clave)
    try:
        return float(valor) if valor is not None else defecto
    except (TypeError, ValueError):
        return defecto



def umbrales(db: Session) -> dict[str, float]:
    """Umbrales de criticidad vigentes, listos para pasar al motor metodológico."""
    return {
        "moderado": leer_numero(db, "umbral_moderado", metodologia.UMBRAL_MODERADO),
        "alto": leer_numero(db, "umbral_alto", metodologia.UMBRAL_ALTO),
        "muy_alto": leer_numero(db, "umbral_muy_alto", metodologia.UMBRAL_MUY_ALTO),
    }


def modo_escala(db: Session) -> str:
    """Modo de escala vigente. Si el valor guardado no es válido, se usa el de partida."""
    valor = (leer(db, "escala_criticidad", metodologia.ESCALA_DEFECTO) or "").strip().lower()
    return valor if valor in metodologia.MODOS_ESCALA else metodologia.ESCALA_DEFECTO


def factor_mitigacion(db: Session) -> float:
    """Proporción de la probabilidad que los controles pueden mitigar, acotada a [0, 1]."""
    valor = leer_numero(db, "factor_mitigacion", metodologia.FACTOR_MITIGACION)
    return min(1.0, max(0.0, valor))


def tipos_riesgo(db: Session) -> tuple:
    """
    Las categorías de riesgo vigentes en la entidad, con su perfil.

    Se lee del parámetro y no de la constante: la constante es el punto de partida de una
    instalación nueva, no la taxonomía de nadie en particular.
    """
    crudo = leer(db, "tipos_riesgo", "")
    try:
        datos = json.loads(crudo) if crudo else None
    except (json.JSONDecodeError, TypeError):
        datos = None
    return metodologia.tipos_desde(datos if isinstance(datos, list) else None)


def escalas(db: Session) -> tuple[tuple, tuple]:
    """
    Las dos escalas de valoración vigentes en la entidad.

    Si el parámetro está ausente o malformado se devuelven las de referencia: un JSON corrupto no
    debe dejar al motor de cálculo sin escala.
    """
    crudo = leer(db, "escalas_valoracion", "")
    try:
        datos = json.loads(crudo) if crudo else None
    except (json.JSONDecodeError, TypeError):
        datos = None
    return metodologia.escalas_desde(datos)


def modo_agregacion(db: Session) -> str:
    """Modo de agregación de controles vigente."""
    valor = (leer(db, "agregacion_controles", metodologia.AGREGACION_DEFECTO) or "").strip().lower()
    return valor if valor in metodologia.MODOS_AGREGACION else metodologia.AGREGACION_DEFECTO


def efecto_por_tipo(db: Session) -> bool:
    """Si el tipo de control determina sobre qué dimensión actúa."""
    return (leer(db, "efecto_por_tipo_control", "true") or "").strip().lower() in (
        "true", "1", "si", "sí", "verdadero"
    )


def calibracion(db: Session) -> dict:
    """Las dos decisiones de calibración y los umbrales que las acompañan."""
    u = umbrales(db)
    ap, tol = apetito_tolerancia(db)
    modo = modo_escala(db)
    escala_p, escala_i = escalas(db)
    return {
        "escala_criticidad": modo,
        "score_maximo": metodologia.score_maximo(modo, escala_p, escala_i),
        "escalas": {
            "probabilidad": [
                {"nivel": n.nivel, "etiqueta": n.etiqueta, "factor": n.factor,
                 "criterio": n.criterio} for n in escala_p
            ],
            "impacto": [
                {"nivel": n.nivel, "etiqueta": n.etiqueta, "factor": n.factor,
                 "criterio": n.criterio} for n in escala_i
            ],
        },
        "agregacion_controles": modo_agregacion(db),
        "efecto_por_tipo_control": efecto_por_tipo(db),
        "factor_mitigacion": factor_mitigacion(db),
        "umbrales": u,
        "apetito": ap,
        "tolerancia": tol,
    }


def apetito_tolerancia(db: Session) -> tuple[float, float]:
    return (
        leer_numero(db, "apetito", metodologia.APETITO_DEFECTO),
        leer_numero(db, "tolerancia", metodologia.TOLERANCIA_DEFECTO),
    )


def escribir(db: Session, clave: str, valor: str) -> Configuracion:
    fila = db.execute(
        select(Configuracion).where(Configuracion.clave == clave)
    ).scalar_one_or_none()
    if fila is None:
        fila = Configuracion(clave=clave, valor=valor, grupo="general")
    else:
        fila.valor = valor
    db.add(fila)
    cache.invalidar(f"config:{clave}")  # el cambio se refleja sin esperar a que expire la caché
    return fila


# ─────────────────────────────────────────────────────────────────────────────
# Política de acceso, leída en caliente
#
# Estas funciones existen para que el código no consulte `settings` directamente en los cinco
# sitios donde importa. Leen el valor guardado —que se ajusta desde Administración → Parámetros—
# y caen al del archivo de configuración si el parámetro todavía no existe, que es el caso de una
# base recién creada antes de la siembra.
#
# Se lee en cada uso y no se guarda en memoria a propósito: un valor cacheado obligaría a
# reiniciar el sistema para que un cambio surta efecto, que es justamente lo que se quería
# evitar. El costo es una consulta por operación de acceso, sobre una tabla de treinta filas.
# ─────────────────────────────────────────────────────────────────────────────



def valor_de_acceso(db: Session, clave: str) -> int:
    """
    Un solo valor de la política, para no traer los cinco cuando hace falta uno.

    Se cachea unos segundos (anti-saturación de la base): estos parámetros se consultan en CADA
    petición —el control de inactividad de la sesión— y en cada ingreso, y casi nunca cambian.
    Cualquier escritura sobre la tabla de parámetros invalida su clave (ver el enganche ORM al
    final del módulo), así que un cambio en Administración se refleja enseguida.
    """
    defectos = {
        "inactividad_minutos": settings.INACTIVIDAD_MINUTOS,
        "max_intentos_fallidos": settings.MAX_INTENTOS_FALLIDOS,
        "bloqueo_minutos": settings.BLOQUEO_MINUTOS,
        "sesion_maxima_minutos": settings.TOKEN_MINUTES,
        "login_max_por_origen": settings.LOGIN_MAX_POR_IP,
    }
    if clave not in defectos:
        raise KeyError(clave)
    return cache.obtener(
        f"config:{clave}", lambda: int(leer_numero(db, clave, defectos[clave]))
    )


# ─────────────────────────────────────────────────────────────────────────────
# Invalidación de la caché de parámetros
#
# Cualquier escritura sobre la tabla de parámetros —por la vía que sea, mientras pase por el
# ORM— borra el valor cacheado de esa clave. Así un cambio hecho en Administración se refleja
# de inmediato en el control de inactividad y en la política de intentos, sin esperar a que la
# caché expire ni depender de que cada punto de escritura se acuerde de invalidar.
# ─────────────────────────────────────────────────────────────────────────────
from sqlalchemy import event as _event  # noqa: E402


@_event.listens_for(Configuracion, "after_insert")
@_event.listens_for(Configuracion, "after_update")
@_event.listens_for(Configuracion, "after_delete")
def _invalidar_cache_parametro(_mapper, _conexion, objetivo) -> None:  # noqa: ANN001
    cache.invalidar(f"config:{objetivo.clave}")
