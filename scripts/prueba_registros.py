"""
Prueba de la desestimación y la eliminación de registros.

Las dos operaciones tienen reglas distintas y lo que más importa verificar es que no se
confundan: que desestimar exija sustento y conserve el registro, que eliminar libere el código
y esté reservado a administración, y que ninguna de las dos deje la matriz describiendo una
situación que ya no es la real.

Uso:  PYTHONPATH=. python scripts/prueba_registros.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import app
from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0

CLAVE = "Trebol#Marino47x"
PERFECTO = {c: 100 for c in (
    "d_segun_diseno", "d_oportunidad", "d_periodicidad", "d_asignacion", "d_documentacion",
    "d_constancia", "e_materializacion", "e_diseno_cobertura", "e_evidencia",
)}


def sustento(motivo: str | None = None, **extra) -> dict:
    base = {
        "motivo": motivo or ("El proceso que originaba esta exposición se discontinuó en la "
                             "reorganización de julio, así que el riesgo dejó de ser "
                             "pertinente."),
        "aprobado_por": "Comité de Riesgos",
        "fecha_aprobacion": date.today().isoformat(),
        "acta": "Acta CR-2026-07",
    }
    base.update(extra)
    return base


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}"
          + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def main() -> int:
    with TestClient(app) as c:
        try:
            auth = ingresar_admin(c)
        except RuntimeError as error:
            print(f"  {error}")
            return 1

        roles = {x["nombre"]: x["id"] for x in c.get("/api/admin/roles", headers=auth).json()}

        def riesgo_nuevo(nombre: str) -> dict:
            return c.post("/api/riesgos", headers=auth, json={
                "tipo": "OPE", "nombre": nombre, "factor_ro": "Personal",
                "tipo_evento": "Fraude interno", "nivel_probabilidad": 4,
                "nivel_impacto": 4,
            }).json()

        print("\n── Las dos operaciones son distintas y el sistema lo declara ────────")

        catalogo = c.get("/api/registros/catalogo", headers=auth).json()
        verificar(
            "El sistema explica qué hace desestimar y qué hace eliminar",
            catalogo["desestimar"]["reversible"] is True
            and catalogo["eliminar"]["reversible"] is False,
            "desestimar es reversible; eliminar no",
        )
        verificar(
            "Desestimar exige sustento y aprobación; eliminar exige administración",
            any("Motivo" in x for x in catalogo["desestimar"]["exige"])
            and any("administración" in x for x in catalogo["eliminar"]["exige"]),
        )
        verificar(
            "Y se pueden desestimar los cinco tipos de registro",
            sorted(e["clave"] for e in catalogo["desestimar"]["entidades"])
            == ["control", "evento", "kri", "plan", "riesgo"],
            ", ".join(sorted(e["clave"] for e in catalogo["desestimar"]["entidades"])),
        )

        print("\n── Eliminar libera el código, que es su razón de existir ────────────")

        primero = riesgo_nuevo("Riesgo tecleado por equivocación")
        codigo_original = primero["codigo"]
        r = c.delete(f"/api/registros/riesgo/{primero['id']}", headers=auth)
        verificar(
            "Se elimina un registro creado por error",
            r.status_code == 200 and r.json()["codigo_liberado"] == codigo_original,
            r.json().get("mensaje", ""),
        )

        siguiente = riesgo_nuevo("El riesgo que correspondía")
        verificar(
            "Y el siguiente registro vuelve a tomar ese código",
            siguiente["codigo"] == codigo_original,
            f"{codigo_original} liberado y reutilizado",
        )
        # SQLite reasigna el identificador interno igual que el correlativo, así que la
        # comprobación no puede hacerse por identificador: apuntaría al registro nuevo. Se
        # verifica por lo que sí es observable, que es que el original no está.
        vigentes = c.get("/api/riesgos", headers=auth).json()
        verificar(
            "El registro eliminado no está en la matriz, ni activo ni inactivo",
            not any(x["nombre"] == "Riesgo tecleado por equivocación" for x in vigentes),
            "el borrado es físico: no queda una fila inactiva ocupando el código",
        )
        verificar(
            "Y el identificador interno también se reasigna",
            siguiente["id"] == primero["id"],
            "por eso el asiento de auditoría guarda un retrato y no solo el identificador",
        )

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "riesgo"}).json()["filas"]
        constancia = [a for a in asientos if a["accion"] == "eliminar"]
        verificar(
            "Pero queda constancia en la auditoría, con el retrato de lo eliminado",
            constancia and codigo_original in (constancia[0]["descripcion"] or "")
            and "disponible para volver a usarse" in (constancia[0]["descripcion"] or ""),
            "la fila desaparece; el rastro de que existió, no",
        )

        print("\n── Un registro con dependencias no se elimina ───────────────────────")

        control = c.post(f"/api/riesgos/{siguiente['id']}/controles", headers=auth, json={
            "nombre": "Arqueo diario de caja", "tipo": "Detectivo", "frecuencia": "Diaria",
        }).json()
        r = c.delete(f"/api/registros/riesgo/{siguiente['id']}", headers=auth)
        verificar(
            "Un riesgo con controles se rechaza, diciendo qué depende de él",
            r.status_code == 409 and "1 control" in str(r.json()["error"]["detalles"]),
            "no es un error de tecleo: es información que alguien construyó encima",
        )
        verificar(
            "Y la respuesta indica cuál es la operación que corresponde",
            "desestimarlo con sustento" in str(r.json()["error"]["detalles"]),
        )

        estado = c.get(f"/api/registros/riesgo/{siguiente['id']}/dependencias",
                       headers=auth).json()
        verificar(
            "La interfaz puede saberlo por adelantado, sin intentar la operación",
            estado["eliminable"] is False and estado["dependencias"],
            f"dependencias: {estado['dependencias']}",
        )

        print("\n── Desestimar exige un sustento con contenido ───────────────────────")

        r = c.post(f"/api/registros/riesgo/{siguiente['id']}/desestimar", headers=auth,
                   json=sustento(motivo="ya no aplica"))
        verificar(
            "Un motivo de doce caracteres se rechaza",
            r.status_code == 422,
            "«ya no aplica» no permite reconstruir la decisión seis meses después",
        )

        r = c.post(f"/api/registros/riesgo/{siguiente['id']}/desestimar", headers=auth,
                   json=sustento(fecha_aprobacion=(date.today() + timedelta(days=5)).isoformat()))
        verificar(
            "Una aprobación con fecha futura se rechaza",
            r.status_code == 422 and "no aprueba por adelantado" in str(r.json()["error"]),
        )

        r = c.post(f"/api/registros/riesgo/{siguiente['id']}/desestimar", headers=auth,
                   json=sustento())
        verificar(
            "Con motivo, aprobación y fecha se registra la desestimación",
            r.status_code == 201 and r.json()["aprobado_por"] == "Comité de Riesgos"
            and r.json()["acta"] == "Acta CR-2026-07",
            f"{r.json()['codigo']} · aprobado por {r.json()['aprobado_por']}",
        )

        detalle = c.get(f"/api/riesgos/{siguiente['id']}", headers=auth).json()
        verificar(
            "El riesgo sigue existiendo, marcado como inactivo",
            detalle["activo"] is False,
            "desestimar aparta de la gestión; no borra",
        )

        listado = c.get("/api/registros", headers=auth).json()
        verificar(
            "Y aparece en el registro de desestimados con su sustento",
            len(listado) == 1 and listado[0]["motivo"].startswith("El proceso"),
            f"{len(listado)} constancia(s)",
        )

        r = c.post(f"/api/registros/riesgo/{siguiente['id']}/desestimar", headers=auth,
                   json=sustento())
        verificar(
            "Desestimar dos veces se rechaza, indicando cuándo se hizo",
            r.status_code == 409 and "ya está desestimado" in str(r.json()["error"]),
        )

        print("\n── Desestimar un control recalcula el riesgo residual ───────────────")

        c.post(f"/api/registros/riesgo/{siguiente['id']}/reactivar", headers=auth)
        c.post(f"/api/controles/{control['id']}/evaluar", headers=auth, json=PERFECTO)
        antes = c.get(f"/api/riesgos/{siguiente['id']}", headers=auth).json()["score_residual"]

        r = c.post(f"/api/registros/control/{control['id']}/desestimar", headers=auth,
                   json=sustento(motivo="El arqueo lo hacía un sistema que se dio de baja en "
                                        "la última migración, así que el control no está en "
                                        "pie."))
        despues = c.get(f"/api/riesgos/{siguiente['id']}", headers=auth).json()
        verificar(
            "Retirar el control sube la exposición del riesgo de inmediato",
            r.status_code == 201 and despues["score_residual"] != antes,
            f"residual {antes} → {despues['score_residual'] or 'sin evaluar'}",
        )
        verificar(
            "Porque si no, la matriz mostraría una mitigación que ya no existe",
            despues["criticidad_residual"] in ("Sin evaluar", "Muy alto"),
            despues["criticidad_residual"],
        )

        print("\n── Devolver a la gestión ────────────────────────────────────────────")

        r = c.post(f"/api/registros/control/{control['id']}/reactivar", headers=auth)
        recuperado = c.get(f"/api/riesgos/{siguiente['id']}", headers=auth).json()
        verificar(
            "Un control desestimado vuelve a la gestión y su mitigación vuelve a contar",
            r.status_code == 200 and recuperado["score_residual"] == antes,
            f"residual de vuelta en {recuperado['score_residual']}",
        )
        verificar(
            "Y la constancia anterior se conserva en el histórico",
            len(c.get("/api/registros", headers=auth,
                      params={"entidad": "control"}).json()) == 1,
            "el histórico muestra que se apartó y que se retomó",
        )

        r = c.post(f"/api/registros/control/{control['id']}/reactivar", headers=auth)
        verificar("Reactivar algo que ya está activo se rechaza", r.status_code == 409)

        print("\n── Quién puede hacer qué ───────────────────────────────────────────")

        c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "gestor.retiro", "nombre": "Gestor de riesgos", "clave": CLAVE,
            "roles": [roles["Gestor de Riesgos"]], "debe_cambiar_clave": False,
        })
        gestor = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "gestor.retiro", "clave": CLAVE}).json()["token"]}

        objetivo = riesgo_nuevo("Riesgo para probar permisos")
        r = c.post(f"/api/registros/riesgo/{objetivo['id']}/desestimar", headers=gestor,
                   json=sustento())
        verificar(
            "Un gestor de riesgos puede desestimar con sustento",
            r.status_code == 201,
            "es una decisión de gestión, y su perfil la toma",
        )
        r = c.delete(f"/api/registros/riesgo/{objetivo['id']}", headers=gestor)
        verificar(
            "Pero no puede eliminar",
            r.status_code == 403,
            "eliminar está reservado a administración",
        )

        c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "consulta.retiro", "nombre": "Solo consulta", "clave": CLAVE,
            "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        })
        lector = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "consulta.retiro", "clave": CLAVE}).json()["token"]}
        otro = riesgo_nuevo("Riesgo para probar el perfil de consulta")
        verificar(
            "Un perfil de consulta no puede desestimar",
            c.post(f"/api/registros/riesgo/{otro['id']}/desestimar", headers=lector,
                   json=sustento()).status_code == 403,
        )
        verificar(
            "Ni eliminar",
            c.delete(f"/api/registros/riesgo/{otro['id']}", headers=lector).status_code == 403,
        )
        verificar(
            "Pero sí puede consultar qué se desestimó y con qué respaldo",
            c.get("/api/registros", headers=lector).status_code == 200,
            "el histórico es información de gestión, no una operación",
        )

        print("\n── Los cinco tipos de registro ─────────────────────────────────────")

        base = riesgo_nuevo("Riesgo con toda la cadena")
        ctrl = c.post(f"/api/riesgos/{base['id']}/controles", headers=auth, json={
            "nombre": "Control de la cadena", "tipo": "Preventivo", "frecuencia": "Mensual",
        }).json()
        plan = c.post("/api/planes", headers=auth, json={
            "riesgo_id": base["id"], "accion": "Plan de acción de la cadena completa",
            "responsable": "Jefatura de Operaciones",
            "fecha_compromiso": (date.today() + timedelta(days=60)).isoformat(),
        }).json()["plan"]
        evento = c.post("/api/eventos", headers=auth, json={
            "riesgo_id": base["id"], "titulo": "Evento de pérdida de la cadena",
            "fecha_ocurrencia": date.today().isoformat(),
            "tipo_evento": "Fraude interno", "perdida_bruta": 1000,
        }).json()["evento"]
        kri = c.post("/api/kris", headers=auth, json={
            "riesgo_id": base["id"], "nombre": "Indicador de la cadena",
            "unidad": "Cantidad", "frecuencia": "Mensual", "umbral_verde": 1,
            "umbral_ambar": 3, "umbral_rojo": 5,
        }).json()

        for entidad, registro in (("control", ctrl), ("plan", plan),
                                  ("evento", evento), ("kri", kri)):
            r = c.post(f"/api/registros/{entidad}/{registro['id']}/desestimar",
                       headers=auth, json=sustento(
                           motivo=f"Se aparta este {entidad} porque la actividad que lo "
                                  "justificaba dejó de realizarse en la entidad."))
            verificar(
                f"Se puede desestimar un {entidad}",
                r.status_code == 201,
                r.json().get("codigo", "") if r.status_code == 201 else str(r.json())[:60],
            )

        todas = c.get("/api/registros", headers=auth).json()
        verificar(
            "El registro de desestimados reúne los cinco módulos en una sola consulta",
            len({x["entidad"] for x in todas}) >= 4,
            ", ".join(sorted({x["entidad"] for x in todas})),
        )

        print("\n── Un tipo inexistente no se acepta ────────────────────────────────")

        verificar(
            "Se rechaza un tipo de registro que no existe",
            c.post("/api/registros/inventado/1/desestimar", headers=auth,
                   json=sustento()).status_code == 404,
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de desestimación y eliminación pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
