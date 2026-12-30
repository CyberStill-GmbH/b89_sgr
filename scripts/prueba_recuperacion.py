"""
Prueba del restablecimiento de contraseña y del nombre de usuario sin mayúsculas.

Lo que más importa verificar acá no es que se pueda recuperar el acceso, sino que **no se pueda
recuperar el de otra persona**, y que ninguno de los formularios sirva para averiguar qué cuentas
existen.

Uso:  PYTHONPATH=. python scripts/prueba_recuperacion.py
"""
from __future__ import annotations

import sys

from fastapi.testclient import TestClient

from app.core.config import settings
from app.domain.models import Usuario
from app.main import app
from app.modules.auth.router import LIMITE_INGRESO
from app.modules.mfa import service as mfa
from app.modules.recuperacion import service as rec
from scripts._sesion import CLAVE_OPERATIVA, ingresar_admin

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

        print("\n── El nombre de usuario no distingue mayúsculas ─────────────────────")

        creado = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "Ana.Torres", "nombre": "Ana Torres",
            "correo": "ana.torres@b89.io", "clave": CLAVE,
            "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        })
        verificar(
            "Se guarda en minúsculas aunque se escriba con mayúsculas",
            creado.status_code == 201 and creado.json()["usuario"] == "ana.torres",
            f"«Ana.Torres» → «{creado.json().get('usuario')}»",
        )

        for intento in ("ana.torres", "ANA.TORRES", "Ana.Torres"):
            duplicado = c.post("/api/admin/usuarios", headers=auth, json={
                "usuario": intento, "nombre": "Otra persona", "clave": CLAVE,
                "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
            })
            if duplicado.status_code != 409:
                verificar(f"Se rechaza crear «{intento}» como duplicado", False,
                          f"HTTP {duplicado.status_code}")
                break
        else:
            verificar(
                "No se puede crear otra cuenta que solo difiera en mayúsculas",
                True,
                "dos cuentas con el mismo nombre harían imposible saber cuál es cuál",
            )

        for intento in ("ana.torres", "ANA.TORRES", "AnA.ToRrEs", "  ana.torres  "):
            entrada = c.post("/api/auth/ingresar",
                             json={"usuario": intento, "clave": CLAVE})
            LIMITE_INGRESO.reiniciar()
            if entrada.status_code != 200:
                verificar(f"Se puede ingresar escribiendo «{intento}»", False,
                          f"HTTP {entrada.status_code}")
                break
        else:
            verificar(
                "Se ingresa con cualquier combinación de mayúsculas, y con espacios de sobra",
                True,
                "quien escribe «Admin» busca la cuenta «admin»",
            )

        usuarios = [u["usuario"] for u in c.get("/api/admin/usuarios", headers=auth).json()]
        verificar(
            "Y no quedan dos cuentas que solo difieran en mayúsculas",
            len(usuarios) == len({u.lower() for u in usuarios}),
            f"{len(usuarios)} cuentas: {usuarios}",
        )

        print("\n── Un administrador restablece la contraseña de otra cuenta ─────────")

        objetivo = c.get("/api/admin/usuarios", headers=auth).json()
        ana = next(u for u in objetivo if u["usuario"] == "ana.torres")

        reset = c.post(f"/api/recuperacion/usuarios/{ana['id']}", headers=auth)
        datos = reset.json()
        temporal = datos.get("clave_temporal", "")
        verificar(
            "Se emite una contraseña temporal y se devuelve una sola vez",
            reset.status_code == 200 and len(temporal) >= settings.PASSWORD_MIN_LEN,
            f"{len(temporal)} caracteres · {datos.get('vigencia_minutos')} minutos",
        )
        verificar(
            "La temporal cumple la política, para que sirva sin más trámite",
            not __import__("app.core.security", fromlist=["x"]).validar_politica(
                temporal, minimo=settings.PASSWORD_MIN_LEN, usuario="ana.torres"),
        )
        verificar(
            "Sin caracteres que se confundan al dictarla por teléfono",
            not any(ch in temporal for ch in "0O1lI"),
            "esta contraseña se copia de un correo, y a veces se dicta",
        )

        LIMITE_INGRESO.reiniciar()
        con_temporal = c.post("/api/auth/ingresar",
                              json={"usuario": "ana.torres", "clave": temporal})
        cuerpo = con_temporal.json()
        cabecera = {"Authorization": f"Bearer {cuerpo['token']}"}
        verificar(
            "Se puede entrar con la temporal, pero el sistema exige cambiarla",
            con_temporal.status_code == 200 and cuerpo["debe_cambiar_clave"] is True,
        )
        verificar(
            "Y hasta que se cambie, la API no admite ninguna otra operación",
            c.get("/api/riesgos", headers=cabecera).status_code == 403,
            "se reutiliza el control que ya existía para la clave de instalación",
        )

        NUEVA = "Retama#Costera91j"
        cambio = c.post("/api/auth/cambiar-clave", headers=cabecera,
                        json={"clave_actual": temporal, "clave_nueva": NUEVA})
        LIMITE_INGRESO.reiniciar()
        despues = c.post("/api/auth/ingresar",
                         json={"usuario": "ana.torres", "clave": NUEVA})
        verificar(
            "Tras definir una propia, la cuenta opera con normalidad",
            cambio.status_code == 200 and despues.status_code == 200
            and c.get("/api/riesgos", headers={
                "Authorization": f"Bearer {despues.json()['token']}"}).status_code == 200,
        )

        LIMITE_INGRESO.reiniciar()
        verificar(
            "La contraseña anterior al restablecimiento ya no sirve",
            c.post("/api/auth/ingresar",
                   json={"usuario": "ana.torres", "clave": CLAVE}).status_code == 401,
        )
        LIMITE_INGRESO.reiniciar()
        verificar(
            "Y la temporal tampoco, una vez usada",
            c.post("/api/auth/ingresar",
                   json={"usuario": "ana.torres", "clave": temporal}).status_code == 401,
        )

        propia = c.post(f"/api/recuperacion/usuarios/1", headers=auth)
        verificar(
            "Un administrador no puede restablecer su propia contraseña por esta vía",
            propia.status_code == 400,
            "para eso está el cambio de contraseña, que exige la actual",
        )

        print("\n── El pedido por correo no revela qué cuentas existen ───────────────")

        rec.PEDIDOS.reiniciar()
        respuestas = []
        for quien in ("ana.torres", "no.existe.jamas", "ana.torres@b89.io",
                      "cualquiera@ejemplo.com"):
            rec.PEDIDOS.reiniciar()
            r = c.post("/api/recuperacion/por-correo", json={"identificador": quien})
            respuestas.append((r.status_code, r.json().get("mensaje")))
        verificar(
            "La respuesta es idéntica exista o no la cuenta, y tenga o no correo",
            len({r for r in respuestas}) == 1,
            "si cambiara, el formulario sería un directorio de cuentas",
        )

        print("\n── La política de acceso se ajusta desde el sistema ────────────────")

        import datetime as _dt

        from sqlalchemy import select as _sel

        from app.core.database import SessionLocal as _Sesiones, ahora as _ahora
        from app.domain.models import Sesion as _Sesion, Usuario as _Usuario
        from app.modules.auth.service import BLOQUEO_INEXISTENTES as _simulado

        # La sesión inicial pudo quedar revocada por las pruebas anteriores —restablecer una
        # contraseña cierra las sesiones de esa cuenta—, así que se abre una nueva en lugar de
        # reutilizar la de arriba. Un fallo acá se debería a la prueba, no al sistema.
        LIMITE_INGRESO.reiniciar()
        vigente = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "admin", "clave": CLAVE_OPERATIVA}).json()["token"]}
        respuesta = c.get("/api/catalogos/parametros", headers=vigente)
        grupos = respuesta.json() if respuesta.status_code == 200 else {}
        del_grupo = {x["clave"]: x["valor"] for x in grupos.get("acceso", [])}
        # La cifra sale del propio registro de parámetros: atarla a un conjunto fijo hacía que
        # la prueba fallara al añadir uno nuevo, sin que nada estuviera mal.
        from app.modules.catalogos.service import PARAMETROS_BASE as _PARAMS

        del_registro = {c for c, _v, g, _d in _PARAMS if g == "acceso"}
        verificar(
            "Los parámetros de acceso se editan desde la pantalla de parámetros",
            set(del_grupo) == del_registro,
            ", ".join(f"{k}={v}" for k, v in sorted(del_grupo.items()))
            or f"HTTP {respuesta.status_code} · grupos: {sorted(grupos)}",
        )

        def envejecer(minutos):
            with _Sesiones() as bd:
                fila = (
                    bd.query(_Sesion).filter(_Sesion.revocada.is_(False))
                    .order_by(_Sesion.id.desc()).first()
                )
                fila.actualizado_en = _ahora() - _dt.timedelta(minutes=minutos)
                bd.add(fila)
                bd.commit()

        def sesion_nueva():
            LIMITE_INGRESO.reiniciar()
            return {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
                "usuario": "admin", "clave": CLAVE_OPERATIVA}).json()["token"]}

        cab = sesion_nueva()
        envejecer(7)
        con_cinco = c.get("/api/riesgos", headers=cab).status_code

        cab = sesion_nueva()
        c.put("/api/catalogos/parametros/inactividad_minutos", headers=cab,
              json={"valor": "20"})
        envejecer(7)
        con_veinte = c.get("/api/riesgos", headers=cab).status_code
        verificar(
            "Cambiar la inactividad surte efecto sin reiniciar el sistema",
            con_cinco == 401 and con_veinte == 200,
            f"con 5 min → HTTP {con_cinco} · con 20 min → HTTP {con_veinte}",
        )

        c.put("/api/catalogos/parametros/inactividad_minutos", headers=cab,
              json={"valor": "0"})
        envejecer(600)
        verificar(
            "Y con 0 se desactiva el cierre por inactividad",
            c.get("/api/riesgos", headers=cab).status_code == 200,
            "diez horas sin actividad y la sesión sigue viva",
        )
        # La cabecera anterior quedó revocada al comprobar el cierre por inactividad: la
        # sesión se envejeció a diez horas y el sistema la invalidó, que es justo lo que se
        # estaba verificando. Desde acá hace falta una nueva.
        cab = sesion_nueva()
        c.put("/api/catalogos/parametros/inactividad_minutos", headers=cab,
              json={"valor": "5"})

        c.post("/api/admin/usuarios", headers=cab, json={
            "usuario": "prueba.politica", "nombre": "Prueba de política", "clave": CLAVE,
            "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        })

        def bloquea_en():
            LIMITE_INGRESO.reiniciar()
            _simulado.reiniciar()
            with _Sesiones() as bd:
                fila = bd.execute(
                    _sel(_Usuario).where(_Usuario.usuario == "prueba.politica")
                ).scalar_one()
                fila.intentos_fallidos = 0
                fila.bloqueado_hasta = None
                bd.add(fila)
                bd.commit()
            for intento in range(1, 13):
                if c.post("/api/auth/ingresar", json={
                    "usuario": "prueba.politica", "clave": "ClaveIncorrecta1#",
                }).status_code == 403:
                    return intento
            return None

        con_tres = bloquea_en()
        c.put("/api/catalogos/parametros/max_intentos_fallidos", headers=cab,
              json={"valor": "6"})
        con_seis = bloquea_en()
        verificar(
            "Cambiar el máximo de intentos fallidos también surte efecto de inmediato",
            con_tres == 3 and con_seis == 6,
            f"con 3 → bloquea en el {con_tres} · con 6 → bloquea en el {con_seis}",
        )
        c.put("/api/catalogos/parametros/max_intentos_fallidos", headers=cab,
              json={"valor": "3"})

        print("\n── Recuperación por segundo factor ─────────────────────────────────")

        prep = c.post("/api/mfa/preparar", headers=auth).json()
        secreto, respaldo = prep["secreto"], prep["codigos_de_respaldo"]
        c.post("/api/mfa/confirmar", headers=auth,
               json={"codigo": mfa.codigo_actual(secreto)})

        def fresco() -> str:
            return mfa.codigo_en(secreto, mfa.contador_actual() + 1)

        rec.PEDIDOS.reiniciar()
        solo_app = c.post("/api/recuperacion/por-segundo-factor", json={
            "identificador": "admin", "codigo_aplicacion": fresco(),
            "codigo_respaldo": "AAAAA-BBBBB",
        })
        verificar(
            "El código de la aplicación por sí solo no recupera la cuenta",
            solo_app.status_code == 401,
            "si bastara, quien tuviera el teléfono desbloqueado tomaría la cuenta",
        )

        rec.PEDIDOS.reiniciar()
        solo_respaldo = c.post("/api/recuperacion/por-segundo-factor", json={
            "identificador": "admin", "codigo_aplicacion": "000000",
            "codigo_respaldo": respaldo[0],
        })
        verificar(
            "Ni el de recuperación por sí solo",
            solo_respaldo.status_code == 401,
        )

        rec.PEDIDOS.reiniciar()
        ambos = c.post("/api/recuperacion/por-segundo-factor", json={
            "identificador": "ADMIN", "codigo_aplicacion": fresco(),
            "codigo_respaldo": respaldo[1],
        })
        recuperado = ambos.json()
        verificar(
            "Con los dos códigos se emite una temporal",
            ambos.status_code == 200 and recuperado.get("clave_temporal"),
            f"quedan {recuperado.get('codigos_de_respaldo_restantes')} códigos de recuperación",
        )
        verificar(
            "Y el nombre de la cuenta tampoco distingue mayúsculas acá",
            recuperado.get("usuario") == "admin",
            "se pidió como «ADMIN»",
        )

        rec.PEDIDOS.reiniciar()
        repetido = c.post("/api/recuperacion/por-segundo-factor", json={
            "identificador": "admin", "codigo_aplicacion": fresco(),
            "codigo_respaldo": respaldo[1],
        })
        verificar(
            "El código de recuperación gastado no vuelve a servir",
            repetido.status_code == 401,
        )

        rec.PEDIDOS.reiniciar()
        inexistente = c.post("/api/recuperacion/por-segundo-factor", json={
            "identificador": "no.existe.jamas", "codigo_aplicacion": "123456",
            "codigo_respaldo": "AAAAA-BBBBB",
        })
        verificar(
            "Una cuenta inexistente responde igual que un código errado",
            inexistente.status_code == solo_app.status_code
            and inexistente.json()["error"]["error"] == solo_app.json()["error"]["error"],
            "distinguirlos revelaría quién tiene la verificación puesta",
        )

        rec.PEDIDOS.reiniciar()
        for _ in range(rec.MAX_PEDIDOS):
            c.post("/api/recuperacion/por-segundo-factor", json={
                "identificador": "admin", "codigo_aplicacion": "000000",
                "codigo_respaldo": "AAAAA-BBBBB",
            })
        frenado = c.post("/api/recuperacion/por-segundo-factor", json={
            "identificador": "admin", "codigo_aplicacion": "000000",
            "codigo_respaldo": "AAAAA-BBBBB",
        })
        verificar(
            "Los intentos de recuperación se frenan tras varios fallos",
            frenado.status_code == 429,
            f"máximo {rec.MAX_PEDIDOS} en {rec.VENTANA_PEDIDOS_SEGUNDOS // 60} minutos",
        )
        rec.PEDIDOS.reiniciar()

        print("\n── Lo que la instalación ofrece ────────────────────────────────────")

        opciones = c.get("/api/recuperacion/opciones").json()
        verificar(
            "Se declaran las tres vías y si están disponibles",
            set(opciones) == {"por_correo", "por_segundo_factor", "por_administrador"},
            f"correo: {opciones['por_correo']['disponible']}",
        )
        verificar(
            "Y si el correo no está configurado, se dice en lugar de fallar en silencio",
            settings.SMTP_ENABLED or opciones["por_correo"]["nota"],
            (opciones["por_correo"]["nota"] or "")[:62],
        )
        verificar(
            "Sin revelar nada de ninguna cuenta concreta",
            "usuario" not in str(opciones).lower() or "@" not in str(opciones),
            "solo dice qué está configurado, no quién tiene qué",
        )


        print("\n── La temporal cumple la política SIEMPRE, no casi siempre ─────────")

        # Esta comprobación existía y miraba UNA contraseña, así que fallaba una vez de cada
        # quinientas y parecía un fallo aleatorio del sistema. Mirar muchas convierte un
        # «a veces falla» en un defecto reproducible.
        from app.core.security import validar_politica as _politica
        from app.modules.recuperacion.service import generar_temporal as _generar

        _malas = [t for t in (_generar() for _ in range(2000)) if _politica(t)]
        verificar(
            "Dos mil contraseñas temporales seguidas cumplen la política",
            not _malas,
            (f"{len(_malas)} incumplen, p. ej. {_malas[0][0]}" if _malas
             else "el generador pregunta a la política en vez de deducirla"),
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de recuperación pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
