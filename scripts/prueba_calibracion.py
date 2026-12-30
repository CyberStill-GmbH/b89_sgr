"""
Prueba de la calibración metodológica.

Las decisiones que la metodología deja abiertas —cómo leer la escala de criticidad y
cuánto puede mitigar un control— tienen que ser parámetros con efecto real, no
constantes del código. Esta prueba verifica tres cosas: que cambiarlos altere la
clasificación de la matriz, que la simulación anticipe el efecto sin modificar nada, y
que un valor incoherente sea rechazado antes de dejar el motor en mal estado.

Uso:  PYTHONPATH=. python scripts/prueba_calibracion.py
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


PERFECTO = {
    "d_segun_diseno": 100, "d_oportunidad": 100, "d_periodicidad": 100,
    "d_asignacion": 100, "d_documentacion": 100, "d_constancia": 100,
    "e_materializacion": 100, "e_diseno_cobertura": 100, "e_evidencia": 100,
}


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        # Riesgo severo: probabilidad Alta (16) × impacto Alto (15) = 240
        riesgo = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Riesgo severo para calibrar la escala",
            "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "nivel_probabilidad": 4, "nivel_impacto": 4, "impacto_soles": 100000,
        }).json()
        rid = riesgo["id"]

        # Riesgo leve: probabilidad Muy baja (1) × impacto Muy bajo (1) = 1
        leve = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Riesgo leve para contrastar la escala",
            "factor_ro": "Personal", "tipo_evento": "Fraude interno",
            "nivel_probabilidad": 1, "nivel_impacto": 1, "impacto_soles": 1000,
        }).json()

        print("\n── La calibración vigente se puede consultar ────────────────────────")

        r = c.get("/api/catalogos/calibracion", headers=auth)
        cal = r.json()
        verificar(
            "La agregación por capas es la recomendada por defecto",
            cal["vigente"]["agregacion_controles"] == "capas"
            and cal["vigente"]["efecto_por_tipo_control"] is True,
            f"{cal['vigente']['agregacion_controles']} · "
            f"efecto por tipo {cal['vigente']['efecto_por_tipo_control']}",
        )
        verificar(
            "La calibración vigente es consultable",
            r.status_code == 200 and cal["vigente"]["escala_criticidad"] == "factores",
            f"escala {cal['vigente']['escala_criticidad']}, "
            f"mitigación {cal['vigente']['factor_mitigacion']:g}",
        )
        verificar(
            "Presenta las cuatro decisiones con su efecto explicado",
            len(cal["decisiones"]) == 4
            and {d["clave"] for d in cal["decisiones"]}
            == {"escala_criticidad", "agregacion_controles",
                "efecto_por_tipo_control", "factor_mitigacion"},
            ", ".join(d["clave"] for d in cal["decisiones"]),
        )
        verificar(
            "Cada modo de escala declara su score máximo",
            [o["score_maximo"] for o in cal["decisiones"][0]["opciones"]] == [832.0, 25.0],
            "832 por factores, 25 normalizada",
        )
        agregacion = next(d for d in cal["decisiones"]
                          if d["clave"] == "agregacion_controles")
        verificar(
            "El modo de agregación señala cuál está recomendado y por qué",
            any(o.get("recomendado") for o in agregacion["opciones"])
            and "504-2021" in " ".join(o["explicacion"] for o in agregacion["opciones"]),
            next(o["titulo"] for o in agregacion["opciones"] if o.get("recomendado")),
        )
        verificar(
            "Y el promedio queda advertido por premiar ocultar controles",
            "premia ocultar controles" in " ".join(
                o["explicacion"] for o in agregacion["opciones"]),
        )

        print("\n── El valor de partida reproduce la lectura más directa ─────────────")

        verificar(
            "Con la escala de factores, el riesgo severo da 240",
            riesgo["score_inherente"] == 240 and riesgo["criticidad_inherente"] == "Muy alto",
            f"score {riesgo['score_inherente']} ({riesgo['criticidad_inherente']})",
        )

        control = c.post(f"/api/riesgos/{rid}/controles", headers=auth, json={
            "nombre": "Control impecable en sus nueve variables",
            "tipo": "Preventivo", "frecuencia": "Permanente",
        }).json()
        c.post(f"/api/controles/{control['id']}/evaluar", headers=auth, json=PERFECTO)
        detalle = c.get(f"/api/riesgos/{rid}", headers=auth).json()
        verificar(
            "Con mitigación 0.5, un control perfecto solo reduce el riesgo a la mitad",
            detalle["solidez_controles"] == 100 and detalle["score_residual"] == 120
            and detalle["criticidad_residual"] == "Muy alto",
            f"240 → {detalle['score_residual']} y sigue siendo "
            f"{detalle['criticidad_residual'].lower()}",
        )
        verificar(
            "Que es justamente el problema: ni el control perfecto lo vuelve aceptable",
            detalle["valoracion"] == "Inaceptable", detalle["valoracion"],
        )

        print("\n── La simulación anticipa el efecto sin tocar nada ──────────────────")

        r = c.post("/api/catalogos/calibracion/simular", headers=auth, json={
            "escala_criticidad": "normalizada", "aplicar_umbrales_sugeridos": True,
        })
        sim = r.json()
        verificar(
            "Simular el cambio a escala normalizada",
            r.status_code == 200 and sim["simulacion"]["score_maximo"] == 25.0,
            f"umbrales {sim['simulacion']['umbrales']}",
        )
        fila = next(f for f in sim["detalle"] if f["codigo"] == riesgo["codigo"])
        verificar(
            "El riesgo severo pasaría de 240 a 16 en la escala normalizada",
            fila["score_inherente"]["vigente"] == 240
            and fila["score_inherente"]["simulado"] == 16,
            f"{fila['score_inherente']['vigente']} → {fila['score_inherente']['simulado']}",
        )
        verificar(
            "La simulación cuenta cuántos riesgos cambiarían de clasificación",
            sim["cambian_de_criticidad"] >= 1,
            f"{sim['cambian_de_criticidad']} de {sim['riesgos_evaluados']} riesgos",
        )
        verificar(
            "Compara el reparto de criticidad vigente contra el simulado",
            "vigente" in sim["criticidad_residual"] and "simulado" in sim["criticidad_residual"],
            f"{sim['criticidad_residual']['vigente']} → {sim['criticidad_residual']['simulado']}",
        )

        sin_cambios = c.get(f"/api/riesgos/{rid}", headers=auth).json()
        verificar(
            "Simular no modificó la matriz",
            sin_cambios["score_inherente"] == 240 and sin_cambios["score_residual"] == 120,
            f"el riesgo sigue en {sin_cambios['score_inherente']} / "
            f"{sin_cambios['score_residual']}",
        )

        print("\n── Aplicar la calibración revalora la matriz ────────────────────────")

        r = c.post("/api/catalogos/calibracion", headers=auth, json={
            "escala_criticidad": "normalizada", "aplicar_umbrales_sugeridos": True,
        })
        aplicado = r.json()
        verificar(
            "Aplicar la escala normalizada con sus umbrales sugeridos",
            r.status_code == 200
            and aplicado["calibracion"]["escala_criticidad"] == "normalizada"
            and aplicado["calibracion"]["umbrales"]["muy_alto"] == 16.0,
            f"umbrales {aplicado['calibracion']['umbrales']}",
        )
        verificar(
            "El recálculo alcanza a todos los riesgos y reporta los que cambiaron",
            aplicado["recalculo"]["riesgos_revisados"] == 2
            and aplicado["recalculo"]["riesgos_con_cambios"] >= 1,
            f"{aplicado['recalculo']['riesgos_con_cambios']} de "
            f"{aplicado['recalculo']['riesgos_revisados']} cambiaron",
        )

        ahora = c.get(f"/api/riesgos/{rid}", headers=auth).json()
        verificar(
            "El riesgo severo quedó revalorado en la nueva escala",
            ahora["score_inherente"] == 16 and ahora["score_residual"] == 8,
            f"inherente {ahora['score_inherente']} ({ahora['criticidad_inherente']}), "
            f"residual {ahora['score_residual']} ({ahora['criticidad_residual']})",
        )
        verificar(
            "El riesgo leve sigue siendo bajo: el cambio de escala no lo distorsiona",
            c.get(f"/api/riesgos/{leve['id']}", headers=auth).json()["criticidad_inherente"] == "Bajo",
        )

        print("\n── El alcance de la mitigación es una decisión, no una constante ────")

        r = c.post("/api/catalogos/calibracion", headers=auth, json={"factor_mitigacion": 1.0})
        verificar(
            "Con mitigación 1, un control perfecto anula el riesgo residual",
            r.status_code == 200
            and c.get(f"/api/riesgos/{rid}", headers=auth).json()["score_residual"] == 0,
            f"residual {c.get(f'/api/riesgos/{rid}', headers=auth).json()['score_residual']}",
        )
        con_uno = c.get(f"/api/riesgos/{rid}", headers=auth).json()
        verificar(
            "Y con el residual en cero, el riesgo pasa a ser aceptable",
            con_uno["valoracion"] == "Aceptable" and con_uno["criticidad_residual"] == "Bajo",
            f"{con_uno['criticidad_residual']} · {con_uno['valoracion']}",
        )

        r = c.post("/api/catalogos/calibracion", headers=auth, json={"factor_mitigacion": 0.75})
        intermedio = c.get(f"/api/riesgos/{rid}", headers=auth).json()
        verificar(
            "Un valor intermedio produce una mitigación intermedia",
            intermedio["score_residual"] == 4,
            f"con 0.75 el residual es {intermedio['score_residual']} (16 → 4)",
        )

        print("\n── Los valores incoherentes se rechazan ─────────────────────────────")

        r = c.put("/api/catalogos/parametros/escala_criticidad", headers=auth,
                  json={"valor": "geometrica"})
        verificar(
            "Un modo de escala inexistente se rechaza",
            r.status_code == 422 and "factores" in str(r.json()["error"]),
        )

        r = c.put("/api/catalogos/parametros/factor_mitigacion", headers=auth,
                  json={"valor": "1.5"})
        verificar(
            "Un factor de mitigación fuera de [0, 1] se rechaza",
            r.status_code == 422 and "entre 0 y 1" in str(r.json()["error"]),
        )

        r = c.put("/api/catalogos/parametros/umbral_alto", headers=auth, json={"valor": "alto"})
        verificar("Un umbral no numérico se rechaza", r.status_code == 422)

        r = c.post("/api/catalogos/calibracion", headers=auth, json={})
        verificar("Aplicar sin indicar cambios se rechaza", r.status_code == 400)

        print("\n── Cambiar un umbral suelto también revalora la matriz ──────────────")

        r = c.put("/api/catalogos/parametros/umbral_muy_alto", headers=auth, json={"valor": "3"})
        cambio = r.json()
        verificar(
            "Bajar el umbral muy alto revalora la matriz en el mismo acto",
            r.status_code == 200 and "recalculo" in cambio
            and cambio["recalculo"]["riesgos_revisados"] == 2,
            f"{cambio['recalculo']['riesgos_con_cambios']} riesgo(s) cambiaron de clasificación",
        )

        r = c.put("/api/catalogos/parametros/moneda", headers=auth, json={"valor": "USD"})
        verificar(
            "Un parámetro que no afecta al cálculo no dispara el recálculo",
            r.status_code == 200 and "recalculo" not in r.json(),
        )

        print("\n── Queda constancia de quién calibró y qué cambió ───────────────────")

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "configuracion"}).json()["filas"]
        con_recalculo = [a for a in asientos if a["descripcion"] and "revaloró" in a["descripcion"]]
        verificar(
            "La pista de auditoría registra la calibración y su efecto",
            len(con_recalculo) >= 3,
            con_recalculo[0]["descripcion"][:88] + "…",
        )

        # Se devuelve la calibración a su valor de partida, para no dejar la base alterada
        c.post("/api/catalogos/calibracion", headers=auth, json={
            "escala_criticidad": "factores", "factor_mitigacion": 0.5,
            "aplicar_umbrales_sugeridos": True,
        })
        vuelto = c.get(f"/api/riesgos/{rid}", headers=auth).json()
        verificar(
            "Volver al defecto restituye exactamente la valoración original",
            vuelto["score_inherente"] == 240 and vuelto["score_residual"] == 120,
            f"{vuelto['score_inherente']} / {vuelto['score_residual']}",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de calibración pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
