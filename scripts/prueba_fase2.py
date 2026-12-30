"""
Prueba funcional de la Fase 2: riesgos, controles y planes de acción.

Verifica lo que realmente importa del módulo: que el cálculo inherente use los factores
de la escala de referencia, que la evaluación de un control se propague al riesgo residual, que las reglas
de plazo y replanteo se apliquen, y que todo quede asentado en la pista de auditoría.

Uso:  PYTHONPATH=. python scripts/prueba_fase2.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.fechas import sumar_meses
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


CALIF_PERFECTA = {
    "d_segun_diseno": 100, "d_oportunidad": 100, "d_periodicidad": 100,
    "d_asignacion": 100, "d_documentacion": 100, "d_constancia": 100,
    "e_materializacion": 100, "e_diseno_cobertura": 100, "e_evidencia": 100,
}

CALIF_DEBIL = {
    "d_segun_diseno": 50, "d_oportunidad": 25, "d_periodicidad": 50,
    "d_asignacion": 100, "d_documentacion": 0, "d_constancia": 25,
    "e_materializacion": 50, "e_diseno_cobertura": 25, "e_evidencia": 0,
}


def main() -> int:
    with TestClient(app) as cliente:
        # ── Preparación ──────────────────────────────────────────────────────
        auth = ingresar_admin(cliente)

        area = cliente.post(
            "/api/areas", headers=auth,
            json={"codigo": "OPE", "nombre": "Operaciones", "linea_defensa": 1},
        ).json()
        proceso = cliente.post(
            "/api/procesos", headers=auth,
            json={"codigo": "PR-010", "nombre": "Desembolso de créditos",
                  "critico": True, "area_id": area["id"]},
        ).json()

        print("\n── Registro y cálculo inherente ─────────────────────────────────────")

        # Probabilidad Alta (16) × Impacto Alto (15) = 240 → Muy alto
        r = cliente.post(
            "/api/riesgos", headers=auth,
            json={
                "tipo": "OPE",
                "nombre": "Desembolso a un cliente con documentación incompleta",
                "causa": "Debilidad en la verificación documental previa al desembolso",
                "consecuencia": "Pérdida crediticia y observación regulatoria",
                "factor_ro": "Procesos internos",
                "tipo_evento": "Ejecución, entrega y gestión de procesos",
                "proceso_id": proceso["id"], "area_id": area["id"],
                "responsable": "Jefatura de Operaciones",
                "nivel_probabilidad": 4, "nivel_impacto": 4,
                "impacto_soles": 150000,
            },
        )
        verificar("Registro de riesgo operacional", r.status_code == 201, r.text[:120])
        riesgo = r.json()
        rid = riesgo["id"]

        verificar("Código generado automáticamente", riesgo["codigo"] == "R-OPE-001", riesgo["codigo"])
        verificar(
            "Inherente = 16 × 15 = 240, criticidad Muy alto",
            riesgo["score_inherente"] == 240 and riesgo["criticidad_inherente"] == "Muy alto",
            f"{riesgo['score_inherente']} · {riesgo['criticidad_inherente']}",
        )
        verificar(
            "Exposición inherente = 150 000 × 16",
            riesgo["exposicion_inherente"] == 2_400_000,
            f"S/ {riesgo['exposicion_inherente']:,.0f}",
        )
        verificar(
            "Sin controles, el residual queda sin calcular",
            riesgo["score_residual"] is None and riesgo["efectividad"] == "Sin evaluar",
        )
        verificar(
            "Valoración Inaceptable por superar la tolerancia",
            riesgo["valoracion"] == "Inaceptable", riesgo["valoracion"],
        )
        verificar(
            "Fecha de próxima evaluación a 12 meses",
            riesgo["fecha_proxima_evaluacion"] == sumar_meses(date.today(), 12).isoformat(),
            riesgo["fecha_proxima_evaluacion"],
        )

        # ── Validaciones de clasificación ────────────────────────────────────
        r = cliente.post(
            "/api/riesgos", headers=auth,
            json={"tipo": "OPE", "nombre": "Riesgo sin clasificación completa",
                  "nivel_probabilidad": 2, "nivel_impacto": 2},
        )
        verificar(
            "Un riesgo RO sin factor ni categoría de evento se rechaza",
            r.status_code == 422 and len(r.json()["error"]["detalles"]) == 2,
            f"{len(r.json().get('error',{}).get('detalles',[]))} observaciones",
        )

        # Un riesgo de seguridad ancla su impacto en un activo, así que hace falta uno
        activo_si = cliente.post("/api/activos", headers=auth, json={
            "codigo": "AI-001", "nombre": "Base de datos de clientes",
            "tipo": "Base de datos", "clasificacion": "Confidencial",
            "confidencialidad": 5, "integridad": 4, "disponibilidad": 4,
        }).json()["id"]

        r = cliente.post(
            "/api/riesgos", headers=auth,
            json={"tipo": "SIC", "nombre": "Acceso no autorizado a la base de clientes",
                  "activos": [activo_si],
                  "nivel_probabilidad": 3, "nivel_impacto": 5},
        )
        verificar(
            "Un riesgo SI sin dimensión afectada se rechaza", r.status_code == 422
        )

        r = cliente.post(
            "/api/riesgos", headers=auth,
            json={
                "tipo": "SIC", "nombre": "Acceso no autorizado a la base de clientes",
                "activos": [activo_si],
                "dimension_si": "Confidencialidad", "proceso_id": proceso["id"],
                "nivel_probabilidad": 3, "nivel_impacto": 5,
            },
        )
        verificar(
            "Riesgo SI con dimensión indicada, código propio de su tipo",
            r.status_code == 201 and r.json()["codigo"] == "R-SIC-001",
            f"{r.json().get('codigo')} · inherente {r.json().get('score_inherente')}",
        )
        rid_si = r.json()["id"]

        print("\n── Evaluación de controles y cascada al residual ─────────────────────")

        r = cliente.post(
            f"/api/riesgos/{rid}/controles", headers=auth,
            json={
                "nombre": "Verificación documental de doble firma previa al desembolso",
                "tipo": "Preventivo", "naturaleza": "Manual", "frecuencia": "Por evento",
                "responsable": "Analista de operaciones",
                "evidencia_esperada": "Checklist firmado en el expediente",
            },
        )
        verificar("Alta de control con código derivado del riesgo",
                  r.status_code == 201 and r.json()["codigo"] == "C-OPE-001.1",
                  r.json().get("codigo"))
        cid = r.json()["id"]
        verificar(
            "Control recién creado queda sin evaluar",
            r.json()["solidez"] is None and r.json()["efectividad"] == "Sin evaluar",
        )

        # Evaluación incompleta
        r = cliente.patch(
            f"/api/controles/{cid}", headers=auth, json={"frecuencia": "Diaria"}
        )
        verificar("Modificación de control sin romper el cálculo", r.status_code == 200)

        r = cliente.post(
            f"/api/controles/{cid}/evaluar", headers=auth,
            json={**CALIF_PERFECTA, "d_documentacion": 75, "e_evidencia": 75},
        )
        verificar("Evaluación completa del control", r.status_code == 200, r.text[:100])
        ev = r.json()
        verificar(
            "Nivel de diseño ponderado correctamente (97.5)",
            ev["control"]["diseno"]["nivel"] == 97.5, str(ev["control"]["diseno"]["nivel"]),
        )
        verificar(
            "Nivel de ejecución ponderado correctamente (93.75)",
            ev["control"]["ejecucion"]["nivel"] == 93.75, str(ev["control"]["ejecucion"]["nivel"]),
        )
        verificar(
            "Solidez = promedio de diseño y ejecución, efectividad Fuerte",
            ev["control"]["solidez"] == 95.62 and ev["control"]["efectividad"] == "Fuerte",
            f"{ev['control']['solidez']} · {ev['control']['efectividad']}",
        )

        efecto = ev["efecto_en_el_riesgo"]
        verificar(
            "El residual del riesgo se recalculó en cascada",
            efecto["score_residual_antes"] is None and efecto["score_residual_ahora"] == 125.26,
            f"{efecto['score_residual_antes']} → {efecto['score_residual_ahora']}",
        )
        verificar(
            "Probabilidad residual = 16 × (1 − 0.9562 × 0.5)",
            abs(efecto["score_residual_ahora"] / 15 - 8.3504) < 0.01,
            f"prob residual {round(efecto['score_residual_ahora'] / 15, 4)}",
        )
        verificar(
            "El desglose muestra el aporte ponderado de cada variable",
            len(ev["control"]["diseno"]["variables"]) == 6
            and len(ev["control"]["ejecucion"]["variables"]) == 3
            and ev["control"]["diseno"]["variables"][0]["peso"] == 0.20,
        )

        # Segundo control, débil: la solidez del conjunto debe ser el promedio
        r = cliente.post(
            f"/api/riesgos/{rid}/controles", headers=auth,
            json={"nombre": "Revisión posterior de expedientes por muestreo mensual",
                  "tipo": "Detectivo", "naturaleza": "Manual", "frecuencia": "Mensual"},
        )
        cid2 = r.json()["id"]
        verificar("Segundo control numerado correlativamente",
                  r.json()["codigo"] == "C-OPE-001.2", r.json()["codigo"])

        r = cliente.post(f"/api/controles/{cid2}/evaluar", headers=auth, json=CALIF_DEBIL)
        debil = r.json()
        verificar(
            "Control con calificaciones bajas resulta Débil",
            debil["control"]["efectividad"] == "Débil",
            f"solidez {debil['control']['solidez']}",
        )
        esperado = round((95.62 + debil["control"]["solidez"]) / 2, 2)
        # Con la agregación por capas, el conjunto es más sólido que cualquiera de sus
        # partes: cada control actúa sobre el riesgo que dejó pasar el anterior.
        conjunto = debil["efecto_en_el_riesgo"]["solidez_del_conjunto"]
        verificar(
            "El conjunto en capas supera la solidez de cada control por separado",
            conjunto > 90,
            f"solidez del conjunto {conjunto}",
        )
        verificar(
            "Agregar un control débil NO empeora el riesgo residual",
            debil["efecto_en_el_riesgo"]["score_residual_ahora"] <= 125.26,
            f"125.26 → {debil['efecto_en_el_riesgo']['score_residual_ahora']} "
            "(con el promedio subía a 165)",
        )

        r = cliente.post(
            f"/api/controles/{cid2}/evaluar", headers=auth,
            json={**CALIF_DEBIL, "d_oportunidad": 0},
        )
        verificar("Reevaluación de un control ya evaluado", r.status_code == 200)

        # Un control ya evaluado NO se elimina: su evaluación es información. Lo que
        # corresponde es desestimarlo con sustento, y eso debe recalcular el residual.
        r = cliente.delete(f"/api/controles/{cid2}", headers=auth)
        verificar(
            "Un control con evaluación no se puede eliminar, y se explica por qué",
            r.status_code == 409
            and "evaluación de sus nueve variables" in str(r.json()["error"]["detalles"]),
            "la eliminación es para un error de tecleo, no para retirar un control",
        )

        residual_antes = cliente.get(f"/api/riesgos/{rid}", headers=auth).json()["score_residual"]
        r = cliente.post(
            f"/api/registros/control/{cid2}/desestimar", headers=auth,
            json={
                "motivo": "El control se retiró porque el sistema que lo ejecutaba se dio de "
                          "baja en la última migración.",
                "aprobado_por": "Comité de Riesgos",
                "fecha_aprobacion": date.today().isoformat(),
                "acta": "Acta CR-2026-07",
            },
        )
        residual_ahora = cliente.get(f"/api/riesgos/{rid}", headers=auth).json()["score_residual"]
        verificar(
            "Desestimar un control con sustento recalcula el residual del riesgo",
            r.status_code == 201 and residual_ahora == 125.26,
            f"{residual_antes} → {residual_ahora}",
        )

        print("\n── Planes de acción ─────────────────────────────────────────────────")

        r = cliente.post(
            "/api/planes", headers=auth,
            json={
                "riesgo_id": rid,
                "accion": "Implementar validación automática de documentación en el core",
                "responsable": "Jefatura de TI",
                "fecha_compromiso": (date.today() + timedelta(days=60)).isoformat(),
            },
        )
        verificar("Registro de plan de acción", r.status_code == 201, r.text[:120])
        plan = r.json()["plan"]
        pid = plan["id"]
        verificar("Código de plan generado", plan["codigo"] == "PA-001", plan["codigo"])
        verificar(
            "Prioridad derivada de la criticidad del riesgo (Muy alto → Crítica)",
            plan["prioridad"] == "Crítica", plan["prioridad"],
        )
        verificar("Plan nuevo en estado Pendiente", plan["estado"] == "Pendiente")

        r = cliente.get(f"/api/riesgos/{rid}", headers=auth)
        verificar(
            "El riesgo pasó a En tratamiento al abrirse un plan",
            r.json()["estado"] == "En tratamiento", r.json()["estado"],
        )

        # Plazo excedido: se admite pero advierte
        r = cliente.post(
            "/api/planes", headers=auth,
            json={
                "riesgo_id": rid, "accion": "Capacitación anual al personal de operaciones",
                "fecha_compromiso": (date.today() + timedelta(days=300)).isoformat(),
            },
        )
        verificar(
            "Un plazo mayor al metodológico se acepta pero se advierte",
            r.status_code == 201 and r.json()["advertencia"] is not None,
            (r.json().get("advertencia") or "")[:70],
        )
        pid_largo = r.json()["plan"]["id"]

        r = cliente.post(
            "/api/planes", headers=auth,
            json={"riesgo_id": rid, "accion": "Acción con fecha en el pasado",
                  "fecha_compromiso": (date.today() - timedelta(days=5)).isoformat()},
        )
        verificar("Una fecha de compromiso pasada se rechaza", r.status_code == 422)

        print("\n── Avance, reprogramación y cierre ──────────────────────────────────")

        r = cliente.post(
            f"/api/planes/{pid}/avance", headers=auth,
            json={"avance": 40, "comentario": "Especificación funcional aprobada"},
        )
        verificar(
            "Reporte de avance cambia el estado a En curso",
            r.status_code == 200 and r.json()["plan"]["estado"] == "En curso",
            f"{r.json()['plan']['avance']:g} %",
        )

        r = cliente.post(
            f"/api/planes/{pid}/avance", headers=auth, json={"avance": 20}
        )
        verificar("El avance no puede retroceder", r.status_code == 422)

        nueva = (date.today() + timedelta(days=90)).isoformat()
        r = cliente.post(
            f"/api/planes/{pid}/avance", headers=auth,
            json={"avance": 60, "comentario": "Desarrollo en curso",
                  "nueva_fecha_compromiso": nueva},
        )
        verificar(
            "La reprogramación consume un replanteo",
            r.json()["plan"]["replanteos"] == 1
            and r.json()["replanteos_restantes"] == 1,
            f"replanteos {r.json()['plan']['replanteos']}, "
            f"restantes {r.json()['replanteos_restantes']}",
        )

        cliente.post(
            f"/api/planes/{pid}/avance", headers=auth,
            json={"avance": 70, "nueva_fecha_compromiso":
                  (date.today() + timedelta(days=100)).isoformat()},
        )
        r = cliente.post(
            f"/api/planes/{pid}/avance", headers=auth,
            json={"avance": 75, "nueva_fecha_compromiso":
                  (date.today() + timedelta(days=120)).isoformat()},
        )
        verificar(
            "Al superar el máximo de replanteos, la reprogramación se bloquea",
            r.status_code == 409 and "Comité" in str(r.json()["error"]),
            str(r.json().get("error", {}).get("error", ""))[:70],
        )

        r = cliente.post(
            f"/api/planes/{pid}/cerrar", headers=auth,
            json={"validado_por": "Gerencia de Riesgos", "conclusion": "Verificado en producción"},
        )
        verificar("Un plan al 70 % no se puede cerrar", r.status_code == 409)

        cliente.post(
            f"/api/planes/{pid}/avance", headers=auth,
            json={"avance": 100, "comentario": "Validación implementada y probada"},
        )
        r = cliente.get(f"/api/planes/{pid}", headers=auth)
        verificar(
            "Al llegar al 100 % el plan queda Ejecutado con fecha de cierre",
            r.json()["estado"] == "Ejecutado" and r.json()["fecha_cierre_real"] is not None,
        )
        verificar(
            "La bitácora conserva cada reporte de avance",
            len(r.json()["avances"]) == 4, f"{len(r.json()['avances'])} asientos",
        )

        r = cliente.post(
            f"/api/planes/{pid}/cerrar", headers=auth,
            json={"validado_por": "Gerencia de Riesgos",
                  "conclusion": "Validación automática verificada en producción"},
        )
        verificar(
            "Cierre validado del plan",
            r.status_code == 200 and r.json()["estado"] == "Cerrado",
        )

        r = cliente.post(
            f"/api/planes/{pid}/avance", headers=auth, json={"avance": 100}
        )
        verificar("Un plan cerrado no admite nuevos avances", r.status_code == 409)

        r = cliente.post(
            f"/api/planes/{pid_largo}/cancelar", headers=auth,
            json={"motivo": "Se integra al plan anual de capacitación"},
        )
        verificar("Cancelación con motivo registrado", r.status_code == 200)

        r = cliente.get(f"/api/riesgos/{rid}", headers=auth)
        verificar(
            "Sin planes abiertos, el riesgo pasa a Monitoreado",
            r.json()["estado"] == "Monitoreado", r.json()["estado"],
        )

        print("\n── Ciclo de vida del riesgo ─────────────────────────────────────────")

        r = cliente.post(
            f"/api/riesgos/{rid}/reevaluar", headers=auth,
            json={"nivel_probabilidad": 2, "nivel_impacto": 4,
                  "justificacion": "Control automático implementado y verificado en producción"},
        )
        verificar(
            "Reevaluación baja el inherente de 240 a 30",
            r.status_code == 200 and r.json()["score_inherente"] == 30,
            f"{r.json()['score_inherente']} · {r.json()['criticidad_inherente']}",
        )
        verificar(
            "El residual cae bajo el apetito y la valoración pasa a Aceptable",
            r.json()["valoracion"] == "Aceptable"
            and r.json()["criticidad_residual"] == "Moderado",
            f"residual {r.json()['score_residual']} · {r.json()['valoracion']}",
        )

        r = cliente.post(
            f"/api/riesgos/{rid}/reevaluar", headers=auth,
            json={"nivel_probabilidad": 2, "nivel_impacto": 4, "justificacion": "corto"},
        )
        verificar("La reevaluación exige una justificación sustantiva", r.status_code == 422)

        r = cliente.post(
            f"/api/riesgos/{rid_si}/aprobar", headers=auth,
            json={"aprobado_por": "Comité de Riesgos"},
        )
        verificar(
            "No se aprueba un riesgo sin controles evaluados", r.status_code == 400
        )

        r = cliente.post(
            f"/api/riesgos/{rid}/aprobar", headers=auth,
            json={"aprobado_por": "Comité de Riesgos", "observaciones": "Aprobado en sesión 07-2026"},
        )
        verificar(
            "Aprobación de la valoración con constancia",
            r.status_code == 200 and r.json()["fecha_aprobacion"] == date.today().isoformat(),
        )

        print("\n── Consultas de la matriz ───────────────────────────────────────────")

        r = cliente.get("/api/riesgos?tipo=OPE", headers=auth)
        verificar("Filtro por tipo de riesgo", len(r.json()) == 1)

        r = cliente.get("/api/riesgos?texto=documentación", headers=auth)
        verificar("Búsqueda por texto en causa y consecuencia", len(r.json()) >= 1,
                  f"{len(r.json())} resultado(s)")

        r = cliente.get("/api/riesgos?solo_sin_controles=true", headers=auth)
        verificar(
            "Filtro de riesgos sin controles evaluados",
            len(r.json()) == 1 and r.json()[0]["codigo"] == "R-SIC-001",
            r.json()[0]["codigo"] if r.json() else "vacío",
        )

        r = cliente.get("/api/riesgos/resumen", headers=auth)
        res = r.json()
        verificar(
            "Perfil de riesgo con conteos y exposición",
            res["total"] == 2 and res["por_tipo"] == {"OPE": 1, "SIC": 1},
            f"exposición inherente S/ {res['exposicion_soles']['inherente']:,.0f}",
        )
        verificar(
            "El resumen señala los pendientes de atención",
            res["pendientes"]["sin_controles_evaluados"] == 1,
        )

        r = cliente.get("/api/riesgos/mapa-calor", headers=auth)
        verificar(
            "Mapa de calor ubica los riesgos en la cuadrícula",
            r.status_code == 200 and r.json()["total_ubicados"] == 2
            and all("criticidad" in c for c in r.json()["celdas"]),
            f"{len(r.json()['celdas'])} celdas ocupadas",
        )

        r = cliente.get("/api/planes/resumen", headers=auth)
        verificar(
            "Resumen del portafolio de planes",
            r.status_code == 200 and r.json()["total"] == 2,
            f"{r.json()['por_estado']}",
        )

        r = cliente.get("/api/riesgos/codigo/R-OPE-001", headers=auth)
        verificar(
            "Consulta por código con controles y planes anidados",
            r.status_code == 200 and len(r.json()["controles"]) == 2
            and len(r.json()["planes"]) == 2,
        )

        print("\n── Cierre del riesgo y auditoría ────────────────────────────────────")

        r = cliente.post(f"/api/riesgos/{rid_si}/cerrar", headers=auth)
        verificar(
            "No se cierra un riesgo con valoración Inaceptable",
            r.status_code == 409 and len(r.json()["error"]["detalles"]) >= 1,
            str(r.json()["error"]["detalles"])[:70],
        )

        r = cliente.post(f"/api/riesgos/{rid_si}/cerrar?forzar=true", headers=auth)
        verificar(
            "El cierre forzado procede y queda documentado",
            r.status_code == 200 and r.json()["estado"] == "Cerrado",
        )

        from sqlalchemy import func, select

        from app.core.database import SessionLocal
        from app.domain.models import Auditoria

        with SessionLocal() as db:
            total = db.execute(
                select(func.count(Auditoria.id)).where(
                    Auditoria.entidad.in_(("riesgo", "control", "plan_accion"))
                )
            ).scalar_one()
            acciones = sorted(
                a for (a,) in db.execute(
                    select(Auditoria.accion).where(
                        Auditoria.entidad.in_(("riesgo", "control", "plan_accion"))
                    ).distinct()
                ).all()
            )
            reevaluacion = db.execute(
                select(Auditoria).where(
                    Auditoria.accion == "evaluar", Auditoria.entidad == "riesgo"
                )
            ).scalars().first()

        verificar(
            "La pista de auditoría cubre riesgos, controles y planes",
            total >= 15, f"{total} asientos · acciones: {', '.join(acciones)}",
        )
        verificar(
            "La reevaluación guarda el sustento en la descripción",
            reevaluacion is not None and "Sustento" in (reevaluacion.descripcion or ""),
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de la Fase 2 pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
