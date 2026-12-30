"""
Prueba del encadenamiento entre riesgo, control y plan.

La jerarquía del sistema es que un control mitiga un riesgo y un plan corrige la debilidad
de un control. Esta prueba verifica que ese encadenamiento se respete de verdad: que el
riesgo de un plan se derive de su control y no se pueda contradecir, que la codificación
refleje la pertenencia, y que quede el camino abierto para el único caso en que un plan no
puede colgar de un control, que es cuando la acción consiste en crear uno nuevo.

Uso:  PYTHONPATH=. python scripts/prueba_vinculos.py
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


FLOJO = {
    "d_segun_diseno": 50, "d_oportunidad": 25, "d_periodicidad": 50,
    "d_asignacion": 50, "d_documentacion": 25, "d_constancia": 25,
    "e_materializacion": 50, "e_diseno_cobertura": 25, "e_evidencia": 25,
}
COMPROMISO = (date.today() + timedelta(days=60)).isoformat()


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        print("\n── Un control pertenece a un riesgo ─────────────────────────────────")

        riesgo_a = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Faltante de efectivo en caja de agencia",
            "factor_ro": "Personal", "tipo_evento": "Fraude interno",
            "nivel_probabilidad": 4, "nivel_impacto": 3, "impacto_soles": 50000,
        }).json()
        # Un riesgo de seguridad ancla su impacto en un activo, así que hace falta uno
        activo_si = c.post("/api/activos", headers=auth, json={
            "codigo": "AI-001", "nombre": "Base de datos de clientes",
            "tipo": "Base de datos", "clasificacion": "Confidencial",
            "confidencialidad": 5, "integridad": 4, "disponibilidad": 4,
        }).json()["id"]

        riesgo_b = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC", "nombre": "Acceso no autorizado a la base de clientes",
            "dimension_si": "Confidencialidad", "activos": [activo_si],
            "nivel_probabilidad": 3, "nivel_impacto": 5,
        }).json()

        control_a = c.post(f"/api/riesgos/{riesgo_a['id']}/controles", headers=auth, json={
            "nombre": "Arqueo de caja al cierre de turno", "tipo": "Detectivo",
            "frecuencia": "Diaria", "responsable": "Jefatura de Agencias",
        })
        verificar("Se agrega un control a un riesgo", control_a.status_code == 201)
        control_a = control_a.json()
        verificar(
            "El código del control deriva del riesgo que mitiga",
            control_a["codigo"] == "C-OPE-001.1" and control_a["riesgo_id"] == riesgo_a["id"],
            control_a["codigo"],
        )

        segundo = c.post(f"/api/riesgos/{riesgo_a['id']}/controles", headers=auth, json={
            "nombre": "Rotación del personal de caja", "tipo": "Preventivo",
            "frecuencia": "Trimestral",
        }).json()
        verificar(
            "El correlativo del control avanza dentro de su riesgo",
            segundo["codigo"] == "C-OPE-001.2", segundo["codigo"],
        )

        control_b = c.post(f"/api/riesgos/{riesgo_b['id']}/controles", headers=auth, json={
            "nombre": "Revisión trimestral de perfiles de acceso", "tipo": "Detectivo",
            "frecuencia": "Trimestral",
        }).json()
        verificar(
            "Cada riesgo lleva su propia numeración de controles",
            control_b["codigo"] == "C-SIC-001.1", control_b["codigo"],
        )

        r = c.post("/api/riesgos/9999/controles", headers=auth, json={
            "nombre": "Control sobre un riesgo inexistente", "tipo": "Preventivo",
            "frecuencia": "Mensual",
        })
        verificar("No se puede agregar un control a un riesgo inexistente", r.status_code == 404)

        print("\n── Un plan corrige la debilidad de un control ───────────────────────")

        c.post(f"/api/controles/{control_a['id']}/evaluar", headers=auth, json=FLOJO)

        r = c.post(f"/api/controles/{control_a['id']}/planes", headers=auth, json={
            "accion": "Incorporar arqueo intermedio en el turno de tarde",
            "responsable": "Jefatura de Agencias", "fecha_compromiso": COMPROMISO,
        })
        verificar("Se agrega un plan sobre un control", r.status_code == 201, r.text[:110])
        plan = r.json()["plan"]
        verificar(
            "El plan queda vinculado al control",
            plan["control_id"] == control_a["id"]
            and plan["control_codigo"] == control_a["codigo"],
            f"{plan['codigo']} corrige {plan['control_codigo']}",
        )
        verificar(
            "Y el riesgo se deriva del control, sin pedirlo",
            plan["riesgo_id"] == riesgo_a["id"] and plan["riesgo_codigo"] == riesgo_a["codigo"],
            f"riesgo {plan['riesgo_codigo']}",
        )
        verificar(
            "El origen se deduce del vínculo",
            plan["origen"] == "Debilidad de control", plan["origen"],
        )
        verificar(
            "La prioridad se deduce de la criticidad del riesgo",
            plan["prioridad"] in ("Alta", "Crítica"), plan["prioridad"],
        )

        r = c.get(f"/api/controles/{control_a['id']}/planes", headers=auth)
        verificar(
            "Los planes de un control se consultan desde el control",
            r.status_code == 200 and len(r.json()) == 1
            and r.json()[0]["codigo"] == plan["codigo"],
        )

        r = c.get(f"/api/controles/{segundo['id']}/planes", headers=auth)
        verificar(
            "Un control sin planes devuelve una lista vacía, no un error",
            r.status_code == 200 and r.json() == [],
        )

        r = c.post("/api/controles/9999/planes", headers=auth, json={
            "accion": "Plan sobre un control inexistente", "fecha_compromiso": COMPROMISO,
        })
        verificar("No se puede colgar un plan de un control inexistente", r.status_code == 404)

        print("\n── El vínculo no se puede contradecir ───────────────────────────────")

        r = c.post("/api/planes", headers=auth, json={
            "accion": "Plan con un control que no pertenece al riesgo indicado",
            "control_id": control_b["id"], "riesgo_id": riesgo_a["id"],
            "fecha_compromiso": COMPROMISO,
        })
        verificar(
            "Un control de otro riesgo se rechaza con una explicación clara",
            r.status_code == 422 and "no pertenece" in str(r.json()["error"]),
            str(r.json()["error"].get("detalles", [""])[0])[:66] + "…",
        )

        r = c.post("/api/planes", headers=auth, json={
            "accion": "Plan indicando el control y su riesgo correcto",
            "control_id": control_b["id"], "riesgo_id": riesgo_b["id"],
            "fecha_compromiso": COMPROMISO,
        })
        verificar(
            "Indicar el control y su riesgo verdadero es válido y redundante",
            r.status_code == 201
            and r.json()["plan"]["riesgo_id"] == riesgo_b["id"],
        )

        r = c.post("/api/planes", headers=auth, json={
            "accion": "Plan sin vínculo con nada del sistema",
            "fecha_compromiso": COMPROMISO,
        })
        verificar(
            "Un plan sin control ni riesgo se rechaza",
            # Se comprueba el CONTRATO, no la redacción: que rechace y que enumere las salidas.
            # Atarlo a una palabra concreta hizo que esta prueba fallara durante semanas por un
            # cambio de texto que no rompía nada.
            r.status_code == 422
            and all(
                palabra in str(r.json()["error"]).lower()
                for palabra in ("control", "riesgo", "evento", "indicador", "origen")
            ),
            str(r.json()["error"].get("detalles", [""])[0])[:62] + "…",
        )

        print("\n── El caso del control que todavía no existe ────────────────────────")

        r = c.post("/api/planes", headers=auth, json={
            "accion": "Implementar un control de doble validación que hoy no existe",
            "riesgo_id": riesgo_b["id"], "fecha_compromiso": COMPROMISO,
        })
        verificar(
            "Un plan puede colgar solo del riesgo cuando la acción es crear un control",
            r.status_code == 201 and r.json()["plan"]["control_id"] is None,
            r.json()["plan"]["codigo"],
        )
        verificar(
            "Y en ese caso el origen es la evaluación de riesgos, no una debilidad de control",
            r.json()["plan"]["origen"] == "Evaluación de riesgos",
            r.json()["plan"]["origen"],
        )

        print("\n── El listado muestra el encadenamiento completo ────────────────────")

        planes = c.get("/api/planes", headers=auth).json()
        verificar(
            "Cada plan del listado dice qué control corrige y de qué riesgo es",
            len(planes) == 3
            and all("control_codigo" in p and "riesgo_codigo" in p for p in planes),
            f"{len(planes)} planes",
        )
        con_control = [p for p in planes if p["control_codigo"]]
        sin_control = [p for p in planes if not p["control_codigo"]]
        verificar(
            "Se distinguen los que corrigen un control de los que crean uno nuevo",
            len(con_control) == 2 and len(sin_control) == 1,
            f"{len(con_control)} sobre controles, {len(sin_control)} para crear un control",
        )
        verificar(
            "Todos tienen un riesgo asociado, sin excepción",
            all(p["riesgo_codigo"] for p in planes),
        )

        print("\n── El encadenamiento se refleja en la matriz ────────────────────────")

        detalle = c.get(f"/api/riesgos/{riesgo_a['id']}", headers=auth).json()
        verificar(
            "La ficha del riesgo trae sus controles y sus planes",
            len(detalle["controles"]) == 2 and len(detalle["planes"]) == 1,
            f"{len(detalle['controles'])} controles, {len(detalle['planes'])} plan",
        )
        verificar(
            "Y el plan de la ficha indica el control que corrige",
            detalle["planes"][0]["control_id"] == control_a["id"],
        )
        verificar(
            "El riesgo pasó a estado de tratamiento al registrarse el plan",
            detalle["estado"] == "En tratamiento", detalle["estado"],
        )

        r = c.get("/api/planes/mapa-calor", headers=auth).json()
        ubicados = sum(len(celda["planes"]) for celda in r["celdas"])
        verificar(
            "El mapa de planes ubica los tres, tomando la criticidad del riesgo derivado",
            ubicados == 3, f"{ubicados} planes ubicados",
        )

        print("\n── Constancia en la pista de auditoría ──────────────────────────────")

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "plan_accion", "accion": "crear"}).json()["filas"]
        con_control = [a for a in asientos
                       if a["descripcion"] and "sobre el control" in a["descripcion"]]
        verificar(
            "El asiento del plan registra sobre qué control se creó",
            len(con_control) >= 1,
            con_control[0]["descripcion"][:76] + "…" if con_control else "",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones del encadenamiento pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
