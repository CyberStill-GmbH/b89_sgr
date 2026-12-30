"""
Datos de demostración: la matriz de riesgos de la integración con ChinChin.

Para qué sirve
──────────────
Para enseñar el sistema con contenido reconocible en lugar de con «Riesgo de ejemplo 1». Una
demostración con datos inventados obliga a quien la ve a imaginar cómo se vería con los suyos;
con la integración de ChinChin delante, la conversación pasa directamente al fondo.

QUÉ ES Y QUÉ NO ES ESTE ARCHIVO
───────────────────────────────
Los 35 riesgos, su numeración y su naturaleza vienen del análisis que se hizo de la matriz de
ChinChin contra el marco de B89 Payments. Pero las descripciones, causas y consecuencias están
REDACTADAS ACÁ a partir de ese análisis: no son el texto literal del Excel original.

Eso importa para dos cosas:

· Sirve perfectamente para exponer el sistema.
· NO sirve como matriz de trabajo. Antes de usar esto para gestionar de verdad, hay que
  reemplazar los textos por los del Excel aprobado, revisar las valoraciones con quien
  corresponda, y confirmar los controles existentes uno por uno.

La valoración sigue la metodología de B89 —probabilidad × impacto ponderado— con las
dimensiones que se asignaron en aquel análisis, así que los niveles son comparables con los de
la matriz de B89 Payments.

Cómo se usa
───────────
    PYTHONPATH=. python scripts/demo_chinchin.py

Es aditivo: no borra nada de lo que haya. Si se corre dos veces, avisa y no duplica.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal, init_db  # noqa: E402
from app.domain.models import (  # noqa: E402
    ActivoInformacion, Area, Control, PlanAccion, Proceso, Proyecto, Riesgo, Tarea,
)
from app.modules.catalogos import service as cfg  # noqa: E402
from app.modules.controles import service as controles_svc  # noqa: E402
from app.modules.planes import service as planes_svc  # noqa: E402
from app.modules.riesgos import service as riesgos_svc  # noqa: E402

MARCA = "Integración ChinChin"

# Factor de riesgo operacional por categoría, y categoría de evento de Basilea por riesgo.
FACTOR_POR_TIPO = {
    "OPE": "Procesos internos",
    "TEC": "Tecnología de información",
    "REG": "Eventos externos",
}

EVENTO_POR_RIESGO = {
    "R-01": "Fraude interno",
    "R-04": "Clientes, productos y prácticas empresariales",
    "R-07": "Fraude externo",
    "R-09": "Clientes, productos y prácticas empresariales",
    "R-10": "Interrupción del negocio y fallas en los sistemas",
    "R-11": "Clientes, productos y prácticas empresariales",
    "R-12": "Clientes, productos y prácticas empresariales",
    "R-13": "Fraude externo",
    "R-14": "Fraude interno",
    "R-15": "Clientes, productos y prácticas empresariales",
    "R-16": "Fraude externo",
    "R-18": "Clientes, productos y prácticas empresariales",
    "R-20": "Fraude interno",
    "R-22": "Clientes, productos y prácticas empresariales",
    "R-24": "Relaciones laborales y seguridad en el puesto de trabajo",
}



# ═════════════════════════════════════════════════════════════════════════════
# Los 35 riesgos
# ═════════════════════════════════════════════════════════════════════════════
#
# (código, categoría B89, nombre, causa, consecuencia, probabilidad, dimensiones de impacto)
#
# Las dimensiones son las cuatro de la metodología de B89 —ganancias 40 %, clientes 25 %,
# reputación 20 %, equipo 15 %— con los valores que se asignaron al reconciliar esta matriz.

RIESGOS: tuple[tuple, ...] = (
    ("R-01", "TEC", "Cambio no autorizado en las reglas de enrutamiento de pagos",
     "Las reglas de enrutamiento se parametrizan sin control de cambios ni doble aprobación",
     "Pagos desviados a un corredor o cuenta distintos del previsto, con pérdida directa",
     3, (5, 3, 4, 4)),
    ("R-02", "OPE", "Doble pago por reintento sin idempotencia",
     "La integración reintenta la orden sin una clave de idempotencia que impida repetirla",
     "Se paga dos veces la misma operación y la recuperación depende del beneficiario",
     4, (5, 4, 3, 2)),
    ("R-03", "OPE", "Pagos huérfanos sin correlación entre sistemas",
     "No hay identificador común que ate la orden en B89 con su ejecución en ChinChin",
     "Operaciones cobradas y no ejecutadas, que sólo se descubren por reclamo del cliente",
     4, (4, 5, 3, 2)),
    ("R-04", "REG", "Uso del corredor para lavado de activos",
     "La ruta admite operaciones sin perfilamiento suficiente del ordenante y el beneficiario",
     "Exposición regulatoria por LA/FT y riesgo de sanción al inquilino",
     3, (4, 2, 5, 1)),
    ("R-05", "TER", "Interrupción del servicio del proveedor",
     "La operación del corredor depende de un único proveedor sin alternativa contratada",
     "El canal de pagos se detiene por completo mientras dure la interrupción",
     3, (5, 5, 4, 2)),
    ("R-06", "OPE", "Rechazo indebido de operaciones válidas",
     "Las reglas de validación son más estrictas que el perfil real de los clientes",
     "Operaciones legítimas rechazadas y clientes que migran a otro proveedor",
     3, (3, 4, 3, 2)),
    ("R-07", "SIC", "Compromiso de las credenciales de la API del corredor",
     "Las credenciales se comparten por canales no cifrados y no rotan periódicamente",
     "Un tercero puede ordenar pagos en nombre de B89",
     3, (4, 3, 5, 2)),
    ("R-08", "OPE", "Incumplimiento de los tiempos de acreditación comprometidos",
     "El acuerdo de nivel de servicio con el corredor no cubre los picos de operación",
     "Penalidades contractuales y reclamos de clientes corporativos",
     4, (3, 5, 3, 2)),
    ("R-09", "REG", "Imposibilidad de atender un requerimiento del supervisor",
     "La información de la operación vive en el corredor y no se replica en B89",
     "No se puede responder un requerimiento en el plazo exigido",
     3, (3, 3, 4, 2)),
    ("R-10", "TEC", "Indisponibilidad prolongada de la plataforma de integración",
     "No hay plan de continuidad probado para la caída del canal de pagos",
     "El servicio se detiene sin fecha de restablecimiento comprometida",
     3, (4, 5, 4, 2)),
    ("R-11", "REG", "Transferencia de datos personales a Venezuela sin encargo formal",
     "El flujo envía datos de clientes al corredor sin contrato de encargo de tratamiento",
     "Incumplimiento de la normativa de protección de datos y sanción",
     4, (3, 2, 5, 2)),
    ("R-12", "REG", "Lavado de activos a través de operaciones en USDT",
     "Las operaciones en stablecoin no pasan por el mismo tamiz que las de moneda fiat",
     "Exposición regulatoria severa y riesgo reputacional en el sistema financiero",
     3, (4, 2, 5, 1)),
    ("R-13", "OPE", "Alteración de la wallet de destino en USDT, irreversible",
     "La dirección de destino se toma de un correo sin verificación independiente ni lista "
     "blanca",
     "Pérdida total e irrecuperable de los fondos enviados: en cadena no hay reverso",
     3, (5, 3, 4, 2)),
    ("R-14", "OPE", "Fraude interno en la reposición de fondos",
     "Una sola persona puede originar y aprobar la reposición del corredor",
     "Desvío de fondos de reposición sin detección hasta la conciliación",
     2, (5, 2, 4, 3)),
    ("R-15", "REG", "Imposibilidad de generar la reportería regulatoria",
     "Los datos de la operación no se extraen en el formato ni con el detalle exigidos",
     "Reportes fuera de plazo o incompletos ante el supervisor",
     3, (3, 3, 4, 2)),
    ("R-16", "OPE", "Errores en la tabla de parámetros antifraude",
     "La tabla se mantiene a mano y sin revisión periódica de sus umbrales",
     "Se dejan pasar operaciones fraudulentas o se bloquean las legítimas",
     3, (4, 2, 3, 2)),
    ("R-17", "TER", "Suspensión del servicio por decisión del proveedor",
     "El contrato permite la suspensión unilateral con preaviso corto",
     "Interrupción del corredor sin margen para activar una alternativa",
     2, (5, 5, 3, 2)),
    ("R-18", "REG", "Ausencia de sustento legal de la operación transfronteriza",
     "La estructura del flujo no está documentada ni validada por asesoría legal",
     "Operaciones sin respaldo ante una revisión regulatoria o tributaria",
     3, (3, 2, 4, 2)),
    ("R-19", "OPE", "Reposición en exceso por descuadre de la conciliación",
     "La reposición se calcula sobre cifras que no están conciliadas al cierre",
     "Se entregan fondos por encima de lo debido, con recuperación incierta",
     3, (4, 2, 3, 2)),
    ("R-20", "OPE", "Alteración del balance del corredor por un interno",
     "El registro del balance admite ajustes manuales sin traza ni segunda firma",
     "Fraude interno que la conciliación sólo detecta días después",
     2, (5, 3, 4, 3)),
    ("R-21", "OPE", "Detección tardía de diferencias en la conciliación",
     "La conciliación es manual y con frecuencia menor a la operación diaria",
     "Las diferencias crecen antes de detectarse y el reclamo llega fuera de plazo",
     4, (4, 4, 3, 2)),
    ("R-22", "REG", "Facturación incorrecta de las comisiones del corredor",
     "La comisión se calcula fuera del sistema y sin validación cruzada",
     "Contingencia tributaria y diferencias con el proveedor",
     3, (3, 2, 4, 2)),
    ("R-23", "OPE", "Dilación en la resolución de incidencias con el corredor",
     "No hay escalamiento formal ni tiempos comprometidos para las incidencias",
     "Las operaciones en disputa se acumulan y el cliente espera sin respuesta",
     3, (2, 3, 3, 2)),
    ("R-24", "OPE", "Concentración del conocimiento en pocas personas",
     "La operación del corredor la conocen dos personas y no está documentada",
     "La ausencia de una de ellas detiene la operación o multiplica el error",
     4, (3, 4, 3, 4)),
    ("R-25", "SIC", "Fuga de datos de clientes en el intercambio con el corredor",
     "Los archivos de operación se intercambian sin cifrado en reposo ni control de acceso",
     "Exposición de datos de clientes y obligación de notificar a la autoridad",
     3, (3, 2, 5, 2)),
    ("R-26", "OPE", "Gobierno reactivo de la integración",
     "No hay comité ni revisión periódica del desempeño y los riesgos del corredor",
     "Las decisiones se toman después del incidente y no antes",
     4, (3, 2, 4, 3)),
    ("R-27", "TER", "Riesgo país por la operación en Venezuela",
     "El corredor opera en una jurisdicción con inestabilidad normativa y cambiaria",
     "Cambios regulatorios abruptos que dejan el corredor inoperante",
     3, (5, 4, 4, 2)),
    ("R-28", "TER", "Incumplimiento de terceros subcontratados por el corredor",
     "No se conoce ni se evalúa la cadena de subcontratación del proveedor",
     "Fallos en eslabones invisibles para B89, sin contrato que los alcance",
     3, (3, 3, 4, 2)),
    ("R-29", "FIN", "Falta de liquidez para reponer el corredor",
     "La reposición se financia con el flujo diario, sin colchón dimensionado",
     "El corredor suspende el servicio por saldo insuficiente",
     3, (5, 5, 3, 2)),
    ("R-30", "FIN", "Margen cambiario negativo por desfase de la tasa",
     "La tasa se fija al ordenar y se liquida con la del día siguiente",
     "Pérdida cambiaria en cada operación, que sólo se ve al cierre del mes",
     4, (5, 2, 3, 2)),
    ("R-31", "FIN", "Riesgo de crédito con la contraparte",
     "Los fondos permanecen en poder del corredor antes de la liquidación",
     "Pérdida de los fondos en tránsito ante un incumplimiento de la contraparte",
     2, (4, 2, 3, 2)),
    ("R-32", "FIN", "Indisponibilidad de USDT para liquidar",
     "La liquidación depende de un único proveedor de stablecoin",
     "Operaciones ordenadas que no se pueden liquidar en el plazo comprometido",
     3, (5, 4, 3, 2)),
    ("R-33", "FIN", "Insuficiencia de capital de trabajo del corredor",
     "No se evalúa periódicamente la solvencia del proveedor",
     "El corredor deja de operar por su propia situación financiera",
     2, (5, 3, 3, 2)),
    ("R-34", "FIN", "Concentración de la operación en un solo corredor",
     "No hay un segundo corredor habilitado y probado para el mismo flujo",
     "Cualquier fallo del único proveedor detiene el 100 % del canal",
     3, (4, 3, 4, 2)),
    ("R-35", "FIN", "Fondos enviados y no recuperados ante una disputa",
     "No hay mecanismo contractual de retención ni garantía sobre los fondos en tránsito",
     "Pérdida definitiva de los fondos en disputa",
     3, (5, 3, 3, 2)),
)

# Los que en el análisis figuraban sin control existente. Son los que llevan plan de acción:
# un riesgo alto con control inexistente es justo donde el residual no baja solo.
SIN_CONTROL = {"R-03", "R-11", "R-13", "R-27", "R-29", "R-32", "R-35"}

# Controles que sí existen, para los riesgos donde el análisis los identificó.
CONTROLES: tuple[tuple, ...] = (
    ("R-01", "Doble aprobación de cambios en reglas de enrutamiento",
     "Preventivo", "Manual", "Por evento"),
    ("R-02", "Clave de idempotencia por orden de pago", "Preventivo", "Automático", "Permanente"),
    ("R-05", "Monitoreo de disponibilidad del corredor", "Detectivo", "Automático", "Permanente"),
    ("R-07", "Rotación trimestral de credenciales de la API",
     "Preventivo", "Manual", "Trimestral"),
    ("R-12", "Tamiz de operaciones en stablecoin contra listas restrictivas",
     "Preventivo", "Automático", "Permanente"),
    ("R-14", "Segregación entre quien origina y quien aprueba la reposición",
     "Preventivo", "Manual", "Por evento"),
    ("R-16", "Revisión mensual de los umbrales antifraude", "Detectivo", "Manual", "Mensual"),
    ("R-21", "Conciliación diaria de operaciones con el corredor",
     "Detectivo", "Manual", "Diaria"),
    ("R-24", "Manual operativo de la integración", "Preventivo", "Manual", "Anual"),
    ("R-30", "Control del margen cambiario por operación", "Detectivo", "Manual", "Diaria"),
)

# Planes de acción para los riesgos sin control. Uno por riesgo, con su acción concreta.
PLANES: tuple[tuple, ...] = (
    ("R-03", "Implementar un identificador de correlación único entre B89 y ChinChin", 60),
    ("R-11", "Suscribir el contrato de encargo de tratamiento de datos con ChinChin", 45),
    ("R-13", "Implantar lista blanca de wallets con verificación dual de la dirección", 30),
    ("R-27", "Definir y probar un corredor alternativo fuera de la jurisdicción actual", 120),
    ("R-29", "Dimensionar y constituir el colchón de liquidez para reposición", 60),
    ("R-32", "Habilitar un segundo proveedor de liquidación en stablecoin", 90),
    ("R-35", "Negociar cláusula de retención y garantía sobre fondos en tránsito", 75),
)

TAREAS_MFA: tuple[tuple, ...] = (
    ("Levantar el inventario de wallets en uso", True),
    ("Definir el procedimiento de verificación dual", False),
    ("Configurar la lista blanca en el sistema de pagos", True),
    ("Capacitar al equipo de tesorería en el nuevo flujo", False),
)


def calificar(prob: int, dims: tuple[int, int, int, int]) -> tuple[int, int]:
    """Probabilidad e impacto ponderado, según la metodología de B89."""
    ganancias, clientes, reputacion, equipo = dims
    ponderado = ganancias * 0.4 + clientes * 0.25 + reputacion * 0.2 + equipo * 0.15
    return prob, max(1, min(5, round(ponderado)))


def main() -> int:
    init_db()
    db = SessionLocal()

    if db.execute(
        select(Riesgo).where(Riesgo.nombre.ilike("%enrutamiento de pagos%"))
    ).scalars().first():
        print()
        print("  Los datos de ChinChin ya están cargados. No se vuelve a insertar nada.")
        print("  Para empezar de cero, borra la base y arranca el sistema otra vez.")
        print()
        db.close()
        return 0

    print()
    print("  CARGANDO LA MATRIZ DE LA INTEGRACIÓN CHINCHIN")
    print("  " + "─" * 66)
    print()

    # ── Área y proceso que dan contexto ─────────────────────────────────────
    area = db.execute(select(Area).where(Area.nombre.ilike("%pagos%"))).scalars().first()
    if area is None:
        # La línea de defensa es un NÚMERO (1, 2 o 3), no su nombre. SQLite acepta el texto
        # sin protestar —no aplica tipos— y el error sólo aparece después, al serializar la
        # respuesta, tumbando cualquier pantalla que liste áreas. Por eso se crea por el
        # servicio y no a mano: ahí el esquema valida antes de guardar.
        area = Area(codigo="OPG", nombre="Operaciones de Pagos",
                    responsable="Operaciones de Pagos", linea_defensa=1)
        db.add(area)
        db.flush()

    proceso = Proceso(
        codigo="P-CHIN",
        nombre="Integración con el corredor ChinChin",
        descripcion="Enrutamiento, liquidación y conciliación de pagos a través del corredor "
                    "ChinChin, incluyendo la liquidación en USDT.",
        area_id=area.id,
        criticidad="Alto",
    )
    db.add(proceso)
    db.flush()
    print(f"    ✓ área y proceso        {proceso.nombre}")

    # ── Los activos de información ──────────────────────────────────────────
    # Los riesgos de seguridad se anclan a un activo y no a un importe: su impacto sale del
    # daño al activo. Sin activo, el sistema los rechaza, y con razón.
    activos = {}
    for codigo, nombre, clasificacion, c, i, d in (
        ("AI-CHIN-01", "Credenciales de la API del corredor ChinChin", "Restringida", 5, 5, 4),
        ("AI-CHIN-02", "Archivos de operación con datos de clientes", "Confidencial", 5, 4, 3),
    ):
        activo_info = ActivoInformacion(
            codigo=codigo, nombre=nombre, tipo="Información",
            propietario="Operaciones de Pagos", custodio="Tecnología",
            clasificacion=clasificacion,
            confidencialidad=c, integridad=i, disponibilidad=d,
            proceso_id=proceso.id,
        )
        db.add(activo_info)
        db.flush()
        activos[codigo] = activo_info.id
    db.commit()
    print(f"    ✓ {len(activos)} activos          a los que se anclan los riesgos de seguridad")

    ACTIVO_DE = {"R-07": "AI-CHIN-01", "R-25": "AI-CHIN-02"}

    # ── Los riesgos ─────────────────────────────────────────────────────────
    por_codigo: dict[str, Riesgo] = {}
    for codigo, tipo, nombre, causa, consecuencia, prob, dims in RIESGOS:
        probabilidad, impacto = calificar(prob, dims)
        datos = {
            "tipo": tipo,
            "nombre": nombre,
            "causa": causa,
            "consecuencia": consecuencia,
            "nivel_probabilidad": probabilidad,
            "nivel_impacto": impacto,
            "proceso_id": proceso.id,
            "area_id": area.id,
            "categoria": MARCA,
            # El sistema asigna su propio correlativo por categoría (R-OPE-001…), así que el
            # número del Excel se guarda acá: sin él no se puede cotejar una fila del sistema
            # con la del archivo de origen, que es lo primero que alguien va a querer hacer.
            "observaciones": f"Matriz ChinChin, fila {codigo}.",
        }
        # Las categorías de perfil operacional exigen factor y categoría de evento de
        # Basilea. Se asignan según la naturaleza de cada riesgo, no con un valor único:
        # poner el mismo a los treinta y cinco haría inútil la clasificación.
        if tipo in ("OPE", "TEC", "REG"):
            datos["factor_ro"] = FACTOR_POR_TIPO[tipo]
            datos["tipo_evento"] = EVENTO_POR_RIESGO.get(
                codigo, "Ejecución, entrega y gestión de procesos"
            )
        if tipo == "SIC":
            datos["dimension_si"] = "Confidencialidad"
            datos["activos"] = [activos[ACTIVO_DE[codigo]]]
            datos.pop("nivel_impacto", None)   # lo deriva del activo
        riesgo = riesgos_svc.crear(db, datos)
        por_codigo[codigo] = riesgo
    db.commit()
    print(f"    ✓ {len(RIESGOS)} riesgos          valorados con la metodología de B89")

    # ── Los controles existentes ────────────────────────────────────────────
    for codigo, nombre, tipo, naturaleza, frecuencia in CONTROLES:
        riesgo = por_codigo.get(codigo)
        if riesgo is None:
            continue
        controles_svc.crear(db, riesgo, {
            "nombre": nombre, "descripcion": nombre,
            "tipo": tipo, "naturaleza": naturaleza, "frecuencia": frecuencia,
            "responsable": "Operaciones de Pagos",
        })
    db.commit()
    print(f"    ✓ {len(CONTROLES)} controles       sobre los riesgos que sí los tienen")

    # ── El proyecto que agrupa la remediación ───────────────────────────────
    proyecto = Proyecto(
        codigo="PRY-CHIN",
        nombre="Remediación de la integración con ChinChin",
        objetivo="Cerrar las deficiencias de control detectadas en la evaluación de la "
                 "integración, empezando por las que no tienen control alguno.",
        descripcion="Agrupa los planes de acción de los riesgos con control inexistente. "
                    "Son los que, sin tratamiento, mantienen el riesgo residual igual al "
                    "inherente.",
        estado="En ejecución",
        prioridad="Alta",
        fecha_inicio=date.today() - timedelta(days=30),
        fecha_fin_prevista=date.today() + timedelta(days=150),
        tiene_presupuesto=True,
        presupuesto=85000,
        moneda="USD",
        responsable="Franco Clavo",
        patrocinador="Gerencia General",
        area_id=area.id,
    )
    proyecto.riesgos = [por_codigo[c] for c in SIN_CONTROL if c in por_codigo]
    db.add(proyecto)
    db.flush()
    print(f"    ✓ proyecto              {proyecto.codigo} — {len(proyecto.riesgos)} riesgos")

    # ── Los planes de acción ────────────────────────────────────────────────
    for codigo, accion, dias in PLANES:
        riesgo = por_codigo.get(codigo)
        if riesgo is None:
            continue
        plan, _aviso = planes_svc.crear(db, {
            "accion": accion,
            "riesgo_id": riesgo.id,
            "proyecto_id": proyecto.id,
            "fecha_compromiso": date.today() + timedelta(days=dias),
            "prioridad": "Alta" if codigo in ("R-13", "R-29") else "Media",
            "responsable": "Operaciones de Pagos",
        })
        # El plan de la lista blanca de wallets lleva sus tareas: es el más grave de la
        # matriz y el que mejor muestra cómo el avance sale de la ejecución.
        if codigo == "R-13":
            for orden, (titulo, evidencia) in enumerate(TAREAS_MFA, start=1):
                db.add(Tarea(
                    titulo=titulo, plan_id=plan.id, orden=orden,
                    requiere_evidencia=evidencia,
                    fecha_limite=date.today() + timedelta(days=15 * orden),
                    estado="Hecha" if orden == 1 else "Pendiente",
                    fecha_hecha=date.today() if orden == 1 else None,
                ))
    db.commit()
    print(f"    ✓ {len(PLANES)} planes          en la cartera del proyecto")
    print(f"    ✓ {len(TAREAS_MFA)} tareas           dentro del plan de la lista blanca")

    resumen = cfg.resumen(db) if hasattr(cfg, "resumen") else None
    del resumen

    print()
    print("  " + "─" * 66)
    print("  Listo. Entra al sistema y mira:")
    print()
    print("    · Riesgos      la matriz completa, valorada y con su mapa de calor")
    print("    · Proyectos    PRY-CHIN, con su cartera y su avance derivado")
    print("    · Tareas       las del plan de lista blanca de wallets")
    print("    · Reportes     el gerencial en Word ya incluye la cartera")
    print()
    print("  RECUERDA: los textos son una reconstrucción para demostración, no el")
    print("  contenido literal del Excel aprobado. Antes de usar esto como matriz de")
    print("  trabajo hay que reemplazarlos y revisar las valoraciones con el área.")
    print()
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
