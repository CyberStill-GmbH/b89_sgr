"""
Prueba de la valoración de los riesgos de seguridad de la información.

Un riesgo de seguridad no se valora en dinero: se valora por el daño al activo que afecta.
El impacto económico es propio del riesgo operacional y de continuidad del negocio.

Esta prueba verifica las tres consecuencias de esa regla: que un riesgo SI exija el activo
afectado, que rechace el impacto en soles, y que su impacto quede anclado en la valoración
que el inventario de activos da a la dimensión comprometida.

También comprueba que la criticidad de un activo sea el máximo de sus tres dimensiones, como
corresponde a la práctica de gestión de activos de información, y no el promedio.

Uso:  PYTHONPATH=. python scripts/prueba_seguridad.py
"""
from __future__ import annotations

import sys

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


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        print("\n── La criticidad de un activo es el máximo, no el promedio ──────────")

        # Confidencialidad alta, las otras dos bajas: el promedio lo diluiría
        base = c.post("/api/activos", headers=auth, json={
            "codigo": "AI-001", "nombre": "Base de datos de clientes",
            "tipo": "Base de datos", "clasificacion": "Confidencial",
            "confidencialidad": 5, "integridad": 2, "disponibilidad": 2,
            "propietario": "Gerencia de Operaciones",
        })
        verificar("Se registra un activo con una sola dimensión crítica",
                  base.status_code == 201, base.text[:100])
        activo = base.json()
        verificar(
            "Su criticidad es «Muy alta» por la confidencialidad, no «Baja» por el promedio",
            activo["criticidad"] == "Muy alta",
            f"C5 I2 D2 → {activo['criticidad']} (el promedio daría Baja)",
        )

        registros = c.post("/api/activos", headers=auth, json={
            "codigo": "AI-002", "nombre": "Registros contables del ejercicio",
            "tipo": "Información", "clasificacion": "Interno",
            "confidencialidad": 2, "integridad": 4, "disponibilidad": 2,
        }).json()
        verificar(
            "Un activo cuya integridad es lo crítico hereda ese nivel",
            registros["criticidad"] == "Alta",
            f"C2 I4 D2 → {registros['criticidad']}",
        )

        portal = c.post("/api/activos", headers=auth, json={
            "codigo": "AI-003", "nombre": "Portal de banca por internet",
            "tipo": "Aplicación", "clasificacion": "Público",
            "confidencialidad": 2, "integridad": 3, "disponibilidad": 5,
        }).json()
        verificar(
            "Y uno cuya disponibilidad es lo crítico, también",
            portal["criticidad"] == "Muy alta",
            f"C2 I3 D5 → {portal['criticidad']}",
        )

        print("\n── Un riesgo SI exige el activo que afecta ──────────────────────────")

        r = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC", "nombre": "Acceso no autorizado a la base de datos de clientes",
            "dimension_si": "Confidencialidad",
            "nivel_probabilidad": 3, "nivel_impacto": 5,
        })
        verificar(
            "Sin activo afectado no se puede registrar",
            r.status_code == 422 and "activo" in str(r.json()["error"]).lower(),
            str(r.json()["error"]["detalles"][0])[:66] + "…",
        )

        r = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC", "nombre": "Riesgo de seguridad valorado en dinero",
            "dimension_si": "Confidencialidad", "activos": [activo["id"]],
            "nivel_probabilidad": 3, "nivel_impacto": 5, "impacto_soles": 80000,
        })
        verificar(
            "Y el impacto en soles se rechaza con la razón explicada",
            r.status_code == 422 and "no se valora en soles" in str(r.json()),
            "el importe es propio de RO y CN",
        )

        r = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC", "nombre": "Acceso no autorizado a la base de datos de clientes",
            "causa": "Permisos heredados que no se revocan al cambiar de puesto",
            "dimension_si": "Confidencialidad",
            "activos": [activo["id"]],
            "nivel_probabilidad": 3, "nivel_impacto": 5,
            "responsable": "Jefatura de TI",
        })
        verificar("Con el activo indicado, el riesgo se registra",
                  r.status_code == 201, r.json().get("codigo", r.text[:80]))
        riesgo_si = r.json()

        print("\n── El impacto se ancla en el activo, no en un importe ───────────────")

        detalle = c.get(f"/api/riesgos/{riesgo_si['id']}", headers=auth).json()
        verificar(
            "La ficha del riesgo trae el activo afectado",
            len(detalle["activos"]) == 1
            and detalle["activos"][0]["codigo"] == "AI-001",
            f"{detalle['activos'][0]['codigo']} — {detalle['activos'][0]['nombre']}",
        )
        sugerencia = detalle["impacto_por_activo"]
        verificar(
            "Y el impacto que sugiere el inventario, con su explicación",
            sugerencia is not None and sugerencia["nivel_sugerido"] == 5
            and sugerencia["coincide"] is True,
            f"nivel {sugerencia['nivel_sugerido']} "
            f"({sugerencia['etiqueta_sugerida']}) · coincide",
        )
        verificar(
            "La sugerencia se lee de la dimensión comprometida, no del máximo del activo",
            sugerencia["dimension"] == "Confidencialidad"
            and sugerencia["activos"][0]["valoracion"] == 5,
            "confidencialidad 5 del activo → impacto 5",
        )
        verificar(
            "El riesgo no tiene exposición en soles, y es correcto que no la tenga",
            detalle["impacto_soles"] is None
            and detalle["exposicion_inherente"] is None,
        )
        verificar(
            "Pero sí tiene score y criticidad, calculados con probabilidad por impacto",
            detalle["score_inherente"] == 104
            and detalle["criticidad_inherente"] == "Muy alto",
            f"4 × 26 = {detalle['score_inherente']:g} ({detalle['criticidad_inherente']})",
        )

        print("\n── Cuando el analista se aparta del inventario, se nota ─────────────")

        r = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC", "nombre": "Alteración de los registros contables del ejercicio",
            "dimension_si": "Integridad", "activos": [registros["id"]],
            "nivel_probabilidad": 2, "nivel_impacto": 2,
        })
        apartado = c.get(f"/api/riesgos/{r.json()['id']}", headers=auth).json()
        verificar(
            "Un impacto distinto al del activo se admite, pero queda señalado",
            apartado["impacto_por_activo"]["coincide"] is False
            and apartado["impacto_por_activo"]["nivel_sugerido"] == 4
            and apartado["impacto_por_activo"]["nivel_registrado"] == 2,
            "registrado 2 · sugerido 4 por la integridad del activo",
        )
        verificar(
            "Con la explicación de qué revisar",
            "inventario de activos está actualizado"
            in apartado["impacto_por_activo"]["explicacion"],
        )

        print("\n── Varios activos afectados: manda el más expuesto ──────────────────")

        r = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC",
            "nombre": "Caída del portal por indisponibilidad de la plataforma",
            "dimension_si": "Disponibilidad",
            "activos": [portal["id"], registros["id"]],
            "nivel_probabilidad": 2, "nivel_impacto": 5,
        })
        varios = c.get(f"/api/riesgos/{r.json()['id']}", headers=auth).json()
        verificar(
            "El impacto sale del activo más expuesto en esa dimensión",
            varios["impacto_por_activo"]["nivel_sugerido"] == 5
            and len(varios["impacto_por_activo"]["activos"]) == 2,
            "portal D5 y registros D2 → sugiere 5",
        )
        verificar(
            "Y la ficha lista los dos activos afectados",
            len(varios["activos"]) == 2,
            ", ".join(a["codigo"] for a in varios["activos"]),
        )

        r = c.patch(f"/api/riesgos/{varios['id']}", headers=auth, json={"activos": []})
        verificar(
            "Un riesgo SI no puede quedarse sin activo",
            r.status_code == 422 and "sin activo" in str(r.json()["error"]),
        )

        r = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC", "nombre": "Riesgo sobre un activo inexistente",
            "dimension_si": "Integridad", "activos": [9999],
            "nivel_probabilidad": 2, "nivel_impacto": 2,
        })
        verificar("Un activo inexistente se rechaza", r.status_code == 404)

        print("\n── El riesgo operacional y de continuidad no cambian ────────────────")

        r = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Faltante de efectivo en caja de agencia",
            "factor_ro": "Personal", "tipo_evento": "Fraude interno",
            "nivel_probabilidad": 3, "nivel_impacto": 3, "impacto_soles": 30000,
        })
        ro = c.get(f"/api/riesgos/{r.json()['id']}", headers=auth).json()
        verificar(
            "Un riesgo operacional sigue admitiendo su impacto en soles",
            r.status_code == 201 and ro["impacto_soles"] == 30000
            and ro["exposicion_inherente"] == 120000.0,
            f"S/ 30 000 × factor 4 = S/ {ro['exposicion_inherente']:,.0f}",
        )
        verificar(
            "Y no requiere activo ni recibe sugerencia por activo",
            ro["activos"] == [] and ro["impacto_por_activo"] is None,
        )

        r = c.post("/api/riesgos", headers=auth, json={
            "tipo": "FIN", "nombre": "Interrupción prolongada del core bancario",
            "nivel_probabilidad": 2, "nivel_impacto": 5, "impacto_soles": 400000,
        })
        verificar(
            "Un riesgo de continuidad también conserva el importe",
            r.status_code == 201 and r.json()["impacto_soles"] == 400000,
        )

        print("\n── La exposición económica solo suma lo que corresponde ────────────")

        resumen = c.get("/api/riesgos/resumen", headers=auth).json()
        verificar(
            "La exposición del portafolio no incluye los riesgos de seguridad",
            resumen["exposicion_soles"]["inherente"] == 120000.0 + 400000.0 * 2,
            f"S/ {resumen['exposicion_soles']['inherente']:,.0f} "
            "= solo RO y CN",
        )
        verificar(
            "Pero los riesgos SI sí cuentan en el reparto por criticidad",
            sum(resumen["por_criticidad_inherente"].values()) == resumen["total"]
            and resumen["por_tipo"].get("SIC", 0) == 3,
            f"{resumen['por_tipo']}",
        )

        print("\n── El mapa de calor los ubica igual ─────────────────────────────────")

        mapa = c.get("/api/riesgos/mapa-calor", headers=auth).json()
        codigos = [x["codigo"] for celda in mapa["celdas"] for x in celda["riesgos"]]
        verificar(
            "Todos los riesgos se ubican, sean SI, RO o CN",
            mapa["total_ubicados"] == resumen["total"]
            and any(x.startswith("R-SI") for x in codigos),
            f"{mapa['total_ubicados']} ubicados, "
            f"{sum(1 for x in codigos if x.startswith('R-SI'))} de seguridad",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de riesgo de seguridad pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
