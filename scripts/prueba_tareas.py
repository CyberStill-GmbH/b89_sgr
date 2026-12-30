"""
Prueba del módulo de tareas.

Lo que se verifica son las cuatro reglas que sostienen el diseño, no que los campos se guarden:

  1. Un padre y sólo uno: o plan, o proyecto.
  2. El plan con tareas DERIVA su avance de ellas y deja de admitir reporte manual.
  3. La evidencia se exige tarea por tarea, y sólo al darla por hecha.
  4. Cerrar el plan exige las tareas resueltas.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import io  # noqa: E402
from datetime import date, timedelta  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from _sesion import ingresar_admin  # noqa: E402
from app.main import app  # noqa: E402

# Las fechas se calculan desde HOY y no se escriben a mano.
#
# Una fecha fija en una prueba es una bomba de relojería: funciona hasta el día en que queda
# atrás, y entonces la suite falla sin que nadie haya tocado el sistema. Pasó con esta misma
# prueba, que llevaba «2026-09-30» y empezó a fallar sola el 1 de octubre.
def _en_dias(dias: int) -> str:
    from datetime import date, timedelta

    return (date.today() + timedelta(days=dias)).isoformat()


fallos: list[str] = []
cuenta = 0


def verificar(titulo: str, condicion: bool, detalle: str = "") -> None:
    global cuenta
    cuenta += 1
    print(f"  {'✓' if condicion else '✗'} {cuenta:2}. {titulo}"
          + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(titulo)


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        rid = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Acceso sin segundo factor a la consola de pagos",
            "causa": "La consola admite sólo contraseña",
            "consecuencia": "Suplantación de un operador",
            "probabilidad": 4, "impacto": 4,
            "factor_ro": "Tecnología de información", "tipo_evento": "Fraude externo",
        }).json()["id"]
        pry = c.post("/api/proyectos", headers=auth, json={
            "nombre": "Despliegue de MFA en consolas críticas", "estado": "En ejecución",
        }).json()
        plan = c.post("/api/planes", headers=auth, json={
            "accion": "Habilitar el segundo factor en la consola de operadores",
            "riesgo_id": rid, "proyecto_id": pry["id"],
            "fecha_compromiso": _en_dias(60),
        }).json()["plan"]

        print("\n── Un padre, y sólo uno ────────────────────────────────────────────")

        r = c.post("/api/tareas", headers=auth, json={
            "titulo": "Una tarea sin dueño", })
        verificar("Una tarea sin plan ni proyecto se rechaza", r.status_code == 422)

        r = c.post("/api/tareas", headers=auth, json={
            "titulo": "Una tarea con dos padres",
            "plan_id": plan["id"], "proyecto_id": pry["id"]})
        verificar("Una tarea con los dos se rechaza", r.status_code == 422,
                  "su avance contaría dos veces: dentro del plan y suelta en la cartera")

        print("\n── El avance del plan sale de sus tareas ───────────────────────────")

        ids = []
        for titulo, evidencia in [
            ("Levantar el inventario de consolas", False),
            ("Configurar el proveedor de MFA", True),
            ("Capacitar a los operadores", False),
        ]:
            r = c.post("/api/tareas", headers=auth, json={
                "titulo": titulo, "plan_id": plan["id"],
                "requiere_evidencia": evidencia})
            ids.append(r.json()["id"])
        verificar("Las tareas se registran bajo el plan", len(ids) == 3)

        def avance() -> float:
            return c.get(f"/api/planes/{plan['id']}", headers=auth).json()["avance"]

        verificar("Con tareas pendientes, el plan está en cero", avance() == 0.0,
                  "nadie tecleó ese número")

        c.patch(f"/api/tareas/{ids[0]}", headers=auth, json={"estado": "Hecha"})
        verificar("Marcar una de tres lleva el plan a 33,3 %", avance() == 33.3,
                  "una tarea vale 0 o 100: un porcentaje por tarea sería una opinión")

        r = c.post(f"/api/planes/{plan['id']}/avance", headers=auth, json={"avance": 90})
        verificar("Con tareas, el reporte manual se bloquea", r.status_code == 409,
                  "dos fuentes para la misma cifra la harían contradecirse consigo misma")

        c.patch(f"/api/tareas/{ids[2]}", headers=auth, json={"estado": "Cancelada"})
        verificar("Cancelar una tarea no baja el avance", avance() == 50.0,
                  "si contara como no hecha, cancelar lo que sobra castigaría al plan")

        print("\n── La evidencia se exige tarea por tarea ───────────────────────────")

        r = c.patch(f"/api/tareas/{ids[1]}", headers=auth, json={"estado": "Hecha"})
        verificar("La tarea que exige evidencia no se da por hecha sin respaldo",
                  r.status_code == 422,
                  "se comprueba al cerrar, no al crear: el respaldo se produce al trabajar")

        r = c.post(
            f"/api/evidencias/tarea/{ids[1]}", headers=auth,
            files={"archivo": ("acta.txt", io.BytesIO(b"Acta de configuracion"), "text/plain")},
        )
        verificar("La evidencia se puede adjuntar a una tarea", r.status_code in (200, 201),
                  f"HTTP {r.status_code}")

        r = c.patch(f"/api/tareas/{ids[1]}", headers=auth, json={"estado": "Hecha"})
        verificar("Con el respaldo cargado, ya se puede marcar", r.status_code == 200)
        verificar("Y el plan llega al 100 %", avance() == 100.0)

        print("\n── Cerrar el plan exige las tareas resueltas ───────────────────────")

        c.post("/api/tareas", headers=auth, json={
            "titulo": "Una tarea que quedó pendiente", "plan_id": plan["id"]})
        r = c.post(f"/api/planes/{plan['id']}/cerrar", headers=auth, json={
            "validado_por": "Franco Clavo",
            "conclusion": "Verificado en producción con evidencia de la consola."})
        verificar("Con una tarea sin resolver, el plan no cierra",
                  r.status_code == 409,
                  "cerrarlo la dejaría viva y fuera de la vista de cualquiera")

        print("\n── Tareas sueltas del proyecto ─────────────────────────────────────")

        r = c.post("/api/tareas", headers=auth, json={
            "titulo": "Coordinar la ventana de mantenimiento", "proyecto_id": pry["id"]})
        verificar("Un proyecto admite tareas sin pasar por un plan",
                  r.status_code == 201,
                  "trabajo real de la iniciativa que no es un compromiso ante nadie")

        d = c.get(f"/api/proyectos/{pry['id']}", headers=auth).json()
        res = c.get("/api/proyectos/resumen", headers=auth).json()
        verificar("El avance de COMPROMISOS va separado del general",
                  res["avance_compromisos"] is not None
                  and res["avance_compromisos"] != res["avance_promedio"],
                  f"compromisos {res['avance_compromisos']} % · general "
                  f"{res['avance_promedio']} %",)
        verificar("El resumen cuenta las tareas pendientes para el tablero",
                  res["tareas_pendientes"] >= 2,
                  f"{res['tareas_pendientes']} pendientes")
        verificar("El proyecto no mezcla sus planes con sus tareas sueltas",
                  d["avance"] != d.get("avance_compromisos", d["avance"])
                  or len(d["planes"]) > 0)



        print("\n── Tareas repetitivas: definición y ocurrencias ────────────────────")

        yo = c.get("/api/auth/yo", headers=auth).json()
        plan2 = c.post("/api/planes", headers=auth, json={
            "accion": "Endurecer el acceso a la consola de pagos",
            "riesgo_id": rid, "fecha_compromiso": _en_dias(120),
        }).json()["plan"]

        desde = (date.today().replace(day=1) - timedelta(days=95)).replace(day=1)
        d = c.post("/api/tareas/periodicas", headers=auth, json={
            "titulo": "Revisar los accesos de la consola", "plan_id": plan2["id"],
            "frecuencia": "Mensual", "desde": desde.isoformat(),
            "responsable_id": yo["id"], "requiere_evidencia": True, "dias_de_plazo": 10,
        })
        verificar("Una tarea repetitiva se define una sola vez", d.status_code == 201,
                  f"{d.json()['frecuencia']} desde {d.json()['desde']}")

        ocurrencias = c.get("/api/tareas", headers=auth,
                            params={"plan_id": plan2["id"]}).json()
        periodos = [t["periodo"] for t in ocurrencias]
        verificar(
            "Se generan las ocurrencias de los periodos ya abiertos, no las futuras",
            len(periodos) == len(set(periodos)) and len(periodos) >= 3,
            " · ".join(periodos),
        )
        verificar(
            "Cada ocurrencia nace con el plazo de SU periodo, no con plazo nuevo",
            all(t["fecha_limite"][:7] == t["periodo"] for t in ocurrencias),
            "una ocurrencia atrasada tiene que nacer ya vencida",
        )

        # Generar otra vez no duplica: es lo que permite llamarlo desde el vigilante y desde
        # la pantalla sin coordinar quién lo hace.
        antes = len(ocurrencias)
        c.post("/api/tareas/periodicas/generar", headers=auth)
        verificar(
            "Volver a generar no duplica ninguna ocurrencia",
            len(c.get("/api/tareas", headers=auth,
                      params={"plan_id": plan2["id"]}).json()) == antes,
        )

        vigente = next(
            t for t in ocurrencias
            if t["periodo"] == f"{date.today():%Y-%m}"
        )
        c.post(f"/api/evidencias/tarea/{vigente['id']}", headers=auth,
               files={"archivo": ("acta.txt", io.BytesIO(b"Acta de revision"), "text/plain")})
        c.patch(f"/api/tareas/{vigente['id']}", headers=auth, json={"estado": "Hecha"})

        estados = {
            t["periodo"]: t["estado"]
            for t in c.get("/api/tareas", headers=auth,
                           params={"plan_id": plan2["id"]}).json()
        }
        verificar(
            "Marcar la de este mes NO marca las de los meses anteriores",
            estados[f"{date.today():%Y-%m}"] == "Hecha"
            and all(v == "Pendiente" for k, v in estados.items()
                    if k != f"{date.today():%Y-%m}"),
            " · ".join(f"{k}: {v}" for k, v in sorted(estados.items())),
        )
        verificar(
            "El avance del plan cuenta SÓLO el periodo vigente",
            c.get(f"/api/planes/{plan2['id']}", headers=auth).json()["avance"] == 100.0,
            "si contaran todas, una tarea mensual a tres años dejaría el plan cerca de cero",
        )

        periodica = c.get("/api/tareas/periodicas", headers=auth,
                          params={"plan_id": plan2["id"]}).json()[0]
        verificar(
            "Los ciclos incumplidos siguen contando en el cumplimiento",
            periodica["ciclos_hechos"] == 1
            and periodica["ciclos_abiertos"] == len(estados),
            f"{periodica['ciclos_hechos']} de {periodica['ciclos_abiertos']} ciclos  ·  "
            "el avance no los castiga, pero el historial no los esconde",
        )

        print("\n── El módulo: tareas fuera de su padre ─────────────────────────────")

        mia = c.post("/api/tareas", headers=auth, json={
            "titulo": "Revisar la configuración del proveedor",
            "proyecto_id": pry["id"], "responsable_id": yo["id"],
            "fecha_limite": _en_dias(15),
        }).json()
        verificar(
            "El responsable se toma de la cuenta, como en el resto del sistema",
            mia["responsable_nombre"] == yo["nombre"] and mia["responsable_id"] == yo["id"],
            "escrito a mano quedaba fuera del vínculo, y la persona no veía su tarea",
        )
        verificar(
            "La tarea dice de dónde cuelga sin entrar a su padre",
            mia["padre_codigo"] == pry["codigo"] and mia["padre_tipo"] == "Proyecto",
            "el identificador numérico no le dice nada a nadie",
        )

        todas = c.get("/api/tareas", headers=auth).json()
        verificar(
            "El listado general no exige plan ni proyecto",
            len(todas) >= 4,
            f"{len(todas)} tareas de todos los padres",
        )
        # Del plan que SÍ está en la cartera: el otro plan de la prueba no pertenece a
        # ningún proyecto, y ahí no hay proyecto que resolver.
        de_plan = next(t for t in todas if t["plan_id"] == plan["id"])
        verificar(
            "Una tarea de un plan resuelve también su proyecto",
            de_plan["proyecto_codigo"] == pry["codigo"],
            "sin esto no se puede agrupar la ejecución de una iniciativa",
        )

        mias = c.get("/api/tareas", headers=auth, params={"mias": True}).json()
        verificar("Se puede filtrar por lo que uno tiene a su cargo",
                  all(t["responsable_id"] == yo["id"] for t in mias) and len(mias) >= 1)

        vencidas = c.get("/api/tareas", headers=auth,
                         params={"solo_vencidas": True}).json()
        verificar("Y por lo que pasó su fecha límite",
                  all(t["vencida"] for t in vencidas), f"{len(vencidas)} vencidas")

        res = c.get("/api/tareas/resumen", headers=auth).json()
        verificar("El resumen alimenta las cifras de la pantalla",
                  res["abiertas"] >= 1 and res["mias"] >= 1,
                  f"{res['abiertas']} abiertas · {res['mias']} a mi cargo · "
                  f"{res['sin_responsable']} sin responsable")

        pendientes = c.get("/api/mis-pendientes", headers=auth).json()
        verificar(
            "La tarea asignada aparece en «Mis pendientes»",
            any(g["entidad"] == "tarea" for g in pendientes["grupos"]),
            "quien sólo ejecuta tareas ya no tiene que recorrer proyectos ajenos",
        )

        print("\n── Permisos propios, no heredados del plan ─────────────────────────")
        from app.core import security as _seg
        claves = {p["clave"] for p in _seg.PANTALLAS}
        verificar("Las tareas son una pantalla propia en la matriz de accesos",
                  "tareas" in claves,
                  "quien ejecuta no necesita permiso sobre el plan ni la matriz")

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} de {cuenta} verificaciones fallaron:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {cuenta} verificaciones de tareas pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
