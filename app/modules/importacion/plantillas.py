"""
Definición de las plantillas de importación.

Cada entidad se describe una sola vez: sus columnas, qué es obligatorio, qué valores admite
y cómo se resuelven las referencias a otros registros. De esa definición salen tres cosas —
la plantilla de Excel, la validación del archivo cargado y el alta efectiva— así que no
pueden desalinearse entre sí.

Dos criterios que sostienen el módulo:

*Las referencias van por código o por nombre, nunca por identificador interno.* Se aceptan los dos
porque quien llena la plantilla tiene delante el nombre del área o del aplicativo, y el código
interno puede no conocerlo; además algunos catálogos —los aplicativos, los perfiles— no tienen
código en absoluto. Si el mismo texto coincidiera con dos registros, el sistema lo dice en lugar
de adivinar. Quien llena la plantilla
escribe «R-OPE-001», que puede leer en el sistema, y no un número de base de datos que no
significa nada y cambia entre instalaciones.

*El alta reutiliza el mismo servicio que la API.* Un riesgo importado pasa por la misma
validación, la misma codificación y el mismo cálculo que uno registrado en el formulario. Si
la importación tuviera su propia lógica de alta se convertiría en una puerta trasera que se
salta las reglas de la metodología, y bastaría un archivo para dejar la matriz incoherente.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.models import NIVELES_PROCESO

from app.core import metodologia

# Códigos de categoría que la lista desplegable del libro ofrece. La plantilla se construye al
# importar el módulo, sin sesión de base, así que usa el catálogo de referencia. Si la entidad
# reconfiguró sus categorías, el libro admite igual lo que se escriba: quien valida contra el
# catálogo vigente es el servicio de importación, que sí tiene la base delante.
CODIGOS_TIPO: tuple[str, ...] = tuple(t.codigo for t in metodologia.TIPOS_RIESGO)

# ─────────────────────────────────────────────────────────────────────────────
# Descripción de una columna
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class Columna:
    titulo: str
    campo: str
    tipo: str = "texto"          # texto, entero, decimal, fecha, si_no
    obligatoria: bool = False
    opciones: tuple[str, ...] = ()
    ayuda: str = ""
    ancho: int = 22
    ejemplo: str = ""
    # Referencia a otro registro por su código: («entidad», «campo destino»)
    referencia: tuple[str, str] | None = None
    minimo: float | None = None
    maximo: float | None = None
    # Largo máximo del texto. No se escribe a mano: lo deduce `largo_maximo()` del modelo, así
    # no puede quedarse desfasado cuando alguien amplía una columna en la base.
    largo: int | None = None


@dataclass
class Plantilla:
    clave: str
    nombre: str
    hoja: str
    descripcion: str
    orden: int                    # en qué orden conviene cargar las plantillas
    columnas: list[Columna] = field(default_factory=list)
    requiere: tuple[str, ...] = ()   # qué debe existir antes de cargar esta
    notas: tuple[str, ...] = ()


NIVELES = tuple(str(n) for n in (1, 2, 3, 4, 5))
SI_NO = ("Sí", "No")


def _niveles_probabilidad() -> str:
    return " · ".join(
        f"{e.nivel}={e.etiqueta}" for e in metodologia.ESCALA_PROBABILIDAD
    )


def _niveles_impacto() -> str:
    return " · ".join(f"{e.nivel}={e.etiqueta}" for e in metodologia.ESCALA_IMPACTO)


# ─────────────────────────────────────────────────────────────────────────────
# Plantillas
# ─────────────────────────────────────────────────────────────────────────────

# Con qué tabla se corresponde cada plantilla. Sirve para deducir el largo máximo de cada
# columna de texto sin repetirlo acá: la fuente es el modelo, y una sola.
MODELOS: dict[str, str] = {
    "areas": "Area",
    "procesos": "Proceso",
    "subprocesos": "Subproceso",
    "activos": "ActivoInformacion",
    "riesgos": "Riesgo",
    "controles": "Control",
    "planes": "PlanAccion",
    "eventos": "EventoRiesgo",
    "indicadores": "Kri",
    "mediciones": "MedicionKri",
    "cargos": "Cargo",
    "aplicativos": "Aplicativo",
    "perfiles": "PerfilAcceso",
}


def largo_maximo(clave: str, campo: str) -> int | None:
    """
    Cuántos caracteres admite una columna, según el modelo.

    Se consulta al modelo y no a una constante escrita en la plantilla porque las dos cosas
    se desincronizan: se amplía la columna en la base y la plantilla sigue rechazando por el
    largo viejo, o peor, al revés —la plantilla acepta y la base rechaza la carga entera con
    «String or binary data would be truncated», que no dice qué fila arreglar—.
    """
    nombre = MODELOS.get(clave)
    if not nombre:
        return None
    from app.domain import models

    modelo = getattr(models, nombre, None)
    columna = getattr(modelo, "__table__", None)
    if columna is None or campo not in columna.c:
        return None
    return getattr(columna.c[campo].type, "length", None)


PLANTILLAS: dict[str, Plantilla] = {}


def _registrar(p: Plantilla) -> Plantilla:
    # Cada columna de texto hereda el largo de su columna en la base, para que la plantilla no
    # acepte un valor que la base va a rechazar.
    for columna in p.columnas:
        if columna.largo is None:
            columna.largo = largo_maximo(p.clave, columna.campo)
    PLANTILLAS[p.clave] = p
    return p


_registrar(Plantilla(
    clave="areas",
    nombre="Áreas",
    hoja="Areas",
    orden=1,
    descripcion="Unidades organizativas y su línea de defensa.",
    notas=(
        "Cárgalas primero: los procesos y los riesgos se asignan a un área.",
        "La línea de defensa es 1 para áreas operativas, 2 para riesgos y cumplimiento, "
        "3 para auditoría interna.",
    ),
    columnas=[
        Columna("Código", "codigo", obligatoria=True, ancho=12, ejemplo="OPE",
                ayuda="Identificador corto y único del área."),
        Columna("Nombre", "nombre", obligatoria=True, ancho=34, ejemplo="Operaciones"),
        Columna("Responsable", "responsable", ancho=26, ejemplo="Jefatura de Operaciones"),
        Columna("Correo del responsable", "correo_responsable", ancho=28,
                ejemplo="operaciones@b89.io",
                ayuda="Se usa para los avisos de vencimiento."),
        Columna("Línea de defensa", "linea_defensa", tipo="entero", opciones=("1", "2", "3"),
                ancho=15, ejemplo="1", minimo=1, maximo=3),
    ],
))

_registrar(Plantilla(
    clave="procesos",
    nombre="Procesos",
    hoja="Procesos",
    orden=2,
    descripcion="Inventario de procesos, base para identificar riesgos por proceso.",
    requiere=("areas",),
    notas=(
        "El área se indica por su código, tal como aparece en la plantilla de Áreas.",
        "La criticidad no se declara acá: se fija en cada subproceso, y el proceso toma "
        "automáticamente la más alta de los suyos.",
    ),
    columnas=[
        Columna("Código", "codigo", obligatoria=True, ancho=12, ejemplo="PR-001"),
        Columna("Nombre", "nombre", obligatoria=True, ancho=38,
                ejemplo="Desembolso de créditos"),
        Columna("Descripción", "descripcion", ancho=40),
        Columna("Tipo", "tipo", opciones=("Estratégico", "Operativo", "Apoyo"),
                ancho=14, ejemplo="Operativo"),
        Columna("Código del área", "area_id", ancho=16, ejemplo="OPE",
                referencia=("area", "codigo"),
                ayuda="Código del área a la que pertenece el proceso."),
        Columna("Responsable", "responsable", ancho=26),
        Columna("Correo del responsable", "correo_responsable", ancho=28,
                ejemplo="jefatura.operaciones@b89.io",
                ayuda="Sin correo, a esa persona no le llega ningún aviso del sistema."),
    ],
))

_registrar(Plantilla(
    clave="subprocesos",
    nombre="Subprocesos",
    hoja="Subprocesos",
    orden=3,
    descripcion="Tramos de cada proceso, con su criticidad y su responsable. Es donde se "
                "valora la criticidad: un proceso amplio no tiene un solo nivel.",
    requiere=("procesos",),
    notas=(
        "El proceso se indica por su código, tal como aparece en la plantilla de Procesos.",
        "Un subproceso sin responsable hereda el del proceso: déjalo vacío si es el mismo.",
    ),
    columnas=[
        Columna("Código", "codigo", obligatoria=True, ancho=14, ejemplo="PR-001.1"),
        Columna("Nombre", "nombre", obligatoria=True, ancho=40,
                ejemplo="Negociación y Apertura de Depósitos a Plazo",
                ayuda="Solo el nombre. La explicación va en la columna de descripción."),
        Columna("Descripción", "descripcion", ancho=48,
                ejemplo="Tesorería envía los reportes a BCR y SBS dentro del horario de corte.",
                ayuda="Sin límite de caracteres. Es donde va el detalle que no cabe en el "
                      "nombre."),
        Columna("Código del proceso", "proceso_id", obligatoria=True, ancho=18,
                ejemplo="PR-001", referencia=("proceso", "codigo"),
                ayuda="Código del proceso al que pertenece este subproceso."),
        Columna("Criticidad", "criticidad", tipo="lista", opciones=NIVELES_PROCESO, ancho=12,
                ejemplo="Alto",
                ayuda="Bajo, Medio o Alto. Determina la prioridad en la matriz de riesgos."),
        Columna("Responsable", "responsable", ancho=26, ejemplo="Silvia Macchiavello"),
        Columna("Correo del responsable", "correo_responsable", ancho=28,
                ejemplo="fclavo@b89.io"),
    ],
))

_registrar(Plantilla(
    clave="activos",
    nombre="Activos de información",
    hoja="Activos",
    orden=3,
    descripcion="Inventario de activos con su valoración de confidencialidad, integridad y "
                "disponibilidad.",
    requiere=("procesos",),
    notas=(
        "La criticidad del activo la calcula el sistema: es el máximo de sus tres "
        "dimensiones, no su promedio: una sola dimensión comprometida basta para un incidente."
        "Cada dimensión se valora de 1 a 5.",
        "Los riesgos de seguridad de la información anclan su impacto en estos activos, así "
        "que conviene cargarlos antes que la matriz.",
    ),
    columnas=[
        Columna("Código", "codigo", obligatoria=True, ancho=12, ejemplo="AI-001"),
        Columna("Nombre", "nombre", obligatoria=True, ancho=38,
                ejemplo="Base de datos de clientes"),
        Columna("Tipo", "tipo", ancho=22, ejemplo="Base de datos",
                opciones=("Información", "Base de datos", "Aplicación", "Infraestructura",
                          "Servicio de terceros", "Documento físico", "Personal")),
        Columna("Clasificación", "clasificacion", ancho=16, ejemplo="Confidencial",
                opciones=("Público", "Interno", "Confidencial", "Secreto")),
        Columna("Propietario", "propietario", ancho=26),
        Columna("Custodio", "custodio", ancho=26),
        Columna("Confidencialidad", "confidencialidad", tipo="entero", obligatoria=True,
                opciones=NIVELES, ancho=16, ejemplo="5", minimo=1, maximo=5),
        Columna("Integridad", "integridad", tipo="entero", obligatoria=True,
                opciones=NIVELES, ancho=13, ejemplo="5", minimo=1, maximo=5),
        Columna("Disponibilidad", "disponibilidad", tipo="entero", obligatoria=True,
                opciones=NIVELES, ancho=15, ejemplo="4", minimo=1, maximo=5),
        Columna("Código del proceso", "proceso_id", ancho=17, ejemplo="PR-001",
                referencia=("proceso", "codigo")),
        Columna("RTO en horas", "rto_horas", tipo="decimal", ancho=13, ejemplo="4", minimo=0),
        Columna("RPO en horas", "rpo_horas", tipo="decimal", ancho=13, ejemplo="1", minimo=0),
    ],
))

_registrar(Plantilla(
    clave="riesgos",
    nombre="Riesgos",
    hoja="Riesgos",
    orden=4,
    descripcion="Matriz de riesgos con su valoración inherente.",
    requiere=("procesos", "activos"),
    notas=(
        "El código lo genera el sistema según el tipo: R-OPE-001, R-SIC-001, R-REG-001. "
        "No lo escribas.",
        "En riesgo operacional (RO) el factor y la categoría de evento son obligatorios.",
        "En riesgo de seguridad de la información (SI) son obligatorios la dimensión y el "
        "activo afectado, y NO se admite el impacto en soles: su impacto se ancla en la "
        "valoración del activo en la dimensión comprometida.",
        "El impacto estimado en soles es propio del riesgo operacional (RO) y de "
        "continuidad del negocio (CN).",
        f"Probabilidad: {_niveles_probabilidad()}.",
        f"Impacto: {_niveles_impacto()}.",
    ),
    columnas=[
        Columna("Tipo", "tipo", obligatoria=True, opciones=CODIGOS_TIPO, ancho=8,
                ejemplo=CODIGOS_TIPO[0], ayuda="Código de la categoría de riesgo de la "
                                    "política de la entidad."),
        Columna("Nombre del riesgo", "nombre", obligatoria=True, ancho=46,
                ejemplo="Desembolso a un cliente con documentación incompleta",
                ayuda="Redáctalo como un evento que puede ocurrir, no como una debilidad."),
        Columna("Causa", "causa", ancho=38),
        Columna("Consecuencia", "consecuencia", ancho=38),
        Columna("Factor de riesgo", "factor_ro", opciones=metodologia.FACTORES_RO, ancho=24,
                ejemplo="Procesos internos", ayuda="Obligatorio en riesgo operacional."),
        Columna("Categoría de evento", "tipo_evento", opciones=metodologia.TIPOS_EVENTO,
                ancho=34, ejemplo="Ejecución, entrega y gestión de procesos",
                ayuda="Las siete categorías de Basilea. Obligatoria en riesgo operacional."),
        Columna("Dimensión afectada", "dimension_si", opciones=metodologia.DIMENSIONES_SI,
                ancho=18, ayuda="Obligatoria en riesgo de seguridad de la información."),
        Columna("Código del proceso", "proceso_id", ancho=17, ejemplo="PR-001",
                referencia=("proceso", "codigo")),
        Columna("Código del área", "area_id", ancho=16, ejemplo="OPE",
                referencia=("area", "codigo")),
        Columna("Responsable", "responsable", ancho=26, ejemplo="Jefatura de Operaciones"),
        Columna("Correo del responsable", "correo_responsable", ancho=28),
        Columna("Nivel de probabilidad", "nivel_probabilidad", tipo="entero", obligatoria=True,
                opciones=NIVELES, ancho=18, ejemplo="4", minimo=1, maximo=5),
        Columna("Nivel de impacto", "nivel_impacto", tipo="entero", obligatoria=True,
                opciones=NIVELES, ancho=16, ejemplo="4", minimo=1, maximo=5),
        Columna("Impacto estimado S/", "impacto_soles", tipo="decimal", ancho=18,
                ejemplo="150000", minimo=0,
                ayuda="Solo en RO y CN. Déjalo vacío en riesgo de seguridad: ahí el impacto "
                      "se ancla en el activo y el sistema rechaza el importe."),
        Columna("Cómo se calculó el impacto", "sustento_impacto", ancho=46,
                ejemplo="120 operaciones/mes × S/ 850 de ticket medio × 3 días de "
                        "indisponibilidad, según el histórico de 2025.",
                ayuda="Opcional. Supuestos, fuentes y cálculo del importe. Sin límite de "
                      "caracteres."),
        Columna("Códigos de activos afectados", "activos", ancho=28, ejemplo="",
                referencia=("activo", "codigo"),
                ayuda="Obligatorio en riesgo SI. Uno o varios códigos separados por punto y "
                      "coma, por ejemplo «AI-001; AI-003»."),
        Columna("Estrategia", "estrategia", opciones=metodologia.ESTRATEGIAS_TRATAMIENTO, ancho=14,
                ejemplo="Reducir"),
        Columna("Justificación de la estrategia", "justificacion_estrategia", ancho=38),
    ],
))

_registrar(Plantilla(
    clave="controles",
    nombre="Controles",
    hoja="Controles",
    orden=5,
    descripcion="Controles que mitigan cada riesgo. Su código lo deriva el sistema del riesgo.",
    requiere=("riesgos",),
    notas=(
        "Todo control pertenece a un riesgo: el código del riesgo es obligatorio.",
        "El código del control lo genera el sistema: C-OPE-001.1, C-OPE-001.2, y así.",
        "Las nueve calificaciones son opcionales, pero si cargas alguna debes cargar las "
        "nueve: con una sola en blanco no hay solidez y el riesgo residual no se calcula.",
        "Cada calificación va de 0 a 100.",
    ),
    columnas=[
        Columna("Código del riesgo", "riesgo_id", obligatoria=True, ancho=17,
                ejemplo="R-OPE-001", referencia=("riesgo", "codigo")),
        Columna("Nombre del control", "nombre", obligatoria=True, ancho=46,
                ejemplo="Verificación documental de doble firma previa al desembolso"),
        Columna("Descripción", "descripcion", ancho=38),
        Columna("Tipo", "tipo", opciones=("Preventivo", "Detectivo", "Correctivo"), ancho=14,
                ejemplo="Preventivo"),
        Columna("Naturaleza", "naturaleza",
                opciones=("Manual", "Semiautomático", "Automático"), ancho=16,
                ejemplo="Manual"),
        Columna("Frecuencia", "frecuencia", opciones=metodologia.FRECUENCIAS,
                ancho=15, ejemplo="Mensual"),
        Columna("Responsable", "responsable", ancho=26),
        Columna("Correo del responsable", "correo_responsable", ancho=28),
        Columna("Evidencia esperada", "evidencia_esperada", ancho=34,
                ejemplo="Acta de arqueo firmada por el cajero y el supervisor"),
        Columna("Según su diseño", "d_segun_diseno", tipo="entero", ancho=15,
                ejemplo="100", minimo=0, maximo=100),
        Columna("Oportunidad", "d_oportunidad", tipo="entero", ancho=13, ejemplo="75",
                minimo=0, maximo=100),
        Columna("Periodicidad", "d_periodicidad", tipo="entero", ancho=13, ejemplo="75",
                minimo=0, maximo=100),
        Columna("Asignación", "d_asignacion", tipo="entero", ancho=13, ejemplo="100",
                minimo=0, maximo=100),
        Columna("Documentación", "d_documentacion", tipo="entero", ancho=14, ejemplo="75",
                minimo=0, maximo=100),
        Columna("Constancia", "d_constancia", tipo="entero", ancho=13, ejemplo="75",
                minimo=0, maximo=100),
        Columna("Materialización", "e_materializacion", tipo="entero", ancho=15,
                ejemplo="75", minimo=0, maximo=100),
        Columna("Diseño y cobertura", "e_diseno_cobertura", tipo="entero", ancho=17,
                ejemplo="75", minimo=0, maximo=100),
        Columna("Evidencia", "e_evidencia", tipo="entero", ancho=13, ejemplo="50",
                minimo=0, maximo=100),
        Columna("Evaluado por", "evaluado_por", ancho=24),
    ],
))

_registrar(Plantilla(
    clave="planes",
    nombre="Planes de acción",
    hoja="Planes",
    orden=6,
    descripcion="Planes que corrigen la debilidad de un control.",
    requiere=("controles",),
    notas=(
        "Un plan corrige la debilidad de un control: indica el código del control y el "
        "riesgo se deriva de él.",
        "Si la acción consiste en crear un control que todavía no existe, deja el control "
        "en blanco e indica el código del riesgo.",
        "El código del plan lo genera el sistema: PA-001, PA-002, y así.",
    ),
    columnas=[
        Columna("Código del control", "control_id", ancho=18, ejemplo="C-OPE-001.1",
                referencia=("control", "codigo"),
                ayuda="El control cuya debilidad corrige el plan."),
        Columna("Código del riesgo", "riesgo_id", ancho=17, ejemplo="",
                referencia=("riesgo", "codigo"),
                ayuda="Solo si el plan consiste en crear un control que no existe."),
        Columna("Acción", "accion", obligatoria=True, ancho=50,
                ejemplo="Implementar validación automática de documentación en el core"),
        Columna("Origen", "origen", ancho=24, ejemplo="Debilidad de control",
                opciones=("Debilidad de control", "Evaluación de riesgos",
                          "Evento de pérdida", "Indicador en alerta", "Auditoría interna",
                          "Requerimiento regulatorio", "Revisión de seguimiento")),
        Columna("Prioridad", "prioridad", opciones=("Baja", "Media", "Alta", "Crítica"),
                ancho=12, ayuda="Si se omite, se deduce de la criticidad del riesgo."),
        Columna("Responsable", "responsable", ancho=26, ejemplo="Jefatura de TI"),
        Columna("Correo del responsable", "correo_responsable", ancho=28),
        Columna("Fecha de inicio", "fecha_inicio", tipo="fecha", ancho=15,
                ejemplo="2026-08-01"),
        Columna("Fecha de compromiso", "fecha_compromiso", tipo="fecha", obligatoria=True,
                ancho=17, ejemplo="2026-11-30"),
    ],
))

_registrar(Plantilla(
    clave="eventos",
    nombre="Eventos de pérdida",
    hoja="Eventos",
    orden=7,
    descripcion="Eventos materializados, con su pérdida y su causa raíz.",
    requiere=("riesgos",),
    notas=(
        "La pérdida neta y la severidad las calcula el sistema; no las escribas.",
        "Si asocias el evento a un riesgo, hereda su clasificación y el sistema compara "
        "la frecuencia observada con la probabilidad estimada.",
        "La recuperación no puede superar la pérdida bruta.",
    ),
    columnas=[
        Columna("Título", "titulo", obligatoria=True, ancho=46,
                ejemplo="Faltante de efectivo en agencia Centro"),
        Columna("Descripción", "descripcion", ancho=38),
        Columna("Código del riesgo", "riesgo_id", ancho=17, ejemplo="R-OPE-002",
                referencia=("riesgo", "codigo")),
        Columna("Factor de riesgo", "factor_ro", opciones=metodologia.FACTORES_RO, ancho=24,
                ayuda="Si se omite, se hereda del riesgo."),
        Columna("Categoría de evento", "tipo_evento", opciones=metodologia.TIPOS_EVENTO,
                ancho=34, ayuda="Si se omite, se hereda del riesgo."),
        Columna("Fecha de ocurrencia", "fecha_ocurrencia", tipo="fecha", ancho=17,
                ejemplo="2026-05-10"),
        Columna("Fecha de descubrimiento", "fecha_descubrimiento", tipo="fecha", ancho=19,
                ejemplo="2026-05-12"),
        Columna("Fecha de contabilización", "fecha_contabilizacion", tipo="fecha", ancho=19),
        Columna("Pérdida bruta S/", "perdida_bruta", tipo="decimal", ancho=16,
                ejemplo="12000", minimo=0),
        Columna("Recuperación S/", "recuperacion", tipo="decimal", ancho=16, ejemplo="4000",
                minimo=0),
        Columna("Pérdida evitada S/", "perdida_potencial", tipo="decimal", ancho=17,
                ejemplo="20000", minimo=0,
                ayuda="Lo que los controles impidieron perder."),
        Columna("Causa raíz", "causa_raiz", ancho=42,
                ejemplo="Ausencia de arqueo intermedio en el turno de tarde"),
        Columna("Lección aprendida", "leccion_aprendida", ancho=38),
        Columna("Reportado a la SBS", "reportado_sbs", tipo="si_no", opciones=SI_NO,
                ancho=16),
    ],
))

_registrar(Plantilla(
    clave="indicadores",
    nombre="Indicadores (KRI)",
    hoja="Indicadores",
    orden=8,
    descripcion="Indicadores clave de riesgo con sus umbrales.",
    requiere=("riesgos",),
    notas=(
        "El sentido define cómo se lee el indicador: «ascendente» si un valor más alto es "
        "peor, «descendente» si es al revés.",
        "En un indicador ascendente los umbrales deben ir verde ≤ ámbar ≤ rojo; en uno "
        "descendente al contrario. El sistema rechaza un orden incoherente.",
        "El código lo genera el sistema: KRI-01, KRI-02, y así.",
    ),
    columnas=[
        Columna("Nombre", "nombre", obligatoria=True, ancho=44,
                ejemplo="Faltantes de caja detectados en el mes"),
        Columna("Tipo", "tipo", opciones=CODIGOS_TIPO, ancho=8, ejemplo=CODIGOS_TIPO[0]),
        Columna("Fórmula", "formula", ancho=36,
                ejemplo="Número de arqueos con diferencia / mes"),
        Columna("Fuente de datos", "fuente_datos", ancho=26),
        Columna("Unidad", "unidad", ancho=12, ejemplo="casos"),
        Columna("Sentido", "sentido", obligatoria=True,
                opciones=("ascendente", "descendente"), ancho=14, ejemplo="ascendente"),
        Columna("Umbral verde", "umbral_verde", tipo="decimal", obligatoria=True, ancho=14,
                ejemplo="1"),
        Columna("Umbral ámbar", "umbral_ambar", tipo="decimal", obligatoria=True, ancho=14,
                ejemplo="3"),
        Columna("Umbral rojo", "umbral_rojo", tipo="decimal", obligatoria=True, ancho=14,
                ejemplo="5"),
        Columna("Frecuencia", "frecuencia",
                opciones=("Diaria", "Semanal", "Mensual", "Trimestral", "Semestral", "Anual"),
                ancho=14, ejemplo="Mensual"),
        Columna("Código del riesgo", "riesgo_id", ancho=17, ejemplo="R-OPE-002",
                referencia=("riesgo", "codigo")),
        Columna("Responsable", "responsable", ancho=26),
        Columna("Correo del responsable", "correo_responsable", ancho=28),
    ],
))

_registrar(Plantilla(
    clave="mediciones",
    nombre="Mediciones de indicadores",
    hoja="Mediciones",
    orden=9,
    descripcion="Serie histórica de los indicadores. Sirve para cargar meses anteriores.",
    requiere=("indicadores",),
    notas=(
        "Una fila por medición. El periodo se deriva de la fecha y de la frecuencia del "
        "indicador.",
        "El semáforo lo calcula el sistema comparando el valor con los umbrales; no lo "
        "escribas.",
        "No se admiten fechas futuras ni dos mediciones del mismo periodo para un mismo "
        "indicador.",
    ),
    columnas=[
        Columna("Código del indicador", "kri_id", obligatoria=True, ancho=19,
                ejemplo="KRI-01", referencia=("kri", "codigo")),
        Columna("Fecha de la medición", "fecha", tipo="fecha", obligatoria=True, ancho=18,
                ejemplo="2026-05-31"),
        Columna("Valor", "valor", tipo="decimal", obligatoria=True, ancho=12, ejemplo="2"),
        Columna("Comentario", "comentario", ancho=44),
        Columna("Registrado por", "registrado_por", ancho=24),
    ],
))


def por_orden() -> list[Plantilla]:
    """Plantillas en el orden en que conviene cargarlas."""
    return sorted(PLANTILLAS.values(), key=lambda p: p.orden)

# ── Matriz de accesos ────────────────────────────────────────────────────────
#
# Van al final del orden de carga porque la matriz se llena cuando ya existen los cargos y los
# aplicativos, y los cargos se apoyan en las áreas.

_registrar(Plantilla(
    clave="cargos",
    nombre="Cargos",
    hoja="Cargos",
    orden=10,
    descripcion="Puestos de la entidad. Son las filas de la matriz de accesos.",
    notas=(
        "La matriz mapea CARGOS, no personas: describe el acceso que corresponde a una "
        "posición, y lo que tenga cada persona se compara contra eso.",
        "El área es opcional pero conviene ponerla: permite revisar los accesos por unidad.",
    ),
    columnas=[
        Columna("Nombre del cargo", "nombre", obligatoria=True, ancho=38,
                ejemplo="Analista de Créditos",
                ayuda="Debe ser único. No distingue mayúsculas."),
        Columna("Área", "area", ancho=26, ejemplo="NEG",
                referencia=("area", "codigo"),
                ayuda="El código o el nombre del área, como prefieras: el sistema acepta los dos."),
        Columna("Descripción", "descripcion", ancho=44,
                ejemplo="Evalúa y propone la aprobación de créditos hasta su nivel de "
                        "autonomía."),
    ],
))

_registrar(Plantilla(
    clave="aplicativos",
    nombre="Aplicativos",
    hoja="Aplicativos",
    orden=11,
    descripcion="Sistemas de la entidad. Son las columnas de la matriz de accesos.",
    notas=(
        "Marca como crítico el aplicativo cuya indisponibilidad o mal uso afecta directamente "
        "la operación o la información de los clientes.",
        "Si el aplicativo ya está inventariado como activo de información, indícalo: así la "
        "matriz de accesos y la valoración de criticidad hablan del mismo objeto.",
    ),
    columnas=[
        Columna("Nombre del aplicativo", "nombre", obligatoria=True, ancho=32,
                ejemplo="Core financiero"),
        Columna("Responsable", "responsable", ancho=28, ejemplo="Jefatura de TI",
                ayuda="Quién administra los accesos de este aplicativo."),
        Columna("Crítico", "critico", tipo="booleano", opciones=("Sí", "No"), ancho=10,
                ejemplo="Sí"),
        Columna("Activo de información", "activo_informacion", ancho=30,
                ejemplo="AI-001",
                referencia=("activo", "codigo"),
                ayuda="El código o el nombre del activo, si corresponde."),
        Columna("Descripción", "descripcion", ancho=44,
                ejemplo="Registro de operaciones, cuentas y saldos."),
    ],
))

_registrar(Plantilla(
    clave="aprobaciones_perfil",
    nombre="Aprobaciones de perfiles",
    hoja="AprobacionesPerfil",
    orden=12,
    descripcion="Quién aprobó el alcance de cada perfil del sistema y quién lo ejecutó.",
    notas=(
        "Sirve para cargar de una vez el histórico de aprobaciones que ya está documentado en "
        "actas, en lugar de teclearlo perfil por perfil.",
        "La instantánea de permisos se toma del alcance ACTUAL del perfil al cargar la fila. Si "
        "el perfil cambió desde la aprobación que estás registrando, el sistema lo marcará como "
        "desvío, que es lo correcto: significa que hay un cambio sin autorizar.",
        "Los perfiles administrativos se rechazan: tienen todos los permisos por construcción y "
        "aprobar «todo» no documenta nada.",
    ),
    columnas=[
        Columna("Perfil", "rol", obligatoria=True, ancho=26, ejemplo="CISO",
                referencia=("rol", "nombre"),
                ayuda="El nombre del perfil, tal como aparece en Roles y accesos."),
        Columna("Tipo", "tipo", obligatoria=True, ancho=15,
                opciones=("Aprobación", "Modificación", "Revisión"), ejemplo="Aprobación",
                ayuda="Aprobación para la primera; Modificación para un cambio; Revisión para "
                      "una recertificación sin cambios."),
        Columna("Aprobado por", "aprobado_por", obligatoria=True, ancho=26,
                ejemplo="Comité de Riesgos"),
        Columna("Fecha de aprobación", "fecha_aprobacion", tipo="fecha", obligatoria=True,
                ancho=18, ejemplo="2026-07-15"),
        Columna("Ejecutado por", "ejecutado_por", ancho=26, ejemplo="Jefatura de TI",
                ayuda="Quién aplicó el cambio. Que coincida con quien aprueba es un hallazgo "
                      "de segregación de funciones, y el sistema lo marca."),
        Columna("Fecha de ejecución", "fecha_ejecucion", tipo="fecha", ancho=18,
                ejemplo="2026-07-16"),
        Columna("Referencia", "referencia", ancho=24, ejemplo="Acta CR-2026-07",
                ayuda="Acta, ticket o memorando que respalda la decisión."),
        Columna("Observaciones", "observaciones", ancho=46,
                ejemplo="Se amplió el alcance a la matriz de accesos tras la creación del "
                        "módulo."),
    ],
))

_registrar(Plantilla(
    clave="pantallas_aplicativo",
    nombre="Pantallas de aplicativos",
    hoja="PantallasApp",
    orden=13,
    descripcion="Las pantallas, módulos o funciones de cada aplicativo.",
    notas=(
        "Es el nivel que permite juzgar la matriz: saber que un cargo tiene perfil «Usuario» no "
        "dice si el acceso es adecuado; hay que saber qué pantallas concede ese perfil.",
        "Marca como sensible la pantalla cuyo uso indebido tiene consecuencia directa: aprobar "
        "un desembolso, modificar una tasa, cerrar un periodo.",
        "El nivel de cada perfil sobre cada pantalla se asigna después en la pestaña «Qué "
        "concede cada perfil», que es una rejilla y no se presta a cargarse por archivo.",
    ),
    columnas=[
        Columna("Aplicativo", "aplicativo", obligatoria=True, ancho=28,
                ejemplo="Sistema de Créditos", referencia=("aplicativo", "nombre"),
                ayuda="El nombre del aplicativo. También se acepta su código si lo tiene."),
        Columna("Pantalla", "nombre", obligatoria=True, ancho=34,
                ejemplo="Aprobación de desembolsos",
                ayuda="Debe ser única dentro de ese aplicativo."),
        Columna("Sensible", "sensible", tipo="booleano", opciones=("Sí", "No"), ancho=10,
                ejemplo="Sí"),
        Columna("Orden", "orden", tipo="entero", ancho=9, ejemplo="30",
                ayuda="Para ordenar las columnas de la rejilla."),
        Columna("Descripción", "descripcion", ancho=46,
                ejemplo="Autoriza el desembolso de un crédito ya aprobado."),
    ],
))

# ── Perfiles del sistema ─────────────────────────────────────────────────────
#
# Una fila por perfil y una columna por pantalla, en lugar de una fila por cada cruce. Con
# dieciséis pantallas y ocho perfiles, el formato largo serían ciento veintiocho filas para
# describir ocho cosas; así son ocho, y la hoja se lee como la matriz de accesos que ya se usa.
#
# Las columnas se generan a partir del registro de pantallas del sistema: si mañana se añade una,
# la plantilla la trae sin que nadie la escriba acá. Una plantilla con las pantallas escritas a
# mano se habría quedado desfasada en la primera pantalla nueva.

_NIVELES_LEGIBLES = ("Sin acceso", "Solo lectura", "Registro", "Lectura y escritura")


def _columnas_de_perfil() -> list[Columna]:
    from app.core import security

    columnas = [
        Columna("Nombre del perfil", "nombre", obligatoria=True, ancho=28, ejemplo="CISO",
                ayuda="Debe ser único. No distingue mayúsculas."),
        Columna("Descripción", "descripcion", ancho=44,
                ejemplo="Oficial de seguridad de la información."),
    ]
    for pantalla in security.PANTALLAS:
        admite_registro = bool(pantalla.get("registro"))
        columnas.append(Columna(
            pantalla["nombre"], f"pantalla_{pantalla['clave']}",
            ancho=max(14, min(24, len(pantalla["nombre"]) + 2)),
            opciones=_NIVELES_LEGIBLES if admite_registro
                     else ("Sin acceso", "Solo lectura", "Lectura y escritura"),
            ejemplo="Solo lectura",
            ayuda=(pantalla["descripcion"][:110]
                   + ("" if admite_registro
                      else " · Esta pantalla no distingue registro de escritura.")),
        ))
    return columnas


_registrar(Plantilla(
    clave="perfiles",
    nombre="Perfiles del sistema",
    hoja="Perfiles",
    orden=14,
    descripcion="Qué pantallas ve cada perfil del SGR y con qué nivel de acceso.",
    notas=(
        "Una fila por perfil. Cada columna es una pantalla, y en la celda va el nivel: «Sin "
        "acceso», «Solo lectura», «Registro» o «Lectura y escritura».",
        "«Registro» añade información sin modificar lo existente: reporta el avance de su plan, "
        "registra la medición de su indicador, informa un evento. Solo algunas pantallas lo "
        "admiten; en las demás la columna no ofrece esa opción.",
        "Una celda vacía se entiende como «Sin acceso»: no hace falta llenar las dieciséis "
        "columnas de cada perfil, solo aquellas donde concede algo.",
        "Los perfiles se crean; no se modifican los que ya existen. Si un nombre ya está "
        "registrado, esa fila se rechaza y las demás siguen.",
    ),
    columnas=_columnas_de_perfil(),
))

_registrar(Plantilla(
    clave="accesos_perfil_pantalla",
    nombre="Qué concede cada perfil",
    hoja="PerfilPantalla",
    orden=15,
    descripcion="El nivel de cada perfil de acceso sobre cada pantalla de un aplicativo.",
    notas=(
        "Una fila por cada cruce de perfil y pantalla. Es el formato largo y no una rejilla "
        "porque las pantallas cambian de un aplicativo a otro: una hoja con las pantallas como "
        "columnas solo servirá para un aplicativo, y para el siguiente habría que rehacerla.",
        "Carga primero «Aplicativos» y «Pantallas de aplicativos»: esta hoja las referencia, no "
        "las crea. Así un nombre mal escrito se detecta en lugar de producir una pantalla "
        "duplicada que nadie pidió.",
        "El nivel es «Lectura» o «Escritura». Con «Sin acceso» —o la celda vacía— se retira el "
        "acceso si lo hubiera, que es la forma de corregir una carga anterior.",
        "Solo hacen falta las filas donde el perfil concede algo. Los cruces que no aparezcan "
        "quedan sin acceso, que es lo que ya significan en la rejilla.",
    ),
    columnas=[
        Columna("Aplicativo", "aplicativo", obligatoria=True, ancho=28,
                ejemplo="Sistema de Créditos", referencia=("aplicativo", "nombre"),
                ayuda="El nombre del aplicativo, tal como está registrado."),
        Columna("Perfil de acceso", "perfil", obligatoria=True, ancho=26, ejemplo="CISO",
                referencia=("perfil_acceso", "nombre"),
                ayuda="El nombre del perfil. Si no existe, créalo antes en la pestaña "
                      "«Cargos y aplicativos»."),
        Columna("Pantalla", "pantalla", obligatoria=True, ancho=36,
                ejemplo="CONSULTA DE PRECIOS",
                ayuda="El nombre de la pantalla dentro de ESE aplicativo. Dos aplicativos "
                      "pueden tener pantallas con el mismo nombre y no son la misma."),
        Columna("Nivel", "nivel", obligatoria=True, ancho=16,
                opciones=("Lectura", "Escritura", "Sin acceso"), ejemplo="Escritura"),
        Columna("Observación", "observacion", ancho=44,
                ejemplo="Necesario para revisar la parametrización de tasas."),
    ],
))

_registrar(Plantilla(
    clave="matriz_accesos",
    nombre="Matriz de accesos",
    hoja="MatrizAccesos",
    orden=16,
    descripcion="Qué perfil corresponde a cada cargo en cada aplicativo. Es la rejilla de "
                "Vigilancia → Matriz de accesos.",
    requiere=("cargos", "aplicativos"),
    notas=(
        "Una fila por cada cruce de cargo y aplicativo. Es el formato largo y no la rejilla "
        "que se ve en pantalla: con cincuenta cargos y ochenta aplicativos, una hoja de "
        "cincuenta filas por ochenta columnas es imposible de llenar sin equivocarse, y "
        "cualquier aplicativo nuevo obliga a rehacerla.",
        "Carga primero «Cargos» y «Aplicativos»: esta hoja los referencia, no los crea. Así un "
        "nombre mal escrito se detecta en lugar de producir un cargo duplicado que nadie pidió.",
        "Solo hacen falta las filas donde el cargo SÍ tiene acceso. Los cruces que no aparezcan "
        "quedan sin acceso, que es lo que ya significan las celdas vacías de la rejilla. Con "
        "cincuenta cargos y ochenta aplicativos son cuatro mil cruces, y la gran mayoría son "
        "«sin acceso».",
        "Con «Sin acceso» —o la celda vacía en la columna del perfil— se RETIRA el acceso si "
        "estaba declarado. Es la forma de corregir una carga anterior sin entrar a la base.",
        "El perfil debe existir. Los que trae el sistema son Administrador, Supervisor, "
        "Usuario, Consulta, CISO y Sin acceso; si la entidad usa otros nombres, créalos antes "
        "en Administración → Matriz de accesos.",
    ),
    columnas=[
        Columna("Cargo", "cargo", obligatoria=True, ancho=38,
                ejemplo="ANALISTA CONTABLE", referencia=("cargo", "nombre"),
                ayuda="El nombre del cargo, tal como está registrado. No distingue mayúsculas."),
        Columna("Aplicativo", "aplicativo", obligatoria=True, ancho=30,
                ejemplo="ADMIN HORNET", referencia=("aplicativo", "nombre"),
                ayuda="El nombre del aplicativo, tal como está registrado."),
        Columna("Perfil que le corresponde", "perfil", obligatoria=True, ancho=26,
                ejemplo="Consulta", referencia=("perfil_acceso", "nombre"),
                ayuda="Administrador, Supervisor, Usuario, Consulta, CISO o Sin acceso."),
        Columna("Observación", "observacion", ancho=46,
                ejemplo="Requiere consulta de saldos para la conciliación diaria."),
        Columna("Aprobado por", "aprobado_por", ancho=28, ejemplo="Comité de Riesgos",
                ayuda="Quién autorizó que este cargo tenga este perfil. Queda como sustento."),
        Columna("Fecha de aprobación", "fecha_aprobacion", tipo="fecha", ancho=18,
                ejemplo="2026-03-15"),
    ],
))
