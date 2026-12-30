"""
Prueba de roles propios y registro de actividad.

Dos cosas que van juntas: que el administrador pueda definir perfiles con el alcance que
decida —pantalla por pantalla, con lectura o escritura— y que el sistema anote todo lo que
hace cada usuario, consultas incluidas.

La parte que más importa verificar no es que el rol se guarde, sino que **el permiso se
respete de verdad**: que un perfil de solo lectura reciba un rechazo al intentar modificar,
y que ese rechazo quede registrado.

Uso:  PYTHONPATH=. python scripts/prueba_accesos.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core import security
from app.main import app

from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0
CLAVE = "Trebol#Marino47x"


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        print("\n── El catálogo de pantallas ─────────────────────────────────────────")

        r = c.get("/api/admin/pantallas", headers=auth)
        catalogo = r.json()
        verificar(
            "El sistema declara sus pantallas y qué permisos implica cada nivel",
            r.status_code == 200 and len(catalogo["pantallas"]) == len(security.PANTALLAS),
            f"{len(catalogo['pantallas'])} pantallas",
        )
        verificar(
            "Y explica los tres niveles de acceso",
            set(catalogo["niveles"]) == {"ninguno", "lectura", "escritura"},
        )
        solo_lectura = [p for p in catalogo["pantallas"] if not p["admite_escritura"]]
        verificar(
            "Señala las pantallas que solo admiten consulta",
            len(solo_lectura) >= 2,
            ", ".join(p["nombre"] for p in solo_lectura),
        )

        print("\n── Crear un rol propio, pantalla por pantalla ───────────────────────")

        r = c.post("/api/admin/roles", headers=auth, json={
            "nombre": "Analista de agencias",
            "descripcion": "Registra eventos de pérdida de su agencia y consulta la matriz.",
            "pantallas": {
                "tablero": "lectura",
                "riesgos": "lectura",
                "controles": "lectura",
                "eventos": "escritura",
                "planes": "lectura",
                "indicadores": "ninguno",
                "reportes": "ninguno",
                "usuarios": "ninguno",
            },
        })
        verificar("Crear un rol propio definido por pantallas", r.status_code == 201, r.text[:120])
        rol = r.json()
        verificar(
            "La escritura en eventos arrastra su permiso de lectura",
            "evento:ver" in rol["permisos"] and "evento:crear" in rol["permisos"],
            f"{len(rol['permisos'])} permisos",
        )
        verificar(
            "Y no otorga permisos de las pantallas marcadas sin acceso",
            not any(p.startswith("kri:") or p.startswith("usuario:") for p in rol["permisos"]),
        )
        verificar(
            "El rol informa su alcance sin obligar a interpretar permisos",
            rol["alcance"]["escritura"] == ["Eventos de pérdida"]
            and "Riesgos" in rol["alcance"]["lectura"],
            f"escritura: {rol['alcance']['escritura']}",
        )
        verificar(
            "Y devuelve el nivel de cada pantalla, para poder reabrirlo igual",
            rol["pantallas"]["eventos"] == "escritura"
            and rol["pantallas"]["riesgos"] == "lectura"
            and rol["pantallas"]["indicadores"] == "ninguno",
        )

        r = c.post("/api/admin/roles", headers=auth, json={
            "nombre": "Rol vacío", "pantallas": {"riesgos": "ninguno"},
        })
        verificar(
            "Un rol sin ningún acceso se rechaza",
            r.status_code == 422 and "ningún acceso" in str(r.json()["error"]),
        )

        r = c.post("/api/admin/roles", headers=auth, json={
            "nombre": "Analista de agencias", "pantallas": {"tablero": "lectura"},
        })
        verificar("No se pueden repetir nombres de rol", r.status_code == 409)

        print("\n── El permiso se respeta de verdad ──────────────────────────────────")

        roles = {x["nombre"]: x["id"] for x in c.get("/api/admin/roles", headers=auth).json()}
        creado = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "analista.agencia", "nombre": "Analista de agencia",
            "clave": CLAVE, "roles": [roles["Analista de agencias"]],
            "debe_cambiar_clave": False,
        })
        verificar("Se asigna el rol propio a un usuario", creado.status_code == 201,
                  creado.text[:100])

        sesion = c.post("/api/auth/ingresar",
                        json={"usuario": "analista.agencia", "clave": CLAVE}).json()
        analista = {"Authorization": f"Bearer {sesion['token']}"}
        verificar(
            "El usuario recibe exactamente los permisos del rol",
            sorted(sesion["permisos"]) == sorted(rol["permisos"]),
            f"{len(sesion['permisos'])} permisos",
        )

        # Datos con los que trabajar
        riesgo = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Riesgo para probar el alcance de los perfiles",
            "factor_ro": "Personal", "tipo_evento": "Fraude interno",
            "nivel_probabilidad": 3, "nivel_impacto": 3, "impacto_soles": 20000,
        }).json()

        verificar(
            "Puede consultar la matriz, que tiene en lectura",
            c.get("/api/riesgos", headers=analista).status_code == 200,
        )
        r = c.post("/api/riesgos", headers=analista, json={
            "tipo": "OPE", "nombre": "Riesgo que este perfil no debería poder crear",
            "factor_ro": "Personal", "tipo_evento": "Fraude interno",
            "nivel_probabilidad": 2, "nivel_impacto": 2,
        })
        verificar(
            "Pero no puede registrar un riesgo: la matriz es de solo lectura para él",
            r.status_code == 403, f"HTTP {r.status_code}",
        )

        r = c.post("/api/eventos", headers=analista, json={
            "titulo": "Faltante detectado en la agencia del analista",
            "riesgo_id": riesgo["id"], "fecha_ocurrencia": date.today().isoformat(),
            "fecha_descubrimiento": date.today().isoformat(), "perdida_bruta": 3000,
        })
        verificar(
            "Sí puede registrar un evento, que tiene en escritura",
            r.status_code == 201, r.json().get("evento", {}).get("codigo", r.text[:60]),
        )

        verificar(
            "No ve los indicadores, marcados sin acceso",
            c.get("/api/kris", headers=analista).status_code == 403,
        )
        verificar(
            "Ni la lista de usuarios",
            c.get("/api/admin/usuarios", headers=analista).status_code == 403,
        )
        verificar(
            "Ni puede exportar reportes",
            c.get("/api/reportes/matriz.xlsx", headers=analista).status_code == 403,
        )

        print("\n── Qué roles se pueden editar y cuáles no ──────────────────────────")

        todos = {x["nombre"]: x for x in c.get("/api/admin/roles", headers=auth).json()}
        verificar(
            "La API informa de cada rol si es editable, sin que la interfaz deduzca la regla",
            all("editable" in x and "motivo_no_editable" in x for x in todos.values()),
            f"{sum(1 for x in todos.values() if x['editable'])} de {len(todos)} editables",
        )

        # Un rol base que no administra el sistema sí se edita
        consulta = todos["Consulta"]
        r = c.patch(f"/api/admin/roles/{consulta['id']}", headers=auth,
                    json={"pantallas": {**consulta["pantallas"], "reportes": "escritura"}})
        verificar(
            "Un rol base se puede editar",
            r.status_code == 200 and "reporte:exportar" in r.json()["permisos"],
            "Consulta ahora puede exportar",
        )

        # El rol que administra el sistema está protegido: romperlo no tendría vuelta
        administrador = todos["Administrador"]
        verificar(
            "El rol que administra el sistema se declara no editable",
            administrador["editable"] is False
            and "administración del sistema" in administrador["motivo_no_editable"],
            administrador["motivo_no_editable"][:56] + "…",
        )
        r = c.patch(f"/api/admin/roles/{administrador['id']}", headers=auth,
                    json={"pantallas": {"tablero": "lectura"}})
        verificar(
            "Y el intento de editarlo se rechaza explicando por qué",
            r.status_code == 400
            and "nadie podría devolvérselo" in str(r.json()["error"]["detalles"]),
        )

        base = administrador
        r = c.post("/api/admin/roles", headers=auth, json={
            "nombre": f"{base['nombre']} (adaptado)",
            "descripcion": "Copia ajustada del rol base.",
            "pantallas": {**base["pantallas"], "reportes": "escritura"},
        })
        verificar(
            "Pero se puede crear una copia ajustada incluso del protegido",
            r.status_code == 201 and "reporte:exportar" in r.json()["permisos"],
            r.json()["nombre"],
        )
        copia = r.json()

        print("\n── Nadie edita el rol que él mismo tiene ───────────────────────────")

        gestor = todos["Gestor de Riesgos"]
        creado_jefe = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "jefe.riesgos", "nombre": "Jefe de Riesgos", "clave": CLAVE,
            "roles": [gestor["id"], administrador["id"]], "debe_cambiar_clave": False,
        })
        if creado_jefe.status_code == 201:
            token = c.post("/api/auth/ingresar",
                           json={"usuario": "jefe.riesgos", "clave": CLAVE}).json()
            jefe = {"Authorization": f"Bearer {token['token']}"}
            r = c.patch(f"/api/admin/roles/{gestor['id']}", headers=jefe,
                        json={"pantallas": {**gestor["pantallas"], "usuarios": "escritura"}})
            verificar(
                "Un administrador no puede editar su propio rol para ampliarse los permisos",
                r.status_code == 403 and "uno de los tuyos" in str(r.json()["error"]["error"]),
                str(r.json()["error"]["error"])[:62] + "…",
            )
            suyos = {x["nombre"]: x["editable"]
                     for x in c.get("/api/admin/roles", headers=jefe).json()}
            verificar(
                "Y en el listado ve sus propios roles marcados como no editables",
                suyos["Gestor de Riesgos"] is False and suyos["Consulta"] is True,
                f"Gestor de Riesgos: {suyos['Gestor de Riesgos']} · "
                f"Consulta: {suyos['Consulta']}",
            )
            r = c.patch(f"/api/admin/roles/{todos['Consulta']['id']}", headers=jefe,
                        json={"descripcion": "Editado por otro administrador."})
            verificar(
                "Pero sí puede editar los roles que no son suyos",
                r.status_code == 200,
            )
        else:
            for descripcion in (
                "Un administrador no puede editar su propio rol para ampliarse los permisos",
                "Y en el listado ve sus propios roles marcados como no editables",
                "Pero sí puede editar los roles que no son suyos",
            ):
                verificar(descripcion, False, "no se pudo preparar el escenario")

        r = c.patch(f"/api/admin/roles/{copia['id']}", headers=auth,
                    json={"pantallas": {**copia["pantallas"], "eventos": "escritura"}})
        verificar(
            "Y la copia sí se puede editar",
            r.status_code == 200 and "evento:crear" in r.json()["permisos"],
        )

        print("\n── Ajuste fino con permisos sueltos ─────────────────────────────────")

        r = c.post("/api/admin/roles", headers=auth, json={
            "nombre": "Solo aprobación",
            "descripcion": "Aprueba valoraciones sin poder modificar nada más.",
            "permisos": ["riesgo:ver", "riesgo:aprobar"],
        })
        verificar(
            "También se admite definir un rol por permisos, para casos finos",
            r.status_code == 201 and r.json()["permisos"] == ["riesgo:aprobar", "riesgo:ver"],
        )
        verificar(
            "Y el sistema deduce cómo se ve eso en términos de pantallas",
            r.json()["pantallas"]["aprobacion"] == "escritura"
            and r.json()["pantallas"]["riesgos"] == "lectura",
            f"aprobación: {r.json()['pantallas']['aprobacion']}",
        )

        r = c.post("/api/admin/roles", headers=auth, json={
            "nombre": "Rol con permiso inventado", "permisos": ["riesgo:teletransportar"],
        })
        verificar("Un permiso inexistente se rechaza", r.status_code in (400, 422))

        print("\n── El nivel de registro, entre lectura y escritura ─────────────────")

        registrador = c.post("/api/admin/roles", headers=auth, json={
            "nombre": "Registrador de avances",
            "descripcion": "Reporta el avance de sus planes y registra sus mediciones.",
            "pantallas": {"planes": "registro", "indicadores": "registro",
                          "riesgos": "lectura"},
        }).json()
        verificar(
            "Un rol de registro obtiene los permisos que añaden, no los que modifican",
            "plan:avanzar" in registrador["permisos"]
            and "kri:medir" in registrador["permisos"]
            and "plan:editar" not in registrador["permisos"]
            and "kri:editar" not in registrador["permisos"],
            ", ".join(sorted(registrador["permisos"])),
        )
        verificar(
            "El alcance lo declara como registro y no como escritura",
            registrador["alcance"]["registro"] and not registrador["alcance"]["escritura"],
            f"registro: {registrador['alcance']['registro']}",
        )

        c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "reg.avances", "nombre": "Registrador", "clave": CLAVE,
            "roles": [registrador["id"]], "debe_cambiar_clave": False,
        })
        cab_reg = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "reg.avances", "clave": CLAVE}).json()["token"]}

        plan_para_avance = c.post("/api/planes", headers=auth, json={
            "riesgo_id": riesgo["id"],
            "accion": "Implantar la validación con la central de riesgos.",
            "fecha_compromiso": date.today().isoformat(),
        }).json()
        pid = plan_para_avance.get("id") or plan_para_avance.get("plan", {}).get("id")

        avance = c.post(f"/api/planes/{pid}/avance", headers=cab_reg,
                        json={"avance": 40, "comentario": "Se contrató el servicio."})
        verificar(
            "Puede reportar el avance de un plan",
            avance.status_code == 200,
            "es exactamente para lo que existe el nivel",
        )
        verificar(
            "Pero no puede modificar el plan",
            c.patch(f"/api/planes/{pid}", headers=cab_reg,
                    json={"prioridad": "Alta"}).status_code == 403,
            "reportar cómo va algo y cambiar su alcance son cosas distintas",
        )
        verificar(
            "Y al reabrir el rol, el formulario lo muestra en el nivel con que se creó",
            security.pantallas_de_permisos(registrador["permisos"])["planes"] == "registro",
            "sin esto, editar el rol lo subiría a escritura sin que nadie lo decidiera",
        )

        print("\n── El registro de actividad ─────────────────────────────────────────")

        r = c.get("/api/actividad", headers=auth, params={"limite": 500})
        registros = r.json()["filas"]
        verificar(
            "Se registró la actividad de ambas cuentas",
            r.status_code == 200
            and {"admin", "analista.agencia"} <= {x["usuario_texto"] for x in registros},
            f"{len(registros)} operaciones",
        )

        naturalezas = {x["naturaleza"] for x in registros}
        verificar(
            "Se distinguen consultas, modificaciones, accesos y seguridad",
            {"lectura", "escritura", "acceso", "seguridad"} <= naturalezas,
            ", ".join(sorted(naturalezas)),
        )

        lecturas = [x for x in registros if x["naturaleza"] == "lectura"]
        verificar(
            "Las consultas quedan registradas, que es lo que la auditoría no cubre",
            len(lecturas) >= 3,
            f"{len(lecturas)} consultas anotadas",
        )
        verificar(
            "Cada operación tiene un nombre legible, no una ruta",
            all(x["operacion"] and not x["operacion"].startswith("/") for x in registros),
            registros[0]["operacion"],
        )

        denegadas = c.get("/api/actividad", headers=auth,
                          params={"solo_denegadas": True}).json()["filas"]
        verificar(
            "Los accesos denegados quedan registrados con el usuario que los intentó",
            len(denegadas) >= 4
            and all(x["estado_http"] in (401, 403) for x in denegadas),
            f"{len(denegadas)} intentos denegados",
        )
        verificar(
            "Y su operación dice que fue denegada, no que se completó",
            any("denegado" in (x["operacion"] or "").lower() for x in denegadas),
            next((x["operacion"] for x in denegadas if "denegado" in (x["operacion"] or "").lower()), ""),
        )

        c.post("/api/auth/ingresar", json={"usuario": "intruso", "clave": "tanteo"})
        r = c.get("/api/actividad", headers=auth, params={"naturaleza": "acceso"}).json()["filas"]
        fallidos = [x for x in r if x["estado_http"] == 401]
        verificar(
            "Un intento de acceso fallido no queda anónimo",
            any(x["usuario_texto"] == "intruso" for x in fallidos),
            f"{len(fallidos)} intentos fallidos con nombre",
        )

        print("\n── Descargas: la vía por la que sale la información ─────────────────")

        c.get("/api/reportes/matriz.xlsx", headers=auth)
        c.get("/api/reportes/consolidado.xlsx", headers=auth)
        descargas = c.get("/api/actividad", headers=auth,
                          params={"naturaleza": "descarga"}).json()["filas"]
        completadas = [x for x in descargas if x["estado_http"] < 400]
        denegadas_descarga = [x for x in descargas if x["estado_http"] >= 400]
        verificar(
            "Las descargas se clasifican aparte de las consultas",
            len(completadas) == 2 and all("Descargó" in x["operacion"] for x in completadas),
            " · ".join(x["operacion"] for x in completadas),
        )
        verificar(
            "Un intento de descarga denegado se registra pero se distingue del completado",
            len(denegadas_descarga) == 1,
            denegadas_descarga[0]["operacion"] if denegadas_descarga else "",
        )
        resumen_desc = c.get("/api/actividad/resumen", headers=auth).json()
        verificar(
            "El contador de información extraída cuenta solo lo que salió de verdad",
            resumen_desc["descargas"] == 2 and resumen_desc["descargas_denegadas"] == 1,
            f"{resumen_desc['descargas']} completadas, "
            f"{resumen_desc['descargas_denegadas']} denegada(s)",
        )

        print("\n── Revisión de una cuenta concreta ──────────────────────────────────")

        r = c.get("/api/actividad/usuario/analista.agencia", headers=auth)
        cuenta = r.json()
        verificar(
            "Se puede revisar todo lo que hizo una cuenta",
            r.status_code == 200 and cuenta["operaciones"] >= 5,
            f"{cuenta['operaciones']} operaciones",
        )
        verificar(
            "Con el reparto por hora del día, para detectar uso fuera de horario",
            isinstance(cuenta["por_hora"], dict) and len(cuenta["por_hora"]) >= 1,
        )
        verificar(
            "Y sus accesos denegados contados aparte",
            cuenta["accesos_denegados"] >= 3,
            f"{cuenta['accesos_denegados']} denegados",
        )
        verificar(
            "Junto con las direcciones desde las que operó",
            len(cuenta["por_origen_ip"]) >= 1,
            ", ".join(cuenta["por_origen_ip"]),
        )

        print("\n── Higiene del registro ─────────────────────────────────────────────")

        r = c.get("/api/actividad/resumen", headers=auth)
        resumen = r.json()
        verificar(
            "El resumen informa la configuración vigente y el plazo de conservación",
            resumen["configuracion"]["habilitado"] is True
            and resumen["configuracion"]["retencion_dias"] == 365,
            f"{resumen['configuracion']['retencion_dias']} días",
        )
        verificar(
            "Y declara qué rutas se excluyen y por qué",
            "/api/notificaciones/contador" in resumen["configuracion"]["rutas_excluidas"]
            and "automática" in resumen["configuracion"]["nota"],
            f"{len(resumen['configuracion']['rutas_excluidas'])} rutas excluidas",
        )

        antes = len(c.get("/api/actividad", headers=auth, params={"limite": 500}).json()["filas"])
        c.get("/api/notificaciones/contador", headers=auth)
        c.get("/api/notificaciones/contador", headers=auth)
        despues = len(c.get("/api/actividad", headers=auth, params={"limite": 500}).json()["filas"])
        verificar(
            "Las consultas automáticas del propio sistema no ensucian el registro",
            despues == antes, f"{antes} antes, {despues} después",
        )

        verificar(
            "Consultar el registro no se registra a sí mismo",
            not any(x["ruta"].startswith("/api/actividad")
                    for x in c.get("/api/actividad", headers=auth,
                                   params={"limite": 500}).json()["filas"]),
        )

        print("\n── Constancia del cambio de permisos ────────────────────────────────")

        asientos = c.get("/api/auditoria", headers=auth, params={"entidad": "rol"}).json()["filas"]
        con_alcance = [a for a in asientos
                       if a["descripcion"] and "Escritura en:" in a["descripcion"]]
        verificar(
            "Crear o cambiar un rol deja constancia de su alcance en palabras",
            len(con_alcance) >= 3,
            con_alcance[0]["descripcion"][:84] + "…" if con_alcance else "",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de roles y actividad pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
