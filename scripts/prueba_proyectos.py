"""
Prueba del módulo de proyectos.

Lo que se verifica acá no es que los campos se guarden —eso lo hace cualquier CRUD— sino las
tres reglas que sostienen el módulo:

  1. El proyecto NO reemplaza el vínculo del plan. Un plan puede pertenecer a un proyecto y
     seguir colgando del control cuya debilidad corrige.
  2. El avance se DERIVA de los planes y no se puede declarar.
  3. Entrar y salir de un estado terminal exige un motivo escrito, y la reapertura se cuenta.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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
    marca = "✓" if condicion else "✗"
    print(f"  {marca} {cuenta:2}. {titulo}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(titulo)


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        print("\n── El proyecto no reemplaza el vínculo del plan ─────────────────────")

        riesgo = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Acceso sin segundo factor a la consola de pagos",
            "causa": "La consola admite sólo contraseña",
            "consecuencia": "Suplantación de un operador",
            "probabilidad": 4, "impacto": 4,
            "factor_ro": "Tecnología de información", "tipo_evento": "Fraude externo",
        }).json()
        rid = riesgo["id"]

        r = c.post("/api/proyectos", headers=auth, json={
            "nombre": "Despliegue de MFA en consolas críticas",
            "objetivo": "Eliminar el acceso con sola contraseña a los sistemas de pago",
            "estado": "En ejecución", "prioridad": "Alta",
            "fecha_inicio": _en_dias(-30), "fecha_fin_prevista": _en_dias(75),
            "riesgos": [rid],
        })
        proyecto = r.json()
        pid = proyecto["id"]
        verificar("Un proyecto se registra con su código correlativo",
                  r.status_code == 201 and proyecto["codigo"].startswith("PRY-"),
                  proyecto.get("codigo"))
        verificar("Declara qué riesgos trata, que es lo que lo justifica en el SGR",
                  [x["id"] for x in proyecto["riesgos"]] == [rid],
                  "sin esto no se puede responder qué queda sin tratar si se cancela")

        plan = c.post("/api/planes", headers=auth, json={
            "accion": "Habilitar el segundo factor en la consola de operadores",
            "riesgo_id": rid, "proyecto_id": pid, "fecha_compromiso": _en_dias(60),
        }).json()["plan"]
        verificar("Un plan pertenece al proyecto Y conserva lo que trata",
                  plan["proyecto_id"] == pid and plan["riesgo_id"] == rid,
                  "son ejes independientes: uno no reemplaza al otro")

        libre = c.post("/api/planes", headers=auth, json={
            "accion": "Capacitar a los operadores en el nuevo flujo de acceso",
            "proyecto_id": pid, "fecha_compromiso": _en_dias(61),
        }).json()["plan"]
        verificar("Sin vínculo con la matriz, el proyecto completa el origen solo",
                  proyecto["codigo"] in (libre["origen"] or ""),
                  "escribirlo a mano admitiría doce redacciones del mismo proyecto")

        r = c.post("/api/planes", headers=auth, json={
            "accion": "Una acción sin vínculo, sin proyecto y sin origen declarado",
            "fecha_compromiso": _en_dias(61),
        })
        verificar("Un plan sin vínculo, sin proyecto y sin origen se sigue rechazando",
                  r.status_code == 422,
                  "el proyecto añade una salida, no elimina la exigencia")

        print("\n── El avance se deriva, no se declara ──────────────────────────────")

        c.post(f"/api/planes/{plan['id']}/avance", headers=auth,
               json={"avance": 60, "comentario": "Piloto en producción"})
        d = c.get(f"/api/proyectos/{pid}", headers=auth).json()
        verificar("El avance del proyecto sale de sus planes",
                  d["avance"] == 30.0, f"(60 + 0) / 2 = {d['avance']}")

        r = c.patch(f"/api/proyectos/{pid}", headers=auth, json={"avance": 95})
        verificar("No existe forma de teclear el avance",
                  r.status_code == 422,
                  "un proyecto al 95 % con sus planes al 30 % no se sustenta")

        print("\n── Entrar y salir de un estado terminal ────────────────────────────")

        r = c.patch(f"/api/proyectos/{pid}", headers=auth, json={"estado": "En pausa"})
        verificar("Entre columnas intermedias se mueve sin pedir nada",
                  r.status_code == 200 and r.json()["estado"] == "En pausa",
                  "es lo que hace útil el arrastre")

        r = c.patch(f"/api/proyectos/{pid}", headers=auth, json={"estado": "Cerrado"})
        verificar("Cerrar sin motivo se rechaza", r.status_code == 422)

        r = c.patch(f"/api/proyectos/{pid}", headers=auth,
                    json={"estado": "Cerrado", "conclusion": "ok"})
        verificar("Un motivo de una palabra no es un motivo", r.status_code == 422,
                  "«ok» pasa cualquier «campo obligatorio» y no responde nada")

        MOTIVO = "Se desplegó el segundo factor en las cuatro consolas y se verificó el piloto."
        r = c.patch(f"/api/proyectos/{pid}", headers=auth,
                    json={"estado": "Cerrado", "conclusion": MOTIVO})
        verificar("Con planes abiertos no se puede cerrar", r.status_code == 422,
                  "los dejaría vivos pero fuera de la vista de la cartera")

        # Un plan se cierra por su ruta formal, que exige 100 % de avance y una conclusión
        # validada. No hay atajo, y eso es lo que hace que la cartera cerrada signifique algo.
        for x in (plan, libre):
            c.post(f"/api/planes/{x['id']}/avance", headers=auth, json={"avance": 100})
            c.post(f"/api/planes/{x['id']}/cerrar", headers=auth, json={
                "validado_por": "Franco Clavo",
                "conclusion": "Verificado en producción con evidencia de la consola.",
            })

        r = c.patch(f"/api/proyectos/{pid}", headers=auth,
                    json={"estado": "Cerrado", "conclusion": MOTIVO})
        cerrado = r.json()
        verificar("Con la cartera cerrada y un motivo, se cierra",
                  r.status_code == 200 and cerrado["estado"] == "Cerrado")
        verificar("La fecha de cierre la pone el sistema",
                  bool(cerrado["fecha_cierre_real"]), cerrado.get("fecha_cierre_real"))
        verificar("El motivo queda en la ficha, no sólo en la auditoría",
                  cerrado["conclusion"] == MOTIVO)

        r = c.patch(f"/api/proyectos/{pid}", headers=auth, json={"estado": "En ejecución"})
        verificar("Sacarlo de «Cerrado» sin motivo se rechaza", r.status_code == 422,
                  "reabrir dice que el cierre anterior fue incorrecto")

        REAPERTURA = "Auditoría detectó que la consola de conciliación quedó fuera del alcance."
        r = c.patch(f"/api/proyectos/{pid}", headers=auth,
                    json={"estado": "En ejecución", "motivo_reapertura": REAPERTURA})
        reabierto = r.json()
        verificar("Con motivo se reabre", r.status_code == 200)
        verificar("La reapertura se cuenta en la ficha",
                  reabierto["reaperturas"] == 1,
                  "un proyecto que se cierra y se reabre varias veces no se cerró nunca")
        verificar("Y la fecha de cierre se limpia",
                  reabierto["fecha_cierre_real"] is None)

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "proyecto"}).json()["filas"]
        verificar("El motivo de la reapertura queda en la pista de auditoría",
                  any(REAPERTURA in (a["descripcion"] or "") for a in asientos))
        verificar("Y el del cierre también",
                  any(MOTIVO in (a["descripcion"] or "") for a in asientos))

        print("\n── Cancelar no exige la cartera cerrada ────────────────────────────")

        otro = c.post("/api/proyectos", headers=auth, json={
            "nombre": "Migración del motor de conciliación", "estado": "En ejecución",
        }).json()["id"]
        c.post("/api/planes", headers=auth, json={
            "accion": "Levantar el inventario de reglas de conciliación",
            "riesgo_id": rid, "proyecto_id": otro, "fecha_compromiso": _en_dias(80),
        })
        r = c.patch(f"/api/proyectos/{otro}", headers=auth, json={
            "estado": "Cancelado",
            "conclusion": "El proveedor descontinuó el motor y la migración pierde sentido.",
        })
        verificar("Se cancela con planes abiertos, porque eso es cancelar",
                  r.status_code == 200 and r.json()["estado"] == "Cancelado",
                  "exigir la cartera cerrada haría imposible registrar una cancelación")


        print("\n── La cartera se arma también desde el proyecto ────────────────────")

        suelto = c.post("/api/planes", headers=auth, json={
            "accion": "Revisar las reglas de bloqueo del canal de pagos",
            "riesgo_id": rid, "fecha_compromiso": _en_dias(80),
        }).json()["plan"]
        disponibles = c.get(f"/api/proyectos/{pid}/planes-disponibles", headers=auth).json()
        verificar("Se ofrecen los planes sueltos, no los que ya tienen proyecto",
                  [x["codigo"] for x in disponibles] == [suelto["codigo"]],
                  "un plan en dos carteras contaría su avance dos veces")

        r = c.post(f"/api/proyectos/{pid}/planes", headers=auth,
                   json={"planes": [suelto["id"]]})
        verificar("Un plan suelto se suma a la cartera desde el proyecto",
                  r.status_code == 200
                  and suelto["codigo"] in [x["codigo"] for x in r.json()["planes"]],
                  "es el caso real: la iniciativa nace sobre trabajo ya repartido")

        otro_pid = c.post("/api/proyectos", headers=auth, json={
            "nombre": "Otra iniciativa cualquiera", "estado": "Planificado"}).json()["id"]
        r = c.post(f"/api/proyectos/{otro_pid}/planes", headers=auth,
                   json={"planes": [suelto["id"]]})
        verificar("Un plan que ya está en una cartera no se puede sumar a otra",
                  r.status_code == 409)

        r = c.request("DELETE", f"/api/proyectos/{pid}/planes/{suelto['id']}", headers=auth)
        vivo = c.get(f"/api/planes/{suelto['id']}", headers=auth).json()
        verificar("Retirarlo de la cartera NO lo borra ni lo cierra",
                  r.status_code == 200 and vivo["estado"] == "Pendiente"
                  and vivo["riesgo_id"] == rid,
                  "sigue vigente y sigue colgando de lo que trata")

        print("\n── El presupuesto se pregunta en dos pasos ─────────────────────────")

        r = c.post("/api/proyectos", headers=auth, json={
            "nombre": "Proyecto con presupuesto a medias", "tiene_presupuesto": True})
        verificar("Declarar presupuesto aprobado sin monto se rechaza", r.status_code == 422,
                  "un importe vacío no distingue «no tiene» de «nadie lo llenó»")

        con_monto = c.post("/api/proyectos", headers=auth, json={
            "nombre": "Proyecto con presupuesto aprobado",
            "tiene_presupuesto": True, "presupuesto": 48000}).json()
        sin = c.patch(f"/api/proyectos/{con_monto['id']}", headers=auth,
                      json={"tiene_presupuesto": False}).json()
        verificar("Al declarar que no tiene, el monto se limpia",
                  sin["presupuesto"] is None and sin["tiene_presupuesto"] is False,
                  "conservarlo escondido contradiría lo que la persona acaba de decir")

        print("\n── Eliminar es del administrador y exige la cartera vacía ──────────")

        r = c.request("DELETE", f"/api/proyectos/{pid}", headers=auth)
        verificar("Con planes dentro no se puede eliminar", r.status_code == 409,
                  "borrar el proyecto haría desaparecer compromisos asumidos")

        r = c.request("DELETE", f"/api/proyectos/{otro_pid}", headers=auth)
        verificar("Vacío, el administrador lo elimina", r.status_code == 204)
        verificar("Y queda constancia de quién lo borró",
                  any("eliminó definitivamente" in (a["descripcion"] or "")
                      for a in c.get("/api/auditoria", headers=auth,
                                     params={"entidad": "proyecto"}).json()["filas"]))

        print("\n── Avisos de seguimiento ───────────────────────────────────────────")
        reglas = {x["codigo"] for x in c.get("/api/notificaciones/reglas",
                                             headers=auth).json()}
        verificar("El seguimiento vigila los proyectos, no sólo los planes",
                  {"proyecto_por_vencer", "proyecto_vencido",
                   "proyecto_sin_avance"} <= reglas,
                  "un proyecto detenido parece sano en el reporte al Comité")


        print("\n── Una base anterior se pone al día sola ───────────────────────────")

        # Es el error que se escapó: el modelo ganó columnas, nadie las apuntó en la lista de
        # migración, y create_all no toca una tabla que ya existe. Toda instalación con la
        # tabla «proyecto» quedaba con una consulta imposible en la primera pantalla.
        import sqlite3 as _sq3
        import tempfile as _tmp
        from sqlalchemy import create_engine as _crear, inspect as _inspeccionar

        from app.core.migraciones import migrar as _migrar

        _carpeta = _tmp.mkdtemp(prefix="sgr-proyecto-")
        _ruta = f"{_carpeta}/anterior.db"
        _con = _sq3.connect(_ruta)
        # La tabla tal como era ANTES de ganar el presupuesto en dos pasos y el patrocinador
        _con.execute(
            "CREATE TABLE proyecto (id INTEGER PRIMARY KEY, codigo VARCHAR(24), "
            "nombre VARCHAR(500), estado VARCHAR(30), prioridad VARCHAR(20), "
            "moneda VARCHAR(6), creado_en DATETIME, actualizado_en DATETIME)"
        )
        _con.execute(
            "INSERT INTO proyecto (id, codigo, nombre, estado, prioridad, moneda) "
            "VALUES (1,'PRY-900','Un proyecto de antes','En ejecución','Media','PEN')"
        )
        _con.commit()
        _con.close()

        _motor = _crear(f"sqlite:///{_ruta}")
        _hecho = _migrar(_motor)
        _cols = {c["name"] for c in _inspeccionar(_motor).get_columns("proyecto")}
        verificar(
            "Las columnas que el modelo declara se añaden aunque nadie las apuntara",
            {"tiene_presupuesto", "patrocinador_id", "conclusion", "reaperturas"} <= _cols,
            "es la red de seguridad: depender de que alguien recuerde apuntarlas ya falló",
        )
        verificar(
            "La fila que ya estaba conserva sus datos",
            _motor.connect().exec_driver_sql(
                "SELECT codigo, tiene_presupuesto FROM proyecto WHERE id=1"
            ).fetchone() == ("PRY-900", 0),
            "y queda sin presupuesto aprobado, que es lo correcto: nadie dijo que lo tuviera",
        )
        verificar(
            "Correrlo otra vez no cambia nada",
            not any(_migrar(_motor).values()),
            "arrancar el sistema mil veces da el mismo resultado que arrancarlo una vez",
        )
        _motor.dispose()


        print("\n── El responsable ve su proyecto en «Mis pendientes» ───────────────")

        yo = c.get("/api/auth/yo", headers=auth).json()
        mio = c.post("/api/proyectos", headers=auth, json={
            "nombre": "Endurecimiento del canal de pagos",
            "estado": "En ejecución", "fecha_fin_prevista": _en_dias(75),
            "responsable_id": yo["id"],
        }).json()
        verificar(
            "Vincular la cuenta conserva el nombre, no lo borra",
            mio["responsable_nombre"] == yo["nombre"],
            "el enganche que crea la asignación busca la cuenta POR EL NOMBRE guardado: "
            "borrarlo dejaba al responsable sin ver su proyecto",
        )

        pendientes = c.get("/api/mis-pendientes", headers=auth).json()
        grupo = next(
            (g for g in pendientes["grupos"] if g["entidad"] == "proyecto"), None
        )
        verificar(
            "El proyecto aparece entre lo que esa persona tiene a su cargo",
            grupo is not None and any(
                f["titulo"].startswith(mio["codigo"]) for f in grupo["filas"]
            ),
            "sin esto, asignar un responsable no cambiaba nada para quien lo atiende",
        )
        verificar(
            "Y lleva su plazo, que es la fecha de fin prevista",
            grupo is not None
            and next(f for f in grupo["filas"]
                     if f["titulo"].startswith(mio["codigo"]))["vence"]
            == mio["fecha_fin_prevista"],
        )

        print("\n── Resumen de la cartera ───────────────────────────────────────────")
        res = c.get("/api/proyectos/resumen", headers=auth).json()
        verificar("El resumen cuenta la cartera y no puede desmentir al detalle",
                  res["total"] == c.get("/api/proyectos", headers=auth).json().__len__(),
                  f"{res['planes_en_cartera']} planes en {res['total']} proyectos")

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} de {cuenta} verificaciones fallaron:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {cuenta} verificaciones de proyectos pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
