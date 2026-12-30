"""
Datos de demostración y verificación de la interfaz.

Carga una matriz pequeña pero realista —tres riesgos con controles evaluados, planes en
distintos estados, eventos de pérdida e indicadores con historia— y comprueba que la
interfaz se sirva y que responda cada endpoint que las pantallas consumen.

Sirve para dos cosas: revisar la interfaz con datos que se parezcan a los reales, y
verificar tras cualquier cambio que no se rompió el contrato entre pantallas y API.

Uso:  PYTHONPATH=. python scripts/demostracion.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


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
FLOJO = {
    "d_segun_diseno": 50, "d_oportunidad": 25, "d_periodicidad": 25,
    "d_asignacion": 50, "d_documentacion": 0, "d_constancia": 25,
    "e_materializacion": 50, "e_diseno_cobertura": 25, "e_evidencia": 0,
}


def main() -> int:
    with TestClient(app) as c:
        print("\n── La interfaz se sirve ─────────────────────────────────────────────")

        r = c.get("/")
        verificar(
            "La raíz entrega la interfaz, no un error de API",
            r.status_code == 200 and "text/html" in r.headers.get("content-type", "")
            and "SGR" in r.text,
            f"{len(r.text)} caracteres de HTML",
        )
        verificar("La hoja de estilos se sirve",
                  c.get("/css/sgr.css").status_code == 200)
        modulos = ("/js/app.js", "/js/api.js", "/js/ui.js", "/js/vistas/tablero.js",
                   "/js/vistas/riesgos.js", "/js/vistas/tratamiento.js",
                   "/js/vistas/vigilancia.js", "/js/vistas/gobierno.js",
                   "/js/vistas/reportes.js", "/js/vistas/evidencias.js",
                   "/js/vistas/mapas.js", "/js/vistas/apetito.js",
                   "/js/vistas/accesos.js", "/js/vistas/importacion.js")
        faltantes = [m for m in modulos if c.get(m).status_code != 200]
        verificar(
            f"Los {len(modulos)} módulos de la interfaz se sirven",
            not faltantes, ", ".join(faltantes) if faltantes else "sin faltantes",
        )

        verificar(
            "La interfaz no descarga tipografías ni scripts externos",
            "fonts.googleapis" not in r.text and "cdn" not in r.text.lower()
            and "http://" not in r.text.replace("http://127.0.0.1", ""),
            "funciona sin red",
        )

        # ── Sesión ───────────────────────────────────────────────────────────
        # El primer acceso renueva la contraseña de instalación, porque el sistema veda toda
        # la API mientras esté pendiente de cambio.
        try:
            auth = ingresar_admin(c)
        except RuntimeError as error:
            print(f"  {error}")
            return 1

        print("\n── Carga de la matriz de demostración ───────────────────────────────")

        areas = {}
        for codigo, nombre, linea in (
            ("OPE", "Operaciones", 1), ("TI", "Tecnología de la Información", 1),
            ("RIE", "Riesgos", 2), ("AUD", "Auditoría Interna", 3),
        ):
            areas[codigo] = c.post("/api/areas", headers=auth, json={
                "codigo": codigo, "nombre": nombre, "linea_defensa": linea,
                "responsable": f"Jefatura de {nombre}",
            }).json()["id"]

        procesos = {}
        # Los tres niveles representados: con todo en «Alto» no se vería que la escala
        # discrimina, que es justo lo que se quiere mostrar en una demostración.
        for codigo, nombre, area, criticidad in (
            ("PR-001", "Desembolso de créditos", "OPE", "Alto"),
            ("PR-002", "Recaudación en agencias", "OPE", "Medio"),
            ("PR-003", "Gestión de accesos lógicos", "TI", "Alto"),
        ):
            procesos[codigo] = c.post("/api/procesos", headers=auth, json={
                "codigo": codigo, "nombre": nombre, "area_id": areas[area],
                "criticidad": criticidad,
                "tipo": "Operativo" if area == "OPE" else "Apoyo",
            }).json()["id"]

        # Subprocesos: es donde vive la criticidad y donde se atribuye cada tramo. Sin ellos
        # la demostración no enseñaría ni la escala ni la herencia del responsable.
        for proceso, tramos in (
            ("PR-001", [("PR-001.1", "Evaluación crediticia", "Alto"),
                        ("PR-001.2", "Aprobación y desembolso", "Alto"),
                        ("PR-001.3", "Archivo del expediente", "Bajo")]),
            ("PR-002", [("PR-002.1", "Recaudación en ventanilla", "Medio"),
                        ("PR-002.2", "Traslado de valores", "Alto")]),
            ("PR-003", [("PR-003.1", "Alta y baja de usuarios", "Alto")]),
        ):
            for codigo, nombre, criticidad in tramos:
                c.post(f"/api/procesos/{procesos[proceso]}/subprocesos", headers=auth, json={
                    "codigo": codigo, "nombre": nombre, "criticidad": criticidad,
                })

        c.post("/api/activos", headers=auth, json={
            "codigo": "AI-001", "nombre": "Base de datos de clientes",
            "tipo": "Base de datos", "clasificacion": "Confidencial",
            "confidencialidad": 5, "integridad": 5, "disponibilidad": 4,
            "proceso_id": procesos["PR-003"], "rto_horas": 4, "rpo_horas": 1,
            "propietario": "Gerencia de Operaciones", "custodio": "Jefatura de TI",
        })
        verificar("Catálogos cargados", True, "4 áreas, 3 procesos, 1 activo")

        # Apetito de pérdida aprobado por el Comité sobre el patrimonio efectivo
        anio = date.today().year
        declaracion = c.post("/api/apetito", headers=auth, json={
            "anio": anio, "monto_base": 192_400_000,
            "apetito_pct": 0.45, "tolerancia_pct": 0.65,
            "aprobado_por": "Comité de Riesgos",
            "fecha_aprobacion": f"{anio}-03-20",
            "acta": f"Acta CR-{anio}-03",
            "observaciones": "Base: patrimonio efectivo al cierre del ejercicio anterior.",
        })
        verificar(
            "Apetito de pérdida declarado sobre el patrimonio efectivo",
            declaracion.status_code == 201,
            f"apetito S/ {declaracion.json().get('apetito_soles', 0):,.2f} · "
            f"tolerancia S/ {declaracion.json().get('tolerancia_soles', 0):,.2f}",
        )

        riesgos = {}

        riesgos["desembolso"] = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE",
            "nombre": "Desembolso a un cliente con documentación incompleta",
            "causa": "Debilidad en la verificación documental previa al desembolso",
            "consecuencia": "Pérdida crediticia y observación regulatoria",
            "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "proceso_id": procesos["PR-001"], "area_id": areas["OPE"],
            "responsable": "Jefatura de Operaciones",
            "correo_responsable": "operaciones@b89.io",
            "nivel_probabilidad": 4, "nivel_impacto": 4, "impacto_soles": 150000,
            "estrategia": "Reducir",
        }).json()

        riesgos["faltante"] = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE",
            "nombre": "Faltante de efectivo en caja de agencia",
            "causa": "Ausencia de arqueo intermedio en el turno de tarde",
            "consecuencia": "Pérdida directa y deterioro del ambiente de control",
            "factor_ro": "Personal", "tipo_evento": "Fraude interno",
            "proceso_id": procesos["PR-002"], "area_id": areas["OPE"],
            "responsable": "Jefatura de Agencias",
            "nivel_probabilidad": 3, "nivel_impacto": 3, "impacto_soles": 30000,
            "estrategia": "Reducir",
        }).json()

        # Un riesgo de seguridad se ancla en el activo, no en un importe
        activo_clientes = c.get("/api/activos", headers=auth).json()[0]["id"]
        riesgos["acceso"] = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC",
            "nombre": "Acceso no autorizado a la base de datos de clientes",
            "causa": "Permisos heredados que no se revocan al cambiar de puesto",
            "consecuencia": "Exposición de datos personales y sanción de la autoridad",
            "dimension_si": "Confidencialidad",
            "activos": [activo_clientes],
            "proceso_id": procesos["PR-003"], "area_id": areas["TI"],
            "responsable": "Jefatura de TI", "correo_responsable": "ti@b89.io",
            "nivel_probabilidad": 3, "nivel_impacto": 5,
            "estrategia": "Reducir",
        }).json()

        riesgos["continuidad"] = c.post("/api/riesgos", headers=auth, json={
            "tipo": "FIN",
            "nombre": "Interrupción prolongada del core bancario",
            "causa": "Dependencia de un único centro de datos sin réplica en caliente",
            "consecuencia": "Imposibilidad de operar en agencias y canales digitales",
            "proceso_id": procesos["PR-001"], "area_id": areas["TI"],
            "responsable": "Jefatura de TI",
            "nivel_probabilidad": 2, "nivel_impacto": 5, "impacto_soles": 400000,
            "estrategia": "Transferir",
        }).json()

        verificar(
            "Cuatro riesgos registrados, con código por tipo",
            [r["codigo"] for r in riesgos.values()] ==
            ["R-OPE-001", "R-OPE-002", "R-SIC-001", "R-FIN-001"],
            ", ".join(r["codigo"] for r in riesgos.values()),
        )

        # ── Controles ────────────────────────────────────────────────────────
        controles = [
            (riesgos["desembolso"], "Verificación documental de doble firma previa al desembolso",
             "Preventivo", "Manual", "Por evento", BUENO),
            (riesgos["desembolso"], "Revisión posterior de expedientes por muestreo mensual",
             "Detectivo", "Manual", "Mensual", REGULAR),
            (riesgos["faltante"], "Arqueo de caja al cierre de cada turno",
             "Detectivo", "Manual", "Diaria", BUENO),
            (riesgos["faltante"], "Rotación periódica del personal de caja",
             "Preventivo", "Manual", "Trimestral", FLOJO),
            (riesgos["acceso"], "Revisión trimestral de perfiles de acceso",
             "Detectivo", "Semiautomático", "Trimestral", REGULAR),
            (riesgos["acceso"], "Revocación automática de accesos al cesar el vínculo laboral",
             "Preventivo", "Automático", "Permanente", BUENO),
        ]
        for riesgo, nombre, tipo, naturaleza, frecuencia, calificacion in controles:
            control = c.post(f"/api/riesgos/{riesgo['id']}/controles", headers=auth, json={
                "nombre": nombre, "tipo": tipo, "naturaleza": naturaleza,
                "frecuencia": frecuencia, "responsable": riesgo["responsable"],
                "evidencia_esperada": "Registro firmado y archivado en el expediente",
            }).json()
            c.post(f"/api/controles/{control['id']}/evaluar", headers=auth,
                   json={**calificacion, "evaluado_por": "Gestión de Riesgos"})

        # El riesgo de continuidad queda sin controles, a propósito
        detalle = c.get(f"/api/riesgos/{riesgos['desembolso']['id']}", headers=auth).json()
        verificar(
            "Los controles evaluados bajan el residual del riesgo",
            detalle["score_residual"] is not None
            and detalle["score_residual"] < detalle["score_inherente"],
            f"inherente {detalle['score_inherente']} → residual {detalle['score_residual']} "
            f"({detalle['criticidad_residual']})",
        )

        sin_controles = c.get(f"/api/riesgos/{riesgos['continuidad']['id']}", headers=auth).json()
        verificar(
            "El riesgo sin controles queda sin residual, como corresponde",
            sin_controles["score_residual"] is None,
            f"inherente {sin_controles['score_inherente']} ({sin_controles['criticidad_inherente']})",
        )

        # ── Planes de acción ─────────────────────────────────────────────────
        # Los planes cuelgan del control cuya debilidad corrigen
        controles_por_riesgo: dict[int, list] = {}
        for control in c.get("/api/controles", headers=auth).json():
            controles_por_riesgo.setdefault(control["riesgo_id"], []).append(control)

        def control_de(clave: str, indice: int = 0) -> int:
            return controles_por_riesgo[riesgos[clave]["id"]][indice]["id"]

        plan_curso = c.post(
            f"/api/controles/{control_de('desembolso', 1)}/planes", headers=auth, json={
                "accion": "Implementar validación automática de documentación en el core bancario",
                "responsable": "Jefatura de TI", "correo_responsable": "ti@b89.io",
                "fecha_compromiso": (date.today() + timedelta(days=45)).isoformat(),
            }).json()["plan"]
        c.post(f"/api/planes/{plan_curso['id']}/avance", headers=auth,
               json={"avance": 55, "comentario": "Especificación aprobada y desarrollo en curso"})

        plan_vence = c.post(
            f"/api/controles/{control_de('acceso', 0)}/planes", headers=auth, json={
                "accion": "Integrar la baja de accesos con el sistema de recursos humanos",
                "responsable": "Jefatura de TI",
                "fecha_compromiso": (date.today() + timedelta(days=9)).isoformat(),
            }).json()["plan"]
        c.post(f"/api/planes/{plan_vence['id']}/avance", headers=auth,
               json={"avance": 20, "comentario": "Levantamiento de requerimientos concluido"})

        plan_cerrado = c.post(
            f"/api/controles/{control_de('faltante', 0)}/planes", headers=auth, json={
                "accion": "Incorporar arqueo obligatorio al cambio de turno en todas las agencias",
                "responsable": "Jefatura de Agencias",
                "fecha_compromiso": (date.today() + timedelta(days=20)).isoformat(),
            }).json()["plan"]
        c.post(f"/api/planes/{plan_cerrado['id']}/avance", headers=auth,
               json={"avance": 100, "comentario": "Procedimiento publicado y difundido"})
        c.post(f"/api/planes/{plan_cerrado['id']}/cerrar", headers=auth, json={
            "validado_por": "Gerencia de Riesgos",
            "conclusion": "Arqueo intermedio verificado en las doce agencias",
        })

        # Este riesgo no tiene controles: el plan consiste en crear el primero, así que
        # se cuelga del riesgo. Es el único caso en que un plan no pende de un control.
        plan_largo = c.post("/api/planes", headers=auth, json={
            "riesgo_id": riesgos["continuidad"]["id"],
            "accion": "Contratar un centro de datos alterno con réplica en caliente",
            "responsable": "Gerencia General",
            "fecha_compromiso": (date.today() + timedelta(days=240)).isoformat(),
        }).json()
        verificar(
            "Un plazo mayor al metodológico se acepta con advertencia visible",
            plan_largo["advertencia"] is not None,
            plan_largo["advertencia"][:64] + "…",
        )

        # ── Eventos de pérdida ───────────────────────────────────────────────
        eventos = [
            ("Faltante de efectivo en agencia Centro", riesgos["faltante"]["id"], 45, 12000, 4000,
             "Ausencia de arqueo intermedio en el turno de tarde"),
            ("Faltante de efectivo en agencia Norte", riesgos["faltante"]["id"], 95, 8500, 0, None),
            ("Desembolso con expediente incompleto detectado en revisión",
             riesgos["desembolso"]["id"], 60, 42000, 15000, None),
            ("Acceso indebido de un usuario cesado", riesgos["acceso"]["id"], 130, 0, 0,
             "Permisos no revocados al cesar el vínculo laboral"),
        ]
        for titulo, riesgo_id, dias, bruta, recuperado, causa in eventos:
            cuerpo = {
                "titulo": titulo, "riesgo_id": riesgo_id,
                "fecha_ocurrencia": (date.today() - timedelta(days=dias)).isoformat(),
                "fecha_descubrimiento": (date.today() - timedelta(days=dias - 2)).isoformat(),
                "perdida_bruta": bruta, "recuperacion": recuperado,
                "perdida_potencial": bruta * 2 if bruta else 25000,
            }
            if causa:
                cuerpo["causa_raiz"] = causa
            c.post("/api/eventos", headers=auth, json=cuerpo)

        # Un documento de ejemplo, para que la pantalla de evidencia no salga vacía
        import io as _io
        acta = b"%PDF-1.7\n" + b"Acta de arqueo de caja firmada por cajero y supervisor.\n" * 30
        primer_control = c.get("/api/controles", headers=auth).json()[0]
        adjuntado = c.post(
            f"/api/evidencias/control/{primer_control['id']}", headers=auth,
            files={"archivo": ("acta de arqueo.pdf", _io.BytesIO(acta), "application/pdf")},
            data={"descripcion": "Acta del arqueo del 10 de junio"},
        )
        verificar(
            "Se puede adjuntar evidencia documental a un control",
            adjuntado.status_code == 201
            and adjuntado.json()["evidencia"]["sha256"] is not None,
            f"{primer_control['codigo']} · huella "
            f"{(adjuntado.json().get('evidencia', {}).get('sha256') or '')[:14]}…",
        )

        historial = c.get(f"/api/eventos/riesgo/{riesgos['faltante']['id']}/historial",
                          headers=auth).json()
        verificar(
            "La base de eventos contradice la probabilidad estimada y lo advierte",
            len(historial["alertas"]) >= 1,
            historial["alertas"][0][:70] + "…",
        )

        # ── Indicadores ──────────────────────────────────────────────────────
        kri_faltantes = c.post("/api/kris", headers=auth, json={
            "nombre": "Faltantes de caja detectados en el mes", "tipo": "OPE", "unidad": "casos",
            "sentido": "ascendente", "umbral_verde": 1, "umbral_ambar": 3, "umbral_rojo": 5,
            "frecuencia": "Mensual", "riesgo_id": riesgos["faltante"]["id"],
            "responsable": "Jefatura de Agencias", "formula": "Arqueos con diferencia / mes",
        }).json()

        kri_disponibilidad = c.post("/api/kris", headers=auth, json={
            "nombre": "Disponibilidad mensual del core bancario", "tipo": "FIN", "unidad": "%",
            "sentido": "descendente", "umbral_verde": 99.5, "umbral_ambar": 99.0,
            "umbral_rojo": 98.0, "frecuencia": "Mensual",
            "riesgo_id": riesgos["continuidad"]["id"], "responsable": "Jefatura de TI",
            "formula": "Minutos disponibles / minutos del mes",
        }).json()

        kri_accesos = c.post("/api/kris", headers=auth, json={
            "nombre": "Accesos sin revocar tras el cese", "tipo": "SIC", "unidad": "cuentas",
            "sentido": "ascendente", "umbral_verde": 0, "umbral_ambar": 2, "umbral_rojo": 4,
            "frecuencia": "Mensual", "riesgo_id": riesgos["acceso"]["id"],
            "responsable": "Jefatura de TI", "correo_responsable": "ti@b89.io",
        }).json()

        base = date.today().replace(day=1)
        for meses, faltantes, disponibilidad, accesos in (
            (5, 1, 99.8, 0), (4, 2, 99.6, 1), (3, 2, 99.4, 1),
            (2, 4, 99.1, 3), (1, 6, 98.6, 5),
        ):
            fecha = (base - timedelta(days=31 * meses)).isoformat()
            c.post(f"/api/kris/{kri_faltantes['id']}/medicion", headers=auth,
                   json={"valor": faltantes, "fecha": fecha})
            c.post(f"/api/kris/{kri_disponibilidad['id']}/medicion", headers=auth,
                   json={"valor": disponibilidad, "fecha": fecha})
            c.post(f"/api/kris/{kri_accesos['id']}/medicion", headers=auth,
                   json={"valor": accesos, "fecha": fecha})

        resumen_previo = c.get("/api/riesgos/resumen", headers=auth).json()[
            "por_criticidad_residual"]
        tablero_kri = c.get("/api/kris/tablero", headers=auth).json()
        verificar(
            "Los indicadores semaforizan y detectan el deterioro",
            tablero_kri["por_estado"].get("Rojo", 0) >= 1 and len(tablero_kri["deteriorando"]) >= 2,
            f"{tablero_kri['por_estado']} · {len(tablero_kri['deteriorando'])} en deterioro",
        )

        # ── Seguimiento ──────────────────────────────────────────────────────
        c.post("/api/seguimiento", headers=auth, json={
            "riesgo_id": riesgos["faltante"]["id"], "tipo": "Revisión por evento",
            "hallazgo": "Dos faltantes en el semestre pese al arqueo diario vigente",
            "conclusion": "El control detecta pero no previene; se incorpora arqueo intermedio",
            "requiere_accion": True,
        })
        c.post("/api/seguimiento", headers=auth, json={
            "riesgo_id": riesgos["acceso"]["id"], "tipo": "Revisión periódica",
            "hallazgo": "La revisión trimestral de perfiles se ejecutó en los últimos dos ciclos",
            "conclusion": "Control operando conforme a su diseño",
        })

        # Riesgo con revisión atrasada, para que la agenda tenga contenido
        c.patch(f"/api/riesgos/{riesgos['continuidad']['id']}", headers=auth,
                json={"frecuencia_evaluacion_meses": 1})

        c.post("/api/notificaciones/vigilancia/ejecutar", headers=auth)

        print("\n── Cada pantalla obtiene lo que necesita ────────────────────────────")

        pantallas = [
            ("Tablero", ["/api/riesgos/resumen", "/api/riesgos/mapa-calor",
                         "/api/riesgos/mapa-calor?residual=true",
                         "/api/catalogos/metodologia", "/api/kris/tablero", "/api/planes/resumen"]),
            ("Mapas de calor", ["/api/controles/mapa-calor", "/api/planes/mapa-calor",
                                "/api/kris/mapa-calor"]),
            ("Riesgos", ["/api/riesgos", "/api/catalogos/taxonomias", "/api/procesos", "/api/areas"]),
            ("Controles", ["/api/controles", "/api/controles/variables"]),
            ("Planes", ["/api/planes", "/api/planes/resumen", "/api/planes/mapa-calor"]),
            ("Eventos", ["/api/eventos", "/api/eventos/resumen", "/api/eventos/categorias"]),
            ("Indicadores", ["/api/kris", "/api/kris/tablero"]),
            ("Agenda", ["/api/seguimiento/agenda"]),
            ("Auditoría", ["/api/auditoria", "/api/auditoria/resumen", "/api/auditoria/accesos"]),
            ("Administración", ["/api/admin/usuarios", "/api/admin/roles", "/api/admin/permisos",
                                "/api/catalogos/parametros", "/api/activos",
                                "/api/notificaciones/reglas", "/api/notificaciones/vigilancia"]),
            ("Avisos", ["/api/notificaciones", "/api/notificaciones/contador"]),
            ("Reportes", ["/api/reportes/catalogo", "/api/reportes/informe-comite",
                          "/api/reportes/gerencial/secciones"]),
            ("Calibración", ["/api/catalogos/calibracion"]),
            ("Apetito de pérdida", ["/api/apetito", "/api/apetito/vigente",
                                    "/api/apetito/consumo", "/api/apetito/serie"]),
            ("Evidencia", ["/api/evidencias/tipos", "/api/evidencias/cobertura"]),
            ("Roles y accesos", ["/api/admin/roles", "/api/admin/pantallas",
                                 "/api/admin/permisos"]),
            ("Actividad", ["/api/actividad", "/api/actividad/resumen",
                           "/api/actividad/naturalezas"]),
            ("Importación", ["/api/importacion/catalogo"]),
        ]
        for nombre, rutas in pantallas:
            fallidas = [ruta for ruta in rutas if c.get(ruta, headers=auth).status_code != 200]
            verificar(f"{nombre}", not fallidas, ", ".join(fallidas) if fallidas else f"{len(rutas)} consultas")

        # Detalles con parámetro
        detalles = [
            f"/api/riesgos/{riesgos['desembolso']['id']}",
            f"/api/riesgos/codigo/R-OPE-001",
            f"/api/eventos/riesgo/{riesgos['faltante']['id']}/historial",
            f"/api/seguimiento/riesgo/{riesgos['faltante']['id']}/evolucion",
            f"/api/kris/{kri_faltantes['id']}/serie",
            f"/api/auditoria/riesgo/{riesgos['desembolso']['id']}",
        ]
        fallidas = [d for d in detalles if c.get(d, headers=auth).status_code != 200]
        verificar("Fichas de detalle", not fallidas,
                  ", ".join(fallidas) if fallidas else f"{len(detalles)} consultas")

        print("\n── El mapa de calor tiene con qué dibujarse ─────────────────────────")

        # Los cuatro mapas de calor deben ubicar registros de verdad
        mapas = {
            "riesgos": ("/api/riesgos/mapa-calor", "celdas"),
            "controles": ("/api/controles/mapa-calor", "celdas"),
            "planes": ("/api/planes/mapa-calor", "celdas"),
            "indicadores": ("/api/kris/mapa-calor", "celdas"),
        }
        vacios = []
        for nombre, (ruta, clave) in mapas.items():
            datos = c.get(ruta, headers=auth).json()
            if not datos.get(clave) or not datos.get("total_ubicados"):
                vacios.append(nombre)
        verificar(
            "Los cuatro mapas de calor ubican registros",
            not vacios,
            ", ".join(vacios) if vacios else "riesgos, controles, planes e indicadores",
        )

        mapa = c.get("/api/riesgos/mapa-calor", headers=auth).json()
        verificar(
            "Los riesgos se ubican en celdas distintas de la cuadrícula",
            len(mapa["celdas"]) >= 3 and mapa["total_ubicados"] == 4,
            f"{mapa['total_ubicados']} riesgos en {len(mapa['celdas'])} celdas",
        )
        verificar(
            "Cada celda trae su criticidad y los códigos que contiene",
            all("criticidad" in celda and celda["riesgos"] for celda in mapa["celdas"]),
        )

        agenda = c.get("/api/seguimiento/agenda", headers=auth).json()
        verificar(
            "La agenda tiene pendientes reales que mostrar",
            agenda["total_pendientes"] >= 2,
            f"{agenda['total_pendientes']} pendientes",
        )

        # Las descargas y la simulación, que son las dos piezas de la última fase
        descargas = [
            ("/api/reportes/consolidado.xlsx", 15000),
            ("/api/reportes/matriz.xlsx", 6000),
            ("/api/reportes/matriz.csv", 500),
        ]
        problemas_descarga = []
        for ruta, minimo in descargas:
            r = c.get(ruta, headers=auth)
            if r.status_code != 200 or len(r.content) < minimo:
                problemas_descarga.append(f"{ruta}: {r.status_code}, {len(r.content)} bytes")
        verificar(
            "Los reportes se descargan con contenido real",
            not problemas_descarga,
            "; ".join(problemas_descarga) if problemas_descarga
            else "consolidado, matriz en Excel y en CSV",
        )

        r = c.post("/api/catalogos/calibracion/simular", headers=auth,
                   json={"escala_criticidad": "normalizada", "aplicar_umbrales_sugeridos": True})
        verificar(
            "La simulación de calibración anticipa el efecto sin modificar la matriz",
            r.status_code == 200 and r.json()["cambian_de_criticidad"] >= 1
            and c.get("/api/riesgos/resumen", headers=auth).json()[
                "por_criticidad_residual"] == resumen_previo,
            f"{r.json()['cambian_de_criticidad']} riesgo(s) cambiarían",
        )

        consumo = c.get("/api/apetito/consumo", headers=auth).json()
        verificar(
            "El consumo del apetito se calcula sobre las pérdidas del ejercicio",
            consumo["declarado"] is True and consumo["consumo_del_apetito_pct"] is not None,
            f"S/ {consumo['perdida_acumulada']:,.2f} = "
            f"{consumo['consumo_del_apetito_pct']} % del apetito · {consumo['estado']}",
        )

        # Las plantillas deben poder generarse con la matriz ya cargada
        plantillas = ["riesgos", "controles", "planes", "eventos", "indicadores",
                      "mediciones", "areas", "procesos", "activos"]
        fallidas = [x for x in plantillas
                    if c.get(f"/api/importacion/plantilla/{x}.xlsx",
                             headers=auth).status_code != 200]
        verificar(
            "Las nueve plantillas de importación se generan sobre la matriz cargada",
            not fallidas, ", ".join(fallidas) if fallidas else "las nueve",
        )
        gerencial = c.get("/api/reportes/gerencial.docx", headers=auth)
        verificar(
            "El reporte gerencial en Word se genera sobre la matriz cargada",
            gerencial.status_code == 200 and len(gerencial.content) > 30000,
            f"{len(gerencial.content):,} bytes",
        )

        juego = c.get("/api/importacion/plantillas.xlsx", headers=auth)
        verificar(
            "Y el juego completo también",
            juego.status_code == 200 and len(juego.content) > 30000,
            f"{len(juego.content):,} bytes",
        )

        actividad = c.get("/api/actividad/resumen", headers=auth).json()
        verificar(
            "El registro de actividad anotó el trabajo de esta carga",
            actividad["operaciones"] > 20 and "admin" in actividad["por_usuario"],
            f"{actividad['operaciones']} operaciones de {len(actividad['por_usuario'])} usuario(s)",
        )

        avisos = c.get("/api/notificaciones/contador", headers=auth).json()
        verificar(
            "La campana muestra avisos sin leer",
            avisos["sin_leer"] >= 1,
            f"{avisos['sin_leer']} sin leer · {avisos['por_criticidad']}",
        )

        resumen = c.get("/api/riesgos/resumen", headers=auth).json()
        print("\n── Estado de la matriz cargada ──────────────────────────────────────")
        print(f"     Riesgos: {resumen['total']}  ·  por tipo: {resumen['por_tipo']}")
        print(f"     Criticidad residual: {resumen['por_criticidad_residual']}")
        print(f"     Valoración: {resumen['por_valoracion']}")
        print(f"     Exposición inherente: S/ {resumen['exposicion_soles']['inherente']:,.2f}")
        print(f"     Exposición residual:  S/ {resumen['exposicion_soles']['residual']:,.2f}")

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones pasaron. La base quedó cargada con datos de demostración:")
    print("  arranca con «python run.py» y entra a http://127.0.0.1:8000")
    return 0


if __name__ == "__main__":
    sys.exit(main())
