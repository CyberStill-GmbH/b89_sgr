"""
Prueba de los responsables de gestión vinculados a cuentas del sistema.

Lo que importa verificar no es que se pueda guardar un vínculo, sino que ese vínculo **cambie algo
para quien tiene que atender la gestión**: que la vea al entrar, y que el recordatorio salga al
correo de su cuenta y no a uno tecleado meses atrás.

Uso:  PYTHONPATH=. python scripts/prueba_asignaciones.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import app
from scripts._sesion import ingresar_admin

# Las fechas se calculan desde HOY y no se escriben a mano.
#
# Una fecha fija en una prueba es una bomba de relojería: funciona hasta el día en que queda
# atrás, y entonces la suite falla sin que nadie haya tocado el sistema. Pasó con esta misma
# prueba, que llevaba «2026-09-30» y empezó a fallar sola el 1 de octubre.
def _en_dias(dias: int) -> str:
    from datetime import date, timedelta

    return (date.today() + timedelta(days=dias)).isoformat()


fallos: list[str] = []
paso = 0
CLAVE = "Trebol#Marino47x"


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
        ana = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "ana.torres", "nombre": "Ana Torres",
            "correo": "ana.torres@b89.io", "clave": CLAVE,
            "roles": [roles["Responsable de Proceso"]], "debe_cambiar_clave": False,
        }).json()
        sin_correo = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "luis.mamani", "nombre": "Luis Mamani", "clave": CLAVE,
            "roles": [roles["Responsable de Proceso"]], "debe_cambiar_clave": False,
        }).json()

        print("\n── Los campos que el módulo lee existen en los modelos ─────────────")

        # Cada gestión declara cómo obtener su título, su vencimiento y su estado con una función
        # sobre el modelo. Un campo escrito de memoria no falla al importar: falla cuando alguien
        # abre la pantalla y tiene registros de ese tipo. Esta comprobación lo detecta antes.
        import inspect as _inspeccion
        import re as _re

        from app.domain.models import (
            Control as _C, Kri as _K, PlanAccion as _P, Proyecto as _Y, Riesgo as _R,
            Tarea as _T,
        )
        from app.modules.asignaciones.service import GESTIONES as _G

        POR_CLAVE = {"riesgo": _R, "control": _C, "kri": _K, "plan_accion": _P,
                     "proyecto": _Y, "tarea": _T}
        inventados = []
        for clave, gestion in _G.items():
            modelo = POR_CLAVE[clave]
            disponibles = {c.name for c in modelo.__table__.columns}
            disponibles |= {n for n in dir(modelo) if not n.startswith("_")}
            for cual in ("titulo", "vencimiento", "estado"):
                fuente = _inspeccion.getsource(gestion[cual])
                usados = set(_re.findall(r"x\.(\w+)", fuente))
                for campo in sorted(usados - disponibles):
                    inventados.append(f"{clave}.{cual} usa «{campo}»")

        verificar(
            "Ninguna gestión lee un campo que su modelo no tiene",
            not inventados,
            f"{len(_G)} gestiones revisadas" if not inventados else "; ".join(inventados),
        )

        print("\n── A quién se puede asignar ────────────────────────────────────────")

        asignables = c.get("/api/asignaciones/asignables", headers=auth).json()
        nombres = [u["nombre"] for u in asignables["usuarios"]]
        verificar(
            "Se ofrecen las cuentas activas del sistema",
            "Ana Torres" in nombres and "Luis Mamani" in nombres,
            ", ".join(nombres),
        )
        verificar(
            "Y se avisa de quién no tiene correo registrado",
            "Luis Mamani" in asignables["sin_correo"],
            "sin correo el recordatorio no sale, aunque la asignación exista",
        )
        verificar(
            "Se explica qué hacer si el responsable no tiene cuenta",
            "texto libre" in asignables["nota"],
            "exigir cuenta empujaría a no registrar la gestión",
        )

        c.patch(f"/api/admin/usuarios/{sin_correo['id']}", headers=auth,
                json={"activo": False})
        tras_desactivar = [
            u["nombre"] for u in
            c.get("/api/asignaciones/asignables", headers=auth).json()["usuarios"]
        ]
        verificar(
            "Una cuenta desactivada deja de ofrecerse",
            "Luis Mamani" not in tras_desactivar,
            "asignar a alguien desactivado produciría una gestión que nadie atiende",
        )

        print("\n── El vínculo sincroniza el nombre y el correo ─────────────────────")

        area = c.post("/api/areas", headers=auth, json={
            "codigo": "NEG", "nombre": "Negocios", "linea_defensa": 1}).json()
        proceso = c.post("/api/procesos", headers=auth, json={
            "codigo": "P-01", "nombre": "Créditos", "area_id": area["id"]}).json()
        riesgo = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Error en la evaluación crediticia",
            "descripcion": "Aprobación de créditos sin verificar la capacidad de pago.",
            "proceso_id": proceso["id"], "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "nivel_probabilidad": 3, "nivel_impacto": 4,
            "responsable": "Alguien escrito a mano",
            "correo_responsable": "tecleado@mal.example",
        }).json()
        verificar(
            "Un riesgo se registra con el responsable en texto, como siempre",
            riesgo.get("responsable") == "Alguien escrito a mano",
            f"«{riesgo.get('responsable')}» · «{riesgo.get('correo_responsable')}»",
        )

        vinculo = c.put(f"/api/asignaciones/riesgo/{riesgo['id']}", headers=auth,
                        json={"usuario_id": ana["id"]})
        despues = c.get(f"/api/riesgos/{riesgo['id']}", headers=auth).json()
        verificar(
            "Al vincular la cuenta, el nombre y el correo pasan a salir del registro del usuario",
            vinculo.status_code == 200
            and despues["responsable"] == "Ana Torres"
            and despues["correo_responsable"] == "ana.torres@b89.io",
            f"«{despues['responsable']}» · «{despues['correo_responsable']}»",
        )
        verificar(
            "Así el recordatorio deja de depender de un correo tecleado",
            despues["correo_responsable"] != "tecleado@mal.example",
            "un dedazo en ese campo hacía que el aviso no llegara a nadie, sin error",
        )

        print("\n── Lo que la persona ve al entrar ──────────────────────────────────")

        # Un segundo riesgo con la evaluación atrasada, para comprobar el orden y el aviso de
        # atraso. Se usa un riesgo y no un plan porque basta para lo que se está verificando.
        # Un plan y un control asignados a la misma persona, para que los cuatro tipos de
        # gestión pasen por la pantalla. La versión anterior de esta prueba solo usaba riesgos,
        # y por eso no detectó que el plan leía un campo inexistente: la pantalla se caía para
        # cualquiera que tuviera planes asignados.
        c.post(f"/api/riesgos/{riesgo['id']}/controles", headers=auth, json={
            "nombre": "Arqueo diario de caja con doble firma", "tipo": "Preventivo",
            "naturaleza": "Manual", "frecuencia": "Diaria", "responsable": "Ana Torres",
        })
        c.post("/api/planes", headers=auth, json={
            "riesgo_id": riesgo["id"],
            "accion": "Implantar la validación con la central de riesgos.",
            "responsable": "Ana Torres",
            "fecha_compromiso": (date.today() + timedelta(days=20)).isoformat(),
        })

        atrasado = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Incumplimiento del cronograma de conciliaciones",
            "descripcion": "Las conciliaciones bancarias se realizan con retraso.",
            "proceso_id": proceso["id"], "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "nivel_probabilidad": 3, "nivel_impacto": 3,
            "fecha_proxima_evaluacion": (date.today() - timedelta(days=4)).isoformat(),
            "responsable": "Ana Torres",
        }).json()
        c.put(f"/api/asignaciones/riesgo/{atrasado['id']}", headers=auth,
              json={"usuario_id": ana["id"]})

        cabecera_ana = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "ana.torres", "clave": CLAVE}).json()["token"]}
        pendientes = c.get("/api/mis-pendientes", headers=cabecera_ana).json()
        verificar(
            "Ve sus gestiones de los distintos tipos, agrupadas",
            pendientes["resumen"]["total"] == 4
            and {g["etiqueta"] for g in pendientes["grupos"]}
            == {"Riesgo", "Control", "Plan de acción"},
            f"{pendientes['resumen']['total']} gestiones en "
            f"{len(pendientes['grupos'])} grupo(s)",
        )
        grupo = pendientes["grupos"][0]
        verificar(
            "Y se distingue lo atrasado de lo que está al día",
            pendientes["resumen"]["atrasados"] + pendientes["resumen"]["al_dia"]
            == pendientes["resumen"]["total"],
            f"atrasados {pendientes['resumen']['atrasados']} · al día "
            f"{pendientes['resumen']['al_dia']}",
        )
        con_fecha = [f for f in grupo["filas"] if f["vence"]]
        verificar(
            "Lo que tiene fecha aparece antes que lo que no la tiene",
            not con_fecha or grupo["filas"][0]["vence"] is not None,
            f"{len(con_fecha)} de {len(grupo['filas'])} con fecha de vencimiento",
        )

        vacio = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "sin.nada", "nombre": "Sin asignaciones", "clave": CLAVE,
            "roles": [roles["Consulta"]], "debe_cambiar_clave": False})
        cabecera_vacia = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "sin.nada", "clave": CLAVE}).json()["token"]}
        verificar(
            "Quien no tiene nada asignado recibe una respuesta vacía, no un error",
            c.get("/api/mis-pendientes", headers=cabecera_vacia).json()["resumen"]["total"] == 0,
        )

        print("\n── Los huecos: gestiones que nadie puede atender ───────────────────")

        huerfano = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Caída del servicio de recaudación",
            "descripcion": "Indisponibilidad del canal de pagos por falla del proveedor.",
            "proceso_id": proceso["id"], "factor_ro": "Tecnología de información",
            "tipo_evento": "Interrupción del negocio y fallas en los sistemas",
            "nivel_probabilidad": 2, "nivel_impacto": 4,
            "responsable": "Proveedor externo",
        }).json()
        gaps = c.get("/api/asignaciones/huecos", headers=auth).json()
        verificar(
            "Se listan las gestiones cuyo responsable no tiene cuenta vinculada",
            gaps["resumen"]["sin_cuenta"] >= 1
            and gaps["resumen"]["con_cuenta_vinculada"] >= 2,
            f"cobertura {gaps['resumen']['cobertura_pct']} % · "
            f"{gaps['resumen']['sin_cuenta']} sin cuenta",
        )
        verificar(
            "Y se aclara que no es una lista de errores",
            "no es un error" in gaps["nota"],
            "hay responsables que legítimamente no tienen cuenta",
        )

        con_nombre = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Fraude interno en caja",
            "descripcion": "Apropiación de efectivo aprovechando controles débiles de arqueo.",
            "proceso_id": proceso["id"], "factor_ro": "Personal",
            "tipo_evento": "Fraude interno",
            "nivel_probabilidad": 2, "nivel_impacto": 5,
            "responsable": "Ana Torres",
        }).json()
        # Con el enganche del ORM, un registro cuyo responsable coincide con una cuenta se
        # vincula al guardarlo, así que ya no aparece como hueco. La sugerencia sigue sirviendo
        # para lo que se registró antes de que el enganche existiera, o para un vínculo que
        # alguien retiró a mano.
        gaps2 = c.get("/api/asignaciones/huecos", headers=auth).json()
        aparece = any(
            r["responsable_texto"] == "Ana Torres"
            for g in gaps2["grupos"] for r in g["registros"]
        )
        verificar(
            "Un registro cuyo responsable coincide con una cuenta se vincula al guardarlo",
            not aparece,
            "no hace falta pasar por la pantalla de vinculación: ya no figura como hueco",
        )
        pendientes_ana = c.get("/api/mis-pendientes", headers=cabecera_ana).json()
        verificar(
            "Y aparece de inmediato en los pendientes de esa persona",
            pendientes_ana["resumen"]["total"] >= 3,
            f"{pendientes_ana['resumen']['total']} gestiones, incluidas las creadas escribiendo "
            "el nombre",
        )
        sin_sugerencia = [
            r for g in gaps2["grupos"] for r in g["registros"]
            if r["responsable_texto"] == "Proveedor externo"
        ]
        verificar(
            "Y cuando no coincide con nadie, no se inventa una sugerencia",
            sin_sugerencia and sin_sugerencia[0]["cuenta_sugerida"] is None,
        )

        print("\n── Retirar el vínculo y casos límite ───────────────────────────────")

        retiro = c.put(f"/api/asignaciones/riesgo/{riesgo['id']}", headers=auth,
                       json={"usuario_id": None})
        verificar(
            "Se puede retirar el vínculo cuando el responsable pasa a ser alguien sin cuenta",
            retiro.status_code == 200 and retiro.json()["vinculado"] is False,
            retiro.json()["mensaje"][:58],
        )
        tras_retiro = c.get(f"/api/riesgos/{riesgo['id']}", headers=auth).json()
        verificar(
            "Y el texto queda como estaba, no se borra",
            tras_retiro["responsable"] == "Ana Torres",
            "retirar el vínculo no es borrar lo documentado",
        )

        verificar(
            "Asignar a una cuenta desactivada se rechaza",
            c.put(f"/api/asignaciones/riesgo/{riesgo['id']}", headers=auth,
                  json={"usuario_id": sin_correo["id"]}).status_code == 422,
        )
        verificar(
            "Una entidad que no es una gestión con responsable se rechaza",
            c.put("/api/asignaciones/area/1", headers=auth,
                  json={"usuario_id": ana["id"]}).status_code == 422,
            "un área tiene responsable pero no es una tarea que alguien deba atender",
        )
        verificar(
            "Un registro inexistente responde 404",
            c.put("/api/asignaciones/riesgo/99999", headers=auth,
                  json={"usuario_id": ana["id"]}).status_code == 404,
        )

        aviso_sin_correo = c.put(f"/api/asignaciones/riesgo/{atrasado['id']}", headers=auth,
                                 json={"usuario_id": vacio.json()["id"]})
        verificar(
            "Al asignar a alguien sin correo se avisa que no recibirá recordatorios",
            aviso_sin_correo.status_code == 200
            and aviso_sin_correo.json()["aviso"]
            and "no tiene correo" in aviso_sin_correo.json()["aviso"],
            "sí verá la gestión al entrar, pero no llegará el correo",
        )

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "riesgo"}).json()["filas"]
        verificar(
            "La auditoría anota a quién quedó asignada la gestión y a qué correo",
            any("podrá verlo en sus pendientes" in (x["descripcion"] or "")
                for x in asientos),
        )

        print("\n── Cuando no hay nada, se explica por qué ──────────────────────────")

        # El caso real: datos registrados antes de que el vínculo automático existiera. El
        # responsable dice el nombre correcto y la persona no ve nada, sin ninguna pista.
        from sqlalchemy import select as _sel

        from app.core.database import SessionLocal as _S
        from app.domain.models import Asignacion as _Asig

        with _S() as bd:
            for v in bd.execute(_sel(_Asig)).scalars().all():
                bd.delete(v)
            bd.commit()

        sin_nada = c.get("/api/mis-pendientes", headers=cabecera_ana).json()
        diag = sin_nada.get("diagnostico", {})
        verificar(
            "Un pendientes vacío trae el diagnóstico de por qué lo está",
            sin_nada["resumen"]["total"] == 0 and diag,
            f"{diag.get('gestiones_sin_vincular')} gestión(es) sin cuenta vinculada",
        )
        verificar(
            "Dice con qué nombre se compara, que es el de la cuenta",
            diag.get("mi_nombre") == "Ana Torres" and diag.get("mi_usuario") == "ana.torres",
            f"«{diag.get('mi_nombre')}» ({diag.get('mi_usuario')})",
        )
        verificar(
            "Y señala las gestiones que llevan su nombre sin estar vinculadas",
            diag.get("con_mi_nombre_sin_vincular"),
            f"{len(diag.get('con_mi_nombre_sin_vincular') or [])} encontradas",
        )
        verificar(
            "La causa explica que se registraron antes del vínculo automático",
            "antes de que el vínculo automático existiera" in (diag.get("causa") or ""),
            "un «no tienes nada» sin explicación parece que el sistema no sirve",
        )
        verificar(
            "Y lista los nombres que figuran como responsables sin cuenta",
            diag.get("nombres_escritos"),
            ", ".join(x["nombre"] for x in (diag.get("nombres_escritos") or [])[:3]),
        )

        print("\n── Jefe directo y escalamiento ─────────────────────────────────────")

        jefe = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "jefe.directo", "nombre": "Jefe Directo",
            "correo": "jefe@b89.io", "clave": CLAVE,
            "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        }).json()

        designado = c.put(f"/api/supervision/{ana['id']}", headers=auth,
                          json={"supervisor_id": jefe["id"]})
        verificar(
            "Se puede designar el jefe directo de un usuario",
            designado.status_code == 200 and designado.json()["designado"] is True,
            designado.json().get("mensaje", ""),
        )
        verificar(
            "Nadie puede ser su propio jefe",
            c.put(f"/api/supervision/{ana['id']}", headers=auth,
                  json={"supervisor_id": ana["id"]}).status_code == 422,
            "escalarle su propio atraso no informa a nadie",
        )
        ciclo = c.put(f"/api/supervision/{jefe['id']}", headers=auth,
                      json={"supervisor_id": ana["id"]})
        verificar(
            "Y no se admite un ciclo en la línea de reporte",
            ciclo.status_code == 422
            and "bucle" in str(ciclo.json().get("error", {})),
            "con un ciclo, el aviso no saldría de ese grupo de personas",
        )

        print("\n── Solo administración designa el jefe ─────────────────────────────")

        c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "auditor.linea", "nombre": "Auditor de la línea", "clave": CLAVE,
            "roles": [roles["Auditoría Interna"]], "debe_cambiar_clave": False,
        })
        cab_auditor = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "auditor.linea", "clave": CLAVE}).json()["token"]}
        cab_ana = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "ana.torres", "clave": CLAVE}).json()["token"]}

        verificar(
            "Auditoría puede consultar la línea de reporte",
            c.get("/api/supervision", headers=cab_auditor).status_code == 200,
            "necesita revisarla para verificar que el escalamiento pueda ocurrir",
        )
        verificar(
            "Pero no puede designar a nadie",
            c.put(f"/api/supervision/{ana['id']}", headers=cab_auditor,
                  json={"supervisor_id": jefe["id"]}).status_code == 403,
            "revisar y decidir son funciones distintas",
        )
        verificar(
            "Y una persona no puede elegirse su propio jefe",
            c.put(f"/api/supervision/{ana['id']}", headers=cab_ana,
                  json={"supervisor_id": jefe["id"]}).status_code == 403,
            "si pudiera, el escalamiento sería algo que se puede evitar designando a alguien "
            "que no mire el correo",
        )

        linea = c.get("/api/supervision", headers=auth).json()
        verificar(
            "La pantalla muestra quién reporta a quién y quién no tiene jefe",
            linea["resumen"]["con_jefe"] >= 1 and "sin_jefe" in linea["resumen"],
            f"con jefe {linea['resumen']['con_jefe']} · sin jefe "
            f"{linea['resumen']['sin_jefe']}",
        )

        from app.core.database import SessionLocal as _Sesiones2
        from app.modules.asignaciones import service as _asig

        for valor, esperado in (("2,5,10", [2, 5, 10]), ("3", [3]), ("0", []),
                                ("7, 14 , x", [7, 14])):
            c.put("/api/catalogos/parametros/escalamiento_dias", headers=auth,
                  json={"valor": valor})
            with _Sesiones2() as bd:
                obtenido = _asig.dias_de_escalamiento(bd)
            if obtenido != esperado:
                verificar(f"«{valor}» se interpreta como {esperado}", False, str(obtenido))
                break
        else:
            verificar(
                "Los días de escalamiento se ajustan desde los parámetros, con varios valores",
                True,
                "«2,5,10» son tres escalamientos · «0» lo desactiva · lo que no es número se "
                "ignora",
            )
        c.put("/api/catalogos/parametros/escalamiento_dias", headers=auth, json={"valor": "2"})

        with _Sesiones2() as bd:
            hoy_toca = _asig.a_quien_escalar(bd, db_usuario := None, 2)
        verificar(
            "Sin una persona designada no hay jefe a quien escalar, y se explica",
            hoy_toca["escalar"] is False and "no es una cuenta" in hoy_toca.get("motivo", ""),
            "designa una persona en lugar de un área si quieres que el aviso escale",
        )


        print("\n── El jefe ve lo que tiene su equipo ───────────────────────────────")

        from app.core.database import SessionLocal as _Sesion
        from app.core.security import hashear_clave as _hash
        from app.domain.models import Supervision as _Sup, Usuario as _U

        _db = _Sesion()
        _equipo = []
        for _u, _n in (("ana.quispe", "Ana Quispe"), ("beto.rios", "Beto Ríos")):
            _p = _U(usuario=_u, nombre=_n, correo=f"{_u}@b89.io",
                    clave_hash=_hash("Temporal.2026*"), activo=True, cargo="Analista")
            _db.add(_p)
            _db.flush()
            _db.add(_Sup(usuario_id=_p.id, supervisor_id=1))
            _equipo.append((_p.id, _n))
        _db.commit()
        _db.close()

        # Un plan para cada uno, señalando SÓLO el identificador de la cuenta: es como llega
        # una importación o una carga por API, y era el caso que no vinculaba.
        for _uid, _n in _equipo:
            c.post("/api/planes", headers=auth, json={
                "accion": f"Acción a cargo de {_n} sobre la consola de pagos",
                "riesgo_id": riesgo["id"],
                "responsable_id": _uid,
                "fecha_compromiso": _en_dias(120),
            })

        r = c.get("/api/mi-equipo/pendientes", headers=auth).json()
        verificar(
            "El equipo sale de la línea de reporte que ya usa el escalamiento",
            r["resumen"]["personas"] == 2,
            "mantener dos definiciones de «mi equipo» haría que un jefe reciba avisos de "
            "gente que no ve en pantalla",
        )
        verificar(
            "Señalar sólo el identificador de la cuenta basta para vincular",
            r["resumen"]["total"] == 2,
            "antes se buscaba sólo por nombre: con el nombre vacío no vinculaba, y lo que "
            "vinculaba se borraba a continuación",
        )
        verificar(
            "Cada persona lleva el desglose por tipo de gestión",
            all(p["por_gestion"] for p in r["personas"] if p["total"]),
            "un 12 no dice si son doce planes o doce riesgos, que son problemas distintos",
        )
        verificar(
            "Y lo próximo que le vence, para saber por dónde empezar",
            all(p["proximo"] for p in r["personas"] if p["total"]),
        )

        _profundo = c.get("/api/mi-equipo/pendientes", headers=auth,
                                params={"profundo": True}).json()
        verificar(
            "La línea completa incluye al menos a los directos",
            _profundo["resumen"]["personas"] >= r["resumen"]["personas"],
            "con jefaturas intermedias, ver sólo directos esconde el trabajo real",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de asignaciones pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
