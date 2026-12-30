"""
Prueba del apetito de pérdida.

El Comité aprueba cada año cuánta pérdida operacional está dispuesta a asumir la entidad,
como un porcentaje del patrimonio efectivo al cierre del ejercicio. Esta prueba verifica que
esos valores sean editables, que la historia de cada año se conserve, que los montos en soles
se deriven y no se declaren, y que la pérdida acumulada se contraste contra el límite del
ejercicio en que ocurrió y no contra el vigente hoy.

Uso:  PYTHONPATH=. python scripts/prueba_apetito.py
"""
from __future__ import annotations

import sys
from datetime import date

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0
ANIO = date.today().year


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        print("\n── Antes de declarar nada ───────────────────────────────────────────")

        r = c.get("/api/apetito/vigente", headers=auth)
        verificar(
            "El sistema informa que todavía no hay apetito aprobado",
            r.status_code == 200 and r.json()["declarado"] is False,
            r.json()["mensaje"][:66] + "…",
        )
        verificar(
            "Y propone los valores de partida de los parámetros",
            r.json()["sugerencia"]["apetito_pct"] == 0.45
            and r.json()["sugerencia"]["tolerancia_pct"] == 0.65,
            f"{r.json()['sugerencia']['apetito_pct']} % / "
            f"{r.json()['sugerencia']['tolerancia_pct']} %",
        )

        r = c.get("/api/apetito/consumo", headers=auth)
        verificar(
            "Sin declaración, el consumo advierte que no hay contra qué comparar",
            r.json()["estado"] == "Sin declarar" and "no se puede contrastar" in r.json()["advertencia"],
        )

        print("\n── Declarar el ejercicio anterior y el actual ───────────────────────")

        r = c.post("/api/apetito", headers=auth, json={
            "anio": ANIO - 1,
            "monto_base": 165_000_000,
            "apetito_pct": 0.45,
            "tolerancia_pct": 0.65,
            "aprobado_por": "Comité de Riesgos",
            "fecha_aprobacion": f"{ANIO - 1}-03-18",
            "acta": f"Acta CR-{ANIO - 1}-03",
        })
        verificar(f"Declarar el apetito de {ANIO - 1}", r.status_code == 201, r.text[:110])
        anterior = r.json()
        verificar(
            "Los montos en soles se derivan de la base y el porcentaje",
            anterior["apetito_soles"] == 742500.0 and anterior["tolerancia_soles"] == 1072500.0,
            f"apetito S/ {anterior['apetito_soles']:,.2f} · "
            f"tolerancia S/ {anterior['tolerancia_soles']:,.2f}",
        )
        verificar(
            "La base declarada es el patrimonio efectivo al cierre",
            anterior["base_calculo"] == "Patrimonio efectivo al cierre del año",
            anterior["base_calculo"],
        )

        r = c.get("/api/apetito/sugerencia", headers=auth)
        verificar(
            "Al declarar el año nuevo se proponen los porcentajes del anterior",
            r.json()["anio"] == ANIO and r.json()["apetito_pct"] == 0.45
            and r.json()["monto_base"] == 165_000_000,
            r.json()["referencia"][:62] + "…",
        )

        r = c.post("/api/apetito", headers=auth, json={
            "anio": ANIO,
            "monto_base": 180_000_000,
            "apetito_pct": 0.45,
            "tolerancia_pct": 0.65,
            "aprobado_por": "Comité de Riesgos",
            "fecha_aprobacion": f"{ANIO}-03-20",
            "acta": f"Acta CR-{ANIO}-03",
            "observaciones": "Base actualizada con el patrimonio efectivo del cierre anterior.",
        })
        verificar(f"Declarar el apetito de {ANIO}", r.status_code == 201)
        actual = r.json()
        verificar(
            "El patrimonio efectivo actualizado eleva el límite en soles",
            actual["apetito_soles"] == 810000.0
            and actual["apetito_soles"] > anterior["apetito_soles"],
            f"S/ {anterior['apetito_soles']:,.0f} → S/ {actual['apetito_soles']:,.0f}",
        )

        r = c.get("/api/apetito/vigente", headers=auth)
        verificar(
            "La declaración vigente es la del ejercicio en curso",
            r.json()["declarado"] is True
            and r.json()["declaracion"]["anio"] == ANIO
            and r.json()["corresponde_al_ejercicio_actual"] is True,
        )

        print("\n── Los dos ejercicios conviven en la historia ───────────────────────")

        r = c.get("/api/apetito", headers=auth)
        verificar(
            "La historia conserva una declaración por año, de la más reciente atrás",
            len(r.json()) == 2 and [d["anio"] for d in r.json()] == [ANIO, ANIO - 1],
            ", ".join(str(d["anio"]) for d in r.json()),
        )
        verificar(
            "Cada una conserva su propia base, sin contaminarse",
            r.json()[0]["monto_base"] == 180_000_000
            and r.json()[1]["monto_base"] == 165_000_000,
        )
        verificar(
            "Y el acta con que la aprobó el Comité",
            all(d["acta"] and d["aprobado_por"] == "Comité de Riesgos" for d in r.json()),
            r.json()[0]["acta"],
        )

        r = c.post("/api/apetito", headers=auth, json={
            "anio": ANIO, "monto_base": 200_000_000,
            "apetito_pct": 0.5, "tolerancia_pct": 0.7,
        })
        verificar(
            "No se puede declarar dos veces el mismo ejercicio",
            r.status_code == 409 and "Modifícala" in str(r.json()["error"]),
        )

        print("\n── Los valores son editables, que es lo que se pidió ────────────────")

        r = c.patch(f"/api/apetito/{ANIO}", headers=auth, json={
            "monto_base": 192_400_000,
            "acta": f"Acta CR-{ANIO}-07",
            "observaciones": "Patrimonio efectivo rectificado tras el cierre auditado.",
        })
        verificar(
            "Se puede corregir el patrimonio efectivo del ejercicio",
            r.status_code == 200 and r.json()["monto_base"] == 192_400_000,
            f"S/ {r.json()['monto_base']:,.2f}",
        )
        verificar(
            "Y los montos en soles se recalculan solos",
            r.json()["apetito_soles"] == 865800.0
            and r.json()["tolerancia_soles"] == 1250600.0,
            f"apetito S/ {r.json()['apetito_soles']:,.2f}",
        )

        r = c.patch(f"/api/apetito/{ANIO}", headers=auth, json={"apetito_pct": 0.6})
        verificar(
            "También se pueden ajustar los porcentajes",
            r.status_code == 200 and r.json()["apetito_pct"] == 0.6,
            f"{r.json()['apetito_pct']} % → S/ {r.json()['apetito_soles']:,.2f}",
        )
        c.patch(f"/api/apetito/{ANIO}", headers=auth, json={"apetito_pct": 0.45})

        print("\n── Lo que no se admite ──────────────────────────────────────────────")

        r = c.patch(f"/api/apetito/{ANIO}", headers=auth,
                    json={"apetito_pct": 0.9, "tolerancia_pct": 0.5})
        verificar(
            "El apetito no puede superar la tolerancia",
            r.status_code == 422 and "no puede superar" in str(r.json()["error"]),
            str(r.json()["error"]["detalles"][0])[:70] + "…",
        )

        r = c.post("/api/apetito", headers=auth, json={
            "anio": 1998, "monto_base": 1000, "apetito_pct": 1, "tolerancia_pct": 2})
        verificar("Un año fuera de rango razonable se rechaza", r.status_code == 422)

        r = c.post("/api/apetito", headers=auth, json={
            "anio": ANIO - 2, "monto_base": -500, "apetito_pct": 1, "tolerancia_pct": 2})
        verificar("Un monto base negativo se rechaza", r.status_code == 422)

        r = c.post("/api/apetito", headers=auth, json={
            "anio": ANIO - 2, "monto_base": 1000, "apetito_pct": 0, "tolerancia_pct": 2})
        verificar("Un porcentaje en cero se rechaza", r.status_code == 422)

        r = c.get(f"/api/apetito/{ANIO - 5}", headers=auth)
        verificar(
            "Consultar un ejercicio sin declaración explica qué falta",
            r.status_code == 404 and "Comité" in str(r.json()["error"]),
        )

        print("\n── El consumo del apetito ───────────────────────────────────────────")

        riesgo = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Riesgo que se materializa para medir el consumo",
            "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "nivel_probabilidad": 3, "nivel_impacto": 3, "impacto_soles": 500000,
        }).json()

        r = c.get("/api/apetito/consumo", headers=auth)
        verificar(
            "Sin pérdidas, el consumo es cero y el estado es dentro del apetito",
            r.json()["perdida_acumulada"] == 0 and r.json()["estado"] == "Dentro del apetito",
            f"apetito S/ {r.json()['apetito_soles']:,.2f}",
        )

        # Pérdida por debajo del apetito (865 800)
        c.post("/api/eventos", headers=auth, json={
            "titulo": "Pérdida moderada dentro del apetito del ejercicio",
            "riesgo_id": riesgo["id"], "fecha_ocurrencia": f"{ANIO}-02-10",
            "fecha_descubrimiento": f"{ANIO}-02-11", "perdida_bruta": 400_000,
        })
        r = c.get("/api/apetito/consumo", headers=auth)
        verificar(
            "Una pérdida por debajo del apetito reporta el porcentaje consumido",
            r.json()["estado"] == "Dentro del apetito"
            and r.json()["consumo_del_apetito_pct"] == 46.2,
            f"S/ {r.json()['perdida_acumulada']:,.0f} = "
            f"{r.json()['consumo_del_apetito_pct']} % del apetito",
        )
        verificar(
            "E informa el margen que queda",
            r.json()["margen_hasta_el_apetito"] == 465800.0,
            f"quedan S/ {r.json()['margen_hasta_el_apetito']:,.2f} hasta el apetito",
        )

        # Se cruza el apetito, sin llegar a la tolerancia (1 250 600)
        c.post("/api/eventos", headers=auth, json={
            "titulo": "Segunda pérdida que cruza el apetito",
            "riesgo_id": riesgo["id"], "fecha_ocurrencia": f"{ANIO}-05-20",
            "fecha_descubrimiento": f"{ANIO}-05-21", "perdida_bruta": 600_000,
        })
        r = c.get("/api/apetito/consumo", headers=auth)
        verificar(
            "Al cruzar el apetito el estado cambia y se explica qué corresponde hacer",
            r.json()["estado"] == "Sobre el apetito"
            and "informar al Comité" in r.json()["lectura"],
            f"S/ {r.json()['perdida_acumulada']:,.0f} · {r.json()['estado']}",
        )

        # Se cruza la tolerancia
        c.post("/api/eventos", headers=auth, json={
            "titulo": "Tercera pérdida que excede la tolerancia aprobada",
            "riesgo_id": riesgo["id"], "fecha_ocurrencia": f"{ANIO}-06-15",
            "fecha_descubrimiento": f"{ANIO}-06-16", "perdida_bruta": 400_000,
        })
        r = c.get("/api/apetito/consumo", headers=auth)
        verificar(
            "Al exceder la tolerancia el estado lo refleja y exige decisión formal",
            r.json()["estado"] == "Sobre la tolerancia"
            and "decisión formal" in r.json()["lectura"],
            f"S/ {r.json()['perdida_acumulada']:,.0f} vs tolerancia "
            f"S/ {r.json()['tolerancia_soles']:,.0f}",
        )

        print("\n── Cada pérdida se mide contra el apetito de su ejercicio ───────────")

        c.post("/api/eventos", headers=auth, json={
            "titulo": "Pérdida del ejercicio anterior",
            "riesgo_id": riesgo["id"], "fecha_ocurrencia": f"{ANIO - 1}-08-10",
            "fecha_descubrimiento": f"{ANIO - 1}-08-11", "perdida_bruta": 300_000,
        })
        r = c.get("/api/apetito/consumo", headers=auth, params={"anio": ANIO - 1})
        verificar(
            f"La pérdida de {ANIO - 1} se contrasta contra el apetito de {ANIO - 1}",
            r.json()["perdida_acumulada"] == 300_000
            and r.json()["apetito_soles"] == 742500.0,
            f"S/ 300,000 contra apetito S/ {r.json()['apetito_soles']:,.0f} "
            f"({r.json()['consumo_del_apetito_pct']} %)",
        )
        r = c.get("/api/apetito/consumo", headers=auth)
        verificar(
            f"Y no se mezcla con la del ejercicio {ANIO}",
            r.json()["perdida_acumulada"] == 1_400_000,
            f"{ANIO}: S/ {r.json()['perdida_acumulada']:,.0f}",
        )

        r = c.get("/api/apetito/serie", headers=auth)
        serie = r.json()
        verificar(
            "La serie compara, año por año, lo aprobado contra lo perdido",
            len(serie["ejercicios"]) == 2
            and serie["excedieron_la_tolerancia"] == [ANIO],
            f"excedieron la tolerancia: {serie['excedieron_la_tolerancia']}",
        )
        verificar(
            f"El ejercicio {ANIO - 1} quedó dentro de su apetito",
            (ANIO - 1) not in serie["excedieron_el_apetito"],
        )

        print("\n── La vigilancia avisa al Comité ────────────────────────────────────")

        r = c.get("/api/notificaciones/reglas", headers=auth)
        reglas = {x["codigo"]: x for x in r.json()}
        verificar(
            "Existe la regla que vigila el apetito de pérdida",
            "perdida_sobre_apetito" in reglas and reglas["perdida_sobre_apetito"]["activa"],
            f"{len(reglas)} reglas en total",
        )

        r = c.post("/api/notificaciones/vigilancia/ejecutar", headers=auth,
                   params={"regla": "perdida_sobre_apetito"})
        verificar(
            "La vigilancia emite el aviso cuando la pérdida excede el límite",
            r.json()["detalle_por_regla"].get("perdida_sobre_apetito") == 1,
            f"{r.json()['avisos_emitidos']} aviso(s)",
        )

        avisos = c.get("/api/notificaciones", headers=auth,
                       params={"entidad": "declaracion_apetito"}).json()
        verificar(
            "El aviso indica el monto, el porcentaje consumido y qué hacer",
            len(avisos) == 1 and "tolerancia" in avisos[0]["titulo"]
            and "%" in avisos[0]["mensaje"],
            avisos[0]["titulo"],
        )

        r = c.post("/api/notificaciones/vigilancia/ejecutar", headers=auth,
                   params={"regla": "perdida_sobre_apetito"})
        verificar(
            "Y no se repite en cada pasada",
            r.json()["detalle_por_regla"].get("perdida_sobre_apetito") == 0,
        )

        print("\n── Constancia de quién aprobó qué ───────────────────────────────────")

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "declaracion_apetito"}).json()["filas"]
        verificar(
            "Cada declaración y cada corrección queda asentada",
            len(asientos) >= 5,
            f"{len(asientos)} asientos",
        )
        modificaciones = [a for a in asientos
                          if a["descripcion"] and "Antes —" in a["descripcion"]]
        verificar(
            "El asiento de una corrección conserva los valores anteriores",
            len(modificaciones) >= 1,
            modificaciones[0]["descripcion"][:80] + "…" if modificaciones else "",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones del apetito de pérdida pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
