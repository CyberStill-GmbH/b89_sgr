"""
Carga un ejemplo mínimo: un riesgo de cada tipo, con toda su cadena.

Es más acotado que `demostracion.py`, que carga una matriz completa y verifica el contrato de
la interfaz. Esto carga exactamente lo necesario para recorrer el sistema y ver cada pantalla
con contenido: tres riesgos —operacional, de seguridad de la información y de continuidad—,
cada uno con su control evaluado, su plan de acción, y lo que corresponda de eventos,
indicadores y evidencia.

Se eligieron riesgos verosímiles para una financiera de microcrédito, no ejemplos genéricos:
así se entiende cómo se redacta un riesgo y no solo dónde va cada campo.

Uso:  PYTHONPATH=. python scripts/ejemplo.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

from scripts._sesion import ingresar_admin

# Calificaciones de control usadas en el ejemplo
BUENO = {
    "d_segun_diseno": 100, "d_oportunidad": 100, "d_periodicidad": 75,
    "d_asignacion": 100, "d_documentacion": 100, "d_constancia": 100,
    "e_materializacion": 100, "e_diseno_cobertura": 100, "e_evidencia": 75,
}
REGULAR = {
    "d_segun_diseno": 75, "d_oportunidad": 50, "d_periodicidad": 75,
    "d_asignacion": 100, "d_documentacion": 50, "d_constancia": 50,
    "e_materializacion": 75, "e_diseno_cobertura": 50, "e_evidencia": 50,
}


def main() -> int:
    hoy = date.today()

    with TestClient(app) as c:
        auth = ingresar_admin(c)

        existentes = c.get("/api/riesgos", headers=auth).json()
        if existentes:
            print(f"  La matriz ya tiene {len(existentes)} riesgo(s) registrados.")
            print("  Este script está pensado para una base vacía, para no mezclar el ejemplo")
            print("  con información real. Si quieres partir de cero: detén el sistema, borra")
            print("  datos/sgr.db y la carpeta datos/evidencias, y vuelve a ejecutarlo.")
            return 1

        print("\n  Cargando el ejemplo…\n")

        # ── Estructura organizativa ──────────────────────────────────────────
        areas = {}
        for codigo, nombre, linea in (
            ("OPE", "Operaciones", 1),
            ("TI", "Tecnología de la Información", 1),
            ("RIE", "Riesgos", 2),
        ):
            areas[codigo] = c.post("/api/areas", headers=auth, json={
                "codigo": codigo, "nombre": nombre, "linea_defensa": linea,
                "responsable": f"Jefatura de {nombre}",
            }).json()["id"]

        procesos = {}
        for codigo, nombre, area, tipo in (
            ("PR-001", "Desembolso de créditos", "OPE", "Operativo"),
            ("PR-002", "Recaudación en agencias", "OPE", "Operativo"),
            ("PR-003", "Gestión de accesos lógicos", "TI", "Apoyo"),
        ):
            procesos[codigo] = c.post("/api/procesos", headers=auth, json={
                "codigo": codigo, "nombre": nombre, "area_id": areas[area],
                "tipo": tipo, "critico": True,
                "responsable": "Jefatura de Operaciones" if area == "OPE"
                               else "Jefatura de TI",
            }).json()["id"]
        print(f"     {len(areas)} áreas y {len(procesos)} procesos")

        # ── Activo de información, que el riesgo SI necesita ────────────────
        activo = c.post("/api/activos", headers=auth, json={
            "codigo": "AI-001", "nombre": "Base de datos de clientes",
            "tipo": "Base de datos", "clasificacion": "Confidencial",
            "propietario": "Gerencia de Operaciones", "custodio": "Jefatura de TI",
            "confidencialidad": 5, "integridad": 4, "disponibilidad": 4,
            "proceso_id": procesos["PR-003"], "rto_horas": 4, "rpo_horas": 1,
        }).json()
        print(f"     activo {activo['codigo']} · criticidad {activo['criticidad']}")

        # ── Apetito de pérdida del ejercicio ────────────────────────────────
        c.post("/api/apetito", headers=auth, json={
            "anio": hoy.year, "monto_base": 192_400_000,
            "apetito_pct": 0.45, "tolerancia_pct": 0.65,
            "aprobado_por": "Comité de Riesgos",
            "fecha_aprobacion": f"{hoy.year}-03-20", "acta": f"Acta CR-{hoy.year}-03",
            "observaciones": "Base: patrimonio efectivo al cierre del ejercicio anterior.",
        })

        # ═══════════════════════════════════════════════════════════════════
        # RIESGO OPERACIONAL
        # ═══════════════════════════════════════════════════════════════════
        ro = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE",
            "nombre": "Desembolso a un cliente con documentación incompleta",
            "causa": "La verificación documental depende de una revisión manual que se omite "
                     "cuando la agencia tiene alta afluencia",
            "consecuencia": "Pérdida crediticia por un préstamo mal originado y observación "
                            "del ente supervisor sobre el proceso de admisión",
            "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "proceso_id": procesos["PR-001"], "area_id": areas["OPE"],
            "responsable": "Jefatura de Operaciones",
            "correo_responsable": "operaciones@financiera-b89.io",
            "nivel_probabilidad": 4, "nivel_impacto": 4, "impacto_soles": 150_000,
            "estrategia": "Reducir",
            "justificacion_estrategia": "El riesgo excede la tolerancia y el costo de reforzar "
                                        "la validación es menor que la pérdida esperada.",
        }).json()

        ctrl_ro = c.post(f"/api/riesgos/{ro['id']}/controles", headers=auth, json={
            "nombre": "Verificación documental con doble firma previa al desembolso",
            "descripcion": "El analista y el jefe de agencia validan el expediente completo "
                           "antes de autorizar el desembolso.",
            "tipo": "Preventivo", "naturaleza": "Manual", "frecuencia": "Por evento",
            "responsable": "Jefatura de Operaciones",
            "evidencia_esperada": "Expediente con las dos firmas y la lista de verificación",
        }).json()
        c.post(f"/api/controles/{ctrl_ro['id']}/evaluar", headers=auth,
               json={**BUENO, "evaluado_por": "Gestión de Riesgos"})

        ctrl_ro2 = c.post(f"/api/riesgos/{ro['id']}/controles", headers=auth, json={
            "nombre": "Revisión posterior de expedientes por muestreo mensual",
            "tipo": "Detectivo", "naturaleza": "Manual", "frecuencia": "Mensual",
            "responsable": "Auditoría Interna",
            "evidencia_esperada": "Informe de revisión con la muestra y los hallazgos",
        }).json()
        c.post(f"/api/controles/{ctrl_ro2['id']}/evaluar", headers=auth,
               json={**REGULAR, "evaluado_por": "Gestión de Riesgos"})

        plan_ro = c.post(f"/api/controles/{ctrl_ro2['id']}/planes", headers=auth, json={
            "accion": "Automatizar la validación de documentación obligatoria en el core "
                      "bancario, de modo que el sistema impida el desembolso si falta un "
                      "documento del expediente",
            "responsable": "Jefatura de TI",
            "correo_responsable": "ti@financiera-b89.io",
            "fecha_compromiso": (hoy + timedelta(days=75)).isoformat(),
        }).json()["plan"]
        c.post(f"/api/planes/{plan_ro['id']}/avance", headers=auth, json={
            "avance": 45,
            "comentario": "Especificación funcional aprobada; desarrollo en curso con el "
                          "proveedor del core.",
        })

        c.post("/api/eventos", headers=auth, json={
            "titulo": "Desembolso con expediente incompleto detectado en revisión posterior",
            "descripcion": "La revisión mensual detectó un desembolso sin la constancia de "
                           "ingresos del titular.",
            "riesgo_id": ro["id"],
            "fecha_ocurrencia": (hoy - timedelta(days=52)).isoformat(),
            "fecha_descubrimiento": (hoy - timedelta(days=24)).isoformat(),
            "perdida_bruta": 42_000, "recuperacion": 15_000, "perdida_potencial": 84_000,
            "causa_raiz": "La lista de verificación no es obligatoria en el sistema, así que "
                          "puede omitirse sin bloquear la operación.",
            "leccion_aprendida": "Los controles manuales sobre procesos de alta afluencia "
                                 "necesitan un respaldo automatizado.",
        })
        print(f"     {ro['codigo']} operacional · inherente {ro['score_inherente']:g} "
              f"({ro['criticidad_inherente']})")

        # ═══════════════════════════════════════════════════════════════════
        # RIESGO DE SEGURIDAD DE LA INFORMACIÓN
        # ═══════════════════════════════════════════════════════════════════
        si = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC",
            "nombre": "Acceso no autorizado a la base de datos de clientes",
            "causa": "Los permisos se otorgan por acumulación y no se revocan cuando un "
                     "colaborador cambia de puesto o cesa",
            "consecuencia": "Exposición de datos personales de clientes, con la sanción "
                            "correspondiente de la autoridad de protección de datos",
            "dimension_si": "Confidencialidad",
            "activos": [activo["id"]],
            "proceso_id": procesos["PR-003"], "area_id": areas["TI"],
            "responsable": "Jefatura de TI",
            "correo_responsable": "ti@financiera-b89.io",
            "nivel_probabilidad": 3, "nivel_impacto": 5,
            "estrategia": "Reducir",
            "justificacion_estrategia": "La confidencialidad del activo es la más alta del "
                                        "inventario y el control actual es periódico, no "
                                        "permanente.",
        }).json()

        ctrl_si = c.post(f"/api/riesgos/{si['id']}/controles", headers=auth, json={
            "nombre": "Revisión trimestral de perfiles de acceso a la base de clientes",
            "tipo": "Detectivo", "naturaleza": "Semiautomático", "frecuencia": "Trimestral",
            "responsable": "Jefatura de TI",
            "evidencia_esperada": "Acta de revisión con los accesos observados y revocados",
        }).json()
        c.post(f"/api/controles/{ctrl_si['id']}/evaluar", headers=auth,
               json={**REGULAR, "evaluado_por": "Seguridad de la Información"})

        c.post(f"/api/controles/{ctrl_si['id']}/planes", headers=auth, json={
            "accion": "Integrar la baja de accesos con el sistema de recursos humanos, para "
                      "que el cese o el cambio de puesto revoque los permisos de forma "
                      "automática el mismo día",
            "responsable": "Jefatura de TI",
            "fecha_compromiso": (hoy + timedelta(days=12)).isoformat(),
        })

        kri_si = c.post("/api/kris", headers=auth, json={
            "nombre": "Accesos sin revocar tras el cese del colaborador",
            "tipo": "SIC", "unidad": "cuentas", "sentido": "ascendente",
            "umbral_verde": 0, "umbral_ambar": 2, "umbral_rojo": 4,
            "frecuencia": "Mensual", "riesgo_id": si["id"],
            "responsable": "Jefatura de TI",
            "correo_responsable": "ti@financiera-b89.io",
            "formula": "Cuentas activas de personal cesado / mes",
            "fuente_datos": "Cruce del directorio activo con la planilla de recursos humanos",
        }).json()
        base_mes = hoy.replace(day=1)
        for meses, valor in ((4, 0), (3, 1), (2, 2), (1, 5)):
            c.post(f"/api/kris/{kri_si['id']}/medicion", headers=auth, json={
                "valor": valor,
                "fecha": (base_mes - timedelta(days=31 * meses)).isoformat(),
                "comentario": "Cruce mensual con recursos humanos",
            })
        print(f"     {si['codigo']} seguridad · anclado en {activo['codigo']} "
              f"(confidencialidad {activo['confidencialidad']})")

        # ═══════════════════════════════════════════════════════════════════
        # RIESGO DE CONTINUIDAD DEL NEGOCIO
        # ═══════════════════════════════════════════════════════════════════
        cn = c.post("/api/riesgos", headers=auth, json={
            "tipo": "FIN",
            "nombre": "Interrupción prolongada del core bancario",
            "causa": "Toda la operación depende de un único centro de datos sin réplica en "
                     "caliente",
            "consecuencia": "Imposibilidad de operar en agencias y canales digitales, con "
                            "pérdida de ingresos y deterioro reputacional",
            "proceso_id": procesos["PR-001"], "area_id": areas["TI"],
            "responsable": "Gerencia de Tecnología",
            "nivel_probabilidad": 2, "nivel_impacto": 5, "impacto_soles": 400_000,
            "estrategia": "Transferir",
            "justificacion_estrategia": "El costo de la infraestructura redundante propia "
                                        "excede el de contratar un centro de datos alterno.",
        }).json()

        # Este riesgo no tiene controles: el plan consiste en crear el primero
        plan_cn = c.post("/api/planes", headers=auth, json={
            "riesgo_id": cn["id"],
            "accion": "Contratar un centro de datos alterno con réplica en caliente y "
                      "ejecutar la primera prueba de conmutación",
            "responsable": "Gerencia General",
            "fecha_compromiso": (hoy + timedelta(days=240)).isoformat(),
        }).json()

        kri_cn = c.post("/api/kris", headers=auth, json={
            "nombre": "Disponibilidad mensual del core bancario",
            "tipo": "FIN", "unidad": "%", "sentido": "descendente",
            "umbral_verde": 99.5, "umbral_ambar": 99.0, "umbral_rojo": 98.0,
            "frecuencia": "Mensual", "riesgo_id": cn["id"],
            "responsable": "Jefatura de TI",
            "formula": "Minutos disponibles / minutos del mes",
        }).json()
        for meses, valor in ((4, 99.8), (3, 99.7), (2, 99.6), (1, 99.4)):
            c.post(f"/api/kris/{kri_cn['id']}/medicion", headers=auth, json={
                "valor": valor,
                "fecha": (base_mes - timedelta(days=31 * meses)).isoformat(),
            })
        print(f"     {cn['codigo']} continuidad · sin controles a propósito, "
              f"para ver cómo se ve un riesgo sin residual")

        # ── Revisiones de seguimiento ───────────────────────────────────────
        c.post("/api/seguimiento", headers=auth, json={
            "riesgo_id": ro["id"], "tipo": "Revisión por evento",
            "hallazgo": "El evento del periodo confirma que el control manual se omite bajo "
                        "carga operativa, tal como se había previsto al identificar el riesgo.",
            "conclusion": "Se mantiene la estrategia de reducir y se acelera el plan de "
                          "automatización.",
            "requiere_accion": True,
        })
        c.post("/api/seguimiento", headers=auth, json={
            "riesgo_id": si["id"], "tipo": "Revisión periódica",
            "hallazgo": "La revisión trimestral de perfiles se ejecutó en los dos últimos "
                        "ciclos, pero el indicador de accesos sin revocar se deterioró.",
            "conclusion": "El control detecta y no previene; se prioriza la integración "
                          "automática con recursos humanos.",
        })

        # ── Una evidencia documental, para que la pantalla no salga vacía ────
        import io
        acta = (b"%PDF-1.7\n"
                + b"Acta de revision trimestral de perfiles de acceso.\n" * 25)
        c.post(f"/api/evidencias/control/{ctrl_si['id']}", headers=auth,
               files={"archivo": ("acta de revision de accesos.pdf", io.BytesIO(acta),
                                  "application/pdf")},
               data={"descripcion": "Acta de la revisión del último trimestre"})

        # ── Vigilancia, para que la bandeja de avisos tenga contenido ───────
        c.post("/api/notificaciones/vigilancia/ejecutar", headers=auth)

        resumen = c.get("/api/riesgos/resumen", headers=auth).json()
        avisos = c.get("/api/notificaciones/contador", headers=auth).json()

    print("\n  " + "─" * 66)
    print("  Ejemplo cargado. Un riesgo de cada tipo, con su cadena completa:\n")
    print(f"    Riesgos            {resumen['total']}  ·  {resumen['por_tipo']}")
    print(f"    Criticidad residual  {resumen['por_criticidad_residual']}")
    print(f"    Valoración           {resumen['por_valoracion']}")
    print(f"    Avisos sin leer      {avisos['sin_leer']}")
    print()
    print("  Qué mirar en cada pantalla:")
    print("    Tablero        el mapa de calor con los tres riesgos ubicados")
    print("    Riesgos        R-FIN-001 no tiene residual: no tiene controles evaluados")
    print("    Riesgos        R-SIC-001 se valora por el activo, sin importe en soles")
    print("    Controles      el mapa de diseño frente a ejecución")
    print("    Planes         uno vence en 12 días y otro en 240, con su advertencia")
    print("    Indicadores    KRI-01 en rojo y deteriorando; KRI-02 en verde bajando")
    print("    Reportes       el reporte gerencial en Word, por tema o integral")
    print()
    print("  Arranca con:  python run.py")
    print("  Y entra a:    http://127.0.0.1:8000")
    return 0


if __name__ == "__main__":
    sys.exit(main())
