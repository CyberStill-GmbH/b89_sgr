"""
Prueba del detalle y la aprobación de los perfiles del sistema.

Lo que más importa verificar no es que se pueda registrar una aprobación, sino que el sistema
**detecte el perfil que cambió después de aprobarse**. Esa es la pregunta que motiva tener el
registro: sin la instantánea de lo aprobado, un perfil al que alguien añadió una pantalla se ve
igual que uno intacto.

Uso:  PYTHONPATH=. python scripts/prueba_perfiles.py
"""
from __future__ import annotations

import io
import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.core import security
from app.main import app
from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0
CLAVE = "Trebol#Marino47x"
PDF = b"%PDF-1.7\n" + b"acta de aprobacion\n" * 20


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

        print("\n── El alcance de un perfil, pantalla por pantalla ───────────────────")

        ciso = c.post("/api/admin/roles", headers=auth, json={
            "nombre": "CISO", "descripcion": "Oficial de seguridad de la información",
            "pantallas": {"accesos": "escritura", "riesgos": "lectura", "auditoria": "lectura"},
        }).json()

        d = c.get(f"/api/perfiles/{ciso['id']}", headers=auth).json()
        verificar(
            "Se devuelven TODAS las pantallas, no solo las concedidas",
            len(d["pantallas"]) == len(security.PANTALLAS),
            "una revisión necesita comprobar que ciertas pantallas queden fuera del alcance",
        )
        verificar(
            "Con su nivel: escritura, lectura o sin acceso",
            {p["nivel"] for p in d["pantallas"]} <= {"escritura", "lectura", "ninguno"}
            and d["resumen"]["con_escritura"] >= 1
            and d["resumen"]["solo_lectura"] >= 1
            and d["resumen"]["sin_acceso"] >= 1,
            f"escritura {d['resumen']['con_escritura']} · lectura "
            f"{d['resumen']['solo_lectura']} · sin acceso {d['resumen']['sin_acceso']}",
        )
        verificar(
            "Y se informa que todavía no tiene aprobación",
            d["desvio"]["sin_aprobacion"] is True and d["aprobacion_vigente"] is None,
            d["desvio"]["lectura"][:66],
        )

        print("\n── El perfil administrativo queda fuera ────────────────────────────")

        rechazo = c.post(f"/api/perfiles/{roles['Administrador']}/aprobaciones", headers=auth,
                         json={"aprobado_por": "Comité",
                               "fecha_aprobacion": date.today().isoformat()})
        verificar(
            "No se puede aprobar el alcance de un perfil administrativo",
            rechazo.status_code == 400
            and "por construcción" in str(rechazo.json()["error"]["detalles"]),
            "aprobar «todo» no documenta nada",
        )
        panorama = c.get("/api/perfiles", headers=auth).json()
        administrativo = next(
            x for x in panorama["perfiles"] if x["nombre"] == "Administrador")
        verificar(
            "En el panorama figura como «No aplica», no como un hueco",
            administrativo["estado"] == "No aplica"
            and administrativo["administrativo"] is True,
            "de ese perfil importa quién lo tiene, y eso se ve en usuarios",
        )

        print("\n── Registrar la aprobación ─────────────────────────────────────────")

        futura = c.post(f"/api/perfiles/{ciso['id']}/aprobaciones", headers=auth, json={
            "aprobado_por": "Comité de Riesgos",
            "fecha_aprobacion": (date.today() + timedelta(days=3)).isoformat()})
        verificar("Una aprobación con fecha futura se rechaza", futura.status_code == 422)

        invertida = c.post(f"/api/perfiles/{ciso['id']}/aprobaciones", headers=auth, json={
            "aprobado_por": "Comité de Riesgos",
            "fecha_aprobacion": date.today().isoformat(),
            "fecha_ejecucion": (date.today() - timedelta(days=5)).isoformat()})
        verificar(
            "Ejecutar antes de aprobar se rechaza, explicando que es un hallazgo",
            invertida.status_code == 422
            and "hallazgo" in str(invertida.json()["error"]["detalles"]),
            "si el cambio se aplicó antes de autorizarlo, eso se documenta, no se corrige",
        )

        aprobada = c.post(f"/api/perfiles/{ciso['id']}/aprobaciones", headers=auth, json={
            "tipo": "Aprobación", "aprobado_por": "Comité de Riesgos",
            "fecha_aprobacion": date.today().isoformat(),
            "ejecutado_por": "Jefatura de TI",
            "fecha_ejecucion": date.today().isoformat(),
            "referencia": "Acta CR-2026-08"})
        verificar(
            "Con los datos completos se registra, con la instantánea de los permisos",
            aprobada.status_code == 201 and aprobada.json()["permisos_aprobados"] >= 4,
            f"{aprobada.json()['permisos_aprobados']} permisos guardados",
        )
        tras = c.get(f"/api/perfiles/{ciso['id']}", headers=auth).json()
        verificar(
            "Y el perfil pasa a conforme",
            tras["desvio"]["coincide"] is True
            and tras["aprobacion_vigente"]["aprobado_por"] == "Comité de Riesgos",
            tras["desvio"]["lectura"][:62],
        )

        print("\n── El desvío: el perfil cambió tras aprobarse ──────────────────────")

        c.patch(f"/api/admin/roles/{ciso['id']}", headers=auth, json={
            "pantallas": {"accesos": "escritura", "riesgos": "escritura",
                          "auditoria": "lectura"}})
        con_desvio = c.get(f"/api/perfiles/{ciso['id']}", headers=auth).json()
        verificar(
            "Ampliar el alcance después de aprobarlo se detecta",
            con_desvio["desvio"]["coincide"] is False
            and len(con_desvio["desvio"]["añadidos"]) >= 1,
            f"añadidos: {con_desvio['desvio']['añadidos']}",
        )
        verificar(
            "Y se explica qué hacer, sin acusar de nada",
            "Registra la modificación" in con_desvio["desvio"]["lectura"],
            "puede ser un cambio legítimo al que le falta la autorización",
        )
        pan2 = c.get("/api/perfiles", headers=auth).json()
        verificar(
            "El panorama lo cuenta aparte de los que no tienen aprobación",
            pan2["resumen"]["cambiaron_tras_aprobarse"] == 1,
            f"conformes {pan2['resumen']['conformes']} · sin aprobación "
            f"{pan2['resumen']['sin_aprobacion']} · cambiaron "
            f"{pan2['resumen']['cambiaron_tras_aprobarse']}",
        )

        modificacion = c.post(f"/api/perfiles/{ciso['id']}/aprobaciones", headers=auth, json={
            "tipo": "Modificación", "aprobado_por": "Comité de Riesgos",
            "fecha_aprobacion": date.today().isoformat(),
            "ejecutado_por": "Jefatura de TI",
            "referencia": "Acta CR-2026-09",
            "observaciones": "Se amplió a escritura en Riesgos por acuerdo del Comité."})
        vuelta = c.get(f"/api/perfiles/{ciso['id']}", headers=auth).json()
        verificar(
            "Registrar la modificación devuelve el perfil a conforme",
            modificacion.status_code == 201 and vuelta["desvio"]["coincide"] is True
            and len(vuelta["historial"]) == 2,
            f"{len(vuelta['historial'])} eventos en el historial",
        )
        verificar(
            "Y el historial conserva la instantánea de cada momento",
            len(vuelta["historial"][1]["permisos_aprobados"])
            < len(vuelta["historial"][0]["permisos_aprobados"]),
            "la aprobación inicial tenía menos permisos que la modificación",
        )

        print("\n── Segregación de funciones ────────────────────────────────────────")

        otro = c.post("/api/admin/roles", headers=auth, json={
            "nombre": "Analista de Cumplimiento",
            "pantallas": {"riesgos": "lectura"}}).json()
        misma = c.post(f"/api/perfiles/{otro['id']}/aprobaciones", headers=auth, json={
            "aprobado_por": "Juan Pérez", "fecha_aprobacion": date.today().isoformat(),
            "ejecutado_por": "juan pérez"})
        verificar(
            "Se avisa cuando la misma persona aprueba y ejecuta",
            misma.status_code == 201
            and misma.json()["misma_persona_aprueba_y_ejecuta"] is True
            and "segregación de funciones" in misma.json()["aviso"],
            "sin distinguir mayúsculas ni espacios",
        )
        pan3 = c.get("/api/perfiles", headers=auth).json()
        verificar(
            "Y el panorama lo cuenta",
            pan3["resumen"]["misma_persona_aprueba_y_ejecuta"] == 1,
        )
        asientos = c.get("/api/auditoria", headers=auth, params={"entidad": "rol"}).json()["filas"]
        verificar(
            "La auditoría lo destaca en mayúsculas",
            any("ATENCIÓN: la misma persona" in (x["descripcion"] or "") for x in asientos),
            "es el hallazgo que una revisión de accesos busca",
        )

        print("\n── La evidencia de la aprobación ───────────────────────────────────")

        sin_evidencia = c.get("/api/perfiles", headers=auth).json()["resumen"]["sin_evidencia"]
        adjunto = c.post(
            f"/api/evidencias/aprobacion_perfil/{aprobada.json()['id']}", headers=auth,
            files={"archivo": ("acta.pdf", io.BytesIO(PDF), "application/pdf")},
            data={"descripcion": "Acta CR-2026-08 del Comité de Riesgos."})
        verificar(
            "Se adjunta el acta de la aprobación",
            adjunto.status_code == 201,
            "reutiliza el módulo de evidencias con su hash y su validación",
        )
        detalle_ev = c.get(f"/api/perfiles/{ciso['id']}", headers=auth).json()
        con = [x for x in detalle_ev["historial"] if x["tiene_evidencia"]]
        verificar(
            "Y el historial informa cuál la tiene y cuál no",
            len(con) == 1 and sin_evidencia >= 1,
            f"{len(con)} de {len(detalle_ev['historial'])} eventos con evidencia",
        )

        print("\n── Carga masiva ────────────────────────────────────────────────────")

        plantilla = c.get("/api/importacion/plantilla/aprobaciones_perfil.xlsx", headers=auth)
        verificar(
            "Hay plantilla de carga masiva para las aprobaciones",
            plantilla.status_code == 200 and len(plantilla.content) > 5000,
            f"{len(plantilla.content):,} bytes",
        )
        libro_plantilla = load_workbook(io.BytesIO(plantilla.content))
        verificar(
            "Con la hoja de valores admitidos, que lista los perfiles existentes",
            "Valores admitidos" in libro_plantilla.sheetnames,
            ", ".join(libro_plantilla.sheetnames),
        )

        print("\n── El reporte ──────────────────────────────────────────────────────")

        rep = c.get("/api/perfiles/reporte.xlsx", headers=auth)
        verificar(
            "Se exporta el reporte de perfiles",
            rep.status_code == 200 and len(rep.content) > 5000,
            f"{len(rep.content):,} bytes",
        )
        libro = load_workbook(io.BytesIO(rep.content))
        verificar(
            "Con la hoja de alcance y la de aprobaciones",
            libro.sheetnames == ["Alcance", "Aprobaciones"],
            ", ".join(libro.sheetnames),
        )
        alcance = libro["Alcance"]
        verificar(
            "La hoja de alcance cruza perfiles con pantallas y deja los paneles fijos",
            alcance.freeze_panes and alcance.freeze_panes.startswith("B")
            and alcance.max_column >= 3,
            f"{alcance.max_row} filas × {alcance.max_column} columnas · "
            f"panes {alcance.freeze_panes}",
        )
        aprob = libro["Aprobaciones"]
        titulos = [aprob.cell(row=8, column=i).value for i in range(1, aprob.max_column + 1)]
        verificar(
            "Y la de aprobaciones trae quién aprobó, quién ejecutó y si son la misma persona",
            {"Aprobado por", "Ejecutado por", "Aprueba = ejecuta", "Evidencia"} <= set(titulos),
            ", ".join(str(x) for x in titulos[:6]),
        )

        print("\n── Quién lo ve ─────────────────────────────────────────────────────")

        c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "auditor.perfiles", "nombre": "Auditoría", "clave": CLAVE,
            "roles": [roles["Auditoría Interna"]], "debe_cambiar_clave": False})
        auditor = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "auditor.perfiles", "clave": CLAVE}).json()["token"]}
        verificar(
            "Auditoría puede revisar el alcance de los perfiles",
            c.get("/api/perfiles", headers=auditor).status_code == 200,
            "es exactamente para lo que sirve este registro",
        )
        verificar(
            "Pero no puede registrar aprobaciones",
            c.post(f"/api/perfiles/{otro['id']}/aprobaciones", headers=auditor, json={
                "aprobado_por": "X",
                "fecha_aprobacion": date.today().isoformat()}).status_code == 403,
            "revisar y autorizar son funciones distintas",
        )

        c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "consulta.perfiles", "nombre": "Consulta", "clave": CLAVE,
            "roles": [roles["Consulta"]], "debe_cambiar_clave": False})
        lector = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "consulta.perfiles", "clave": CLAVE}).json()["token"]}
        verificar(
            "Un perfil de consulta no ve el detalle de los perfiles",
            c.get("/api/perfiles", headers=lector).status_code == 403,
            "dice dónde están los privilegios del sistema",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de perfiles pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
