"""
Prueba de las llaves de seguridad (WebAuthn / FIDO2).

No se puede firmar un reto sin una llave física, así que lo que se verifica acá es todo lo que
rodea a la firma, que es donde están las decisiones:

  · Que el sitio sepa DECIR por qué no puede usarlas, en vez de callar.
  · Que el dominio y el origen se deduzcan del despliegue real, con proxy inverso incluido.
  · Que el reto sea de un solo uso y caduque.
  · Que el servidor no guarde nada que permita suplantar a nadie.

La firma en sí la verifica la biblioteca, que es código probado y auditado por terceros:
reimplementarla acá para poder probarla sería sustituir criptografía revisada por la mía.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from _sesion import ingresar_admin  # noqa: E402
from app.main import app  # noqa: E402

fallos: list[str] = []
cuenta = 0

# El despliegue real: detrás de un proxy inverso con certificado.
PROXY = {"x-forwarded-proto": "https", "x-forwarded-host": "sgr-payments.b89.io"}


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
        con_proxy = {**auth, **PROXY}

        print("\n── El sitio dice cuándo NO puede usar llaves ───────────────────────")

        estado = c.get("/api/mfa/llaves", headers=auth).json()
        verificar(
            "Sobre HTTP simple las llaves no están disponibles",
            estado["disponible"] is False,
            "el navegador ni siquiera ofrece la API sin HTTPS",
        )
        verificar(
            "Y se explica por qué, en vez de callar",
            estado["motivo"] and "HTTPS" in estado["motivo"],
            "quien compró llaves y no las ve necesita saber que falta el certificado",
        )
        r = c.post("/api/mfa/llaves/registro/inicio", headers=auth)
        verificar("Intentar registrar sin HTTPS se rechaza con motivo",
                  r.status_code == 409)

        print("\n── La dependencia que falta se explica, no revienta ────────────────")

        from app.modules.mfa import llaves as _llaves
        verificar(
            "El sistema sabe si la biblioteca de WebAuthn está instalada",
            _llaves.biblioteca_instalada() is True,
            "es el fallo más probable al actualizar: código nuevo, dependencia vieja",
        )

        print("\n── Detrás del proxy inverso, el dominio es el real ─────────────────")

        verificar(
            "Con HTTPS por delante, las llaves quedan disponibles",
            c.get("/api/mfa/llaves", headers=con_proxy).json()["disponible"] is True,
        )
        opciones = c.post("/api/mfa/llaves/registro/inicio", headers=con_proxy).json()
        verificar(
            "El dominio sale de X-Forwarded-Host, no del anfitrión interno",
            opciones["rp"]["id"] == "sgr-payments.b89.io",
            "sin mirarlo, las credenciales quedarían atadas a «testserver»",
        )
        verificar(
            "La entidad que firma es la de esta instalación",
            opciones["rp"]["name"] and "B89" in opciones["rp"]["name"],
            opciones["rp"]["name"],
        )
        verificar(
            "No se exige llave residente ni verificación de usuario obligatoria",
            opciones["authenticatorSelection"]["residentKey"] == "discouraged"
            and opciones["authenticatorSelection"]["userVerification"] == "preferred",
            "exigirlas descarta modelos que la entidad ya tiene y convierte el segundo "
            "factor en dos",
        )

        print("\n── El reto es de un solo uso ───────────────────────────────────────")

        falsa = {
            "id": "x", "rawId": "x", "type": "public-key",
            "response": {"clientDataJSON": "e30", "attestationObject": "oA"},
        }
        r1 = c.post("/api/mfa/llaves/registro", headers=con_proxy,
                    json={"nombre": "La del llavero", "respuesta": falsa})
        verificar("Una respuesta que no verifica se rechaza", r1.status_code == 400)

        r2 = c.post("/api/mfa/llaves/registro", headers=con_proxy,
                    json={"nombre": "La del llavero", "respuesta": falsa})
        verificar(
            "Y el reto ya no sirve para un segundo intento",
            r2.status_code == 400 and "caduc" in str(r2.json()).lower(),
            "cada intento usa un reto nuevo: reutilizarlo abriría la puerta a repetición",
        )

        print("\n── Lo que el servidor guarda ───────────────────────────────────────")

        from app.domain.models import LlaveSeguridad

        columnas = {c.name for c in LlaveSeguridad.__table__.columns}
        verificar(
            "Se guarda la clave pública, nunca la privada",
            "clave_publica" in columnas
            and not any("privad" in x or "secreto" in x for x in columnas),
            "robar la base no permite suplantar a nadie, al revés que con el secreto TOTP",
        )
        verificar(
            "Y el contador de firmas, que delata una llave clonada",
            "contador" in columnas,
            "un valor que no avanza significa que dos dispositivos responden por la misma "
            "credencial",
        )

        print("\n── El ingreso con llave es la misma puerta que el código ───────────")

        r = c.post("/api/mfa/llaves/desafio", headers=PROXY, json={"testigo": "inventado"})
        verificar("Un testigo inventado no obtiene reto", r.status_code == 401)

        r = c.post("/api/mfa/llaves/ingresar", headers=PROXY,
                   json={"testigo": "inventado", "respuesta": falsa})
        verificar(
            "Ni sesión",
            r.status_code == 401,
            "la llave no es una vía paralela: pasa por el mismo testigo del primer paso",
        )


        print("\n── Una llave registrada BASTA para exigir segundo factor ───────────")

        # El agujero que esto cierra: quien registraba una llave y después retiraba la
        # aplicación autenticadora se quedaba entrando con sola contraseña, con una llave
        # registrada que el sistema nunca le pedía. Y la pantalla de su cuenta mostraba la
        # llave activa, así que la sensación era de estar protegido.
        from app.core.config import settings
        from app.core.database import SessionLocal
        from app.domain.models import LlaveSeguridad
        from app.modules.mfa import service as mfa_svc

        from _sesion import CLAVE_OPERATIVA

        db = SessionLocal()
        db.add(LlaveSeguridad(
            usuario_id=1, nombre="La del llavero", credencial_id="Y3JlZGVuY2lhbC0x",
            clave_publica="Y2xhdmUtcHVibGljYQ", contador=0,
        ))
        db.commit()
        usuario = db.get(__import__("app.domain.models", fromlist=["Usuario"]).Usuario, 1)
        verificar(
            "Con llave y sin aplicación, el sistema sigue exigiendo segundo factor",
            mfa_svc.exige_segundo_factor(db, usuario) is True,
            "antes miraba sólo la aplicación y dejaba la cuenta con sola contraseña",
        )
        metodos = mfa_svc.metodos_de(db, usuario)
        db.close()
        verificar(
            "Y sabe que el método disponible es la llave, no el código",
            metodos["codigo"] is False and metodos["llaves"] == 1,
            f"código: {metodos['codigo']} · llaves: {metodos['llaves']}",
        )

        entrada = c.post("/api/auth/ingresar", json={
            "usuario": settings.ADMIN_USUARIO, "clave": CLAVE_OPERATIVA,
        }).json()
        verificar(
            "El ingreso se detiene en el segundo paso en vez de entregar sesión",
            entrada.get("segundo_factor_requerido") is True and not entrada.get("token"),
            "es el fallo que esto corrige: antes entraba de frente",
        )
        verificar(
            "Y la pantalla recibe qué ofrecer: llave sí, código no",
            entrada.get("admite_codigo") is False
            and entrada.get("llaves_registradas") == 1,
            "ofrecer el campo del código mandaría a teclear algo que no existe",
        )

        r = c.post("/api/mfa/ingresar", json={
            "testigo": entrada["testigo"], "codigo": "123456",
        })
        verificar(
            "Presentar un código en una cuenta sin aplicación se rechaza",
            r.status_code == 409,
            "la puerta del código no queda abierta por no estar a la vista",
        )



        print("\n── La pantalla pregunta los métodos, no los supone ─────────────────")

        # Al sistema se entra por dos puertas: con contraseña y volviendo de Microsoft. La
        # segunda sólo entregaba el testigo, así que la pantalla creía que la cuenta no tenía
        # llaves y pedía un código que la persona no tiene. Preguntar funciona por las dos.
        entrada2 = c.post("/api/auth/ingresar", json={
            "usuario": settings.ADMIN_USUARIO, "clave": CLAVE_OPERATIVA,
        }).json()
        m = c.post("/api/mfa/metodos", json={"testigo": entrada2["testigo"]})
        verificar(
            "Con sólo el testigo se sabe con qué puede acreditarse la cuenta",
            m.status_code == 200 and m.json()["llaves"] >= 1,
            f"código: {m.json()['codigo']} · llaves: {m.json()['llaves']}",
        )
        verificar(
            "Y el mensaje que se muestra corresponde al método real",
            "llave" in m.json()["mensaje"].lower(),
            m.json()["mensaje"],
        )
        verificar(
            "Un testigo inválido no obtiene nada",
            c.post("/api/mfa/metodos", json={"testigo": "inventado"}).status_code == 401,
        )


        print("\n── La sesión que entrega la llave es la misma que la del código ────")

        # Esto se escapó y llegó a producción: el endpoint construía la respuesta sin el
        # usuario ni los permisos. La llave firmaba, la sesión se emitía y todo moría al
        # serializar, con un 500 que no explicaba nada. Comparar la FORMA de las dos
        # respuestas lo habría atajado, porque son la misma puerta.
        import inspect as _inspeccionar

        from app.modules.auth.schemas import SesionSalida as _Sesion
        from app.modules.mfa import router as _mfa

        _exigidos = {
            nombre for nombre, campo in _Sesion.model_fields.items() if campo.is_required()
        }
        _fuente = _inspeccionar.getsource(_mfa.ingresar_con_llave)
        _faltan = [c for c in _exigidos if f"{c}=" not in _fuente]
        verificar(
            "El ingreso con llave arma la sesión con todos los campos obligatorios",
            not _faltan,
            " · ".join(_faltan) or f"{len(_exigidos)} campos: " + ", ".join(sorted(_exigidos)),
        )
        verificar(
            "Y la pantalla recibe con qué dibujar el menú",
            "permisos=" in _fuente and "usuario=" in _fuente,
            "sin permisos, quien entra con la llave no vería ninguna sección",
        )

        print("\n── El administrador puede retirar una llave perdida ────────────────")

        # Sin esta vía, quien pierde su única llave queda encerrado fuera de su cuenta: para
        # registrar una nueva hay que estar dentro, y para entrar hacía falta la perdida.
        panel = c.get("/api/mfa/usuarios", headers=auth).json()
        suyo = next(u for u in panel["usuarios"] if u["usuario_id"] == 1)
        verificar(
            "El panel del administrador muestra las llaves de cada cuenta",
            len(suyo["llaves"]) == 1,
            "sin esto vería «sin segundo factor» a quien sí lo tiene",
        )
        verificar(
            "Y cuenta como protegida a quien sólo tiene llave",
            panel["resumen"]["con_segundo_factor"] >= 1
            and panel["resumen"]["sin_segundo_factor"] == 0,
            "es lo que el sistema exige de verdad desde que la llave basta",
        )

        r = c.request("DELETE", "/api/mfa/usuarios/1/llaves", headers=auth)
        verificar("El administrador retira las llaves de una cuenta",
                  r.status_code == 200 and r.json()["retiradas"] == 1)
        verificar(
            "Y se le avisa si con eso la deja sólo con contraseña",
            r.json()["sin_segundo_factor"] is True and r.json()["aviso"],
            "tiene que saberlo en ese momento, no en la próxima revisión de accesos",
        )
        verificar(
            "Queda constancia de quién lo hizo",
            any("retiraron" in (a["descripcion"] or "")
                for a in c.get("/api/auditoria", headers=auth,
                               params={"entidad": "llave_seguridad"}).json()["filas"]),
            "no se pide confirmación del titular —no puede darla— así que la garantía es "
            "la pista de auditoría",
        )

        r = c.request("DELETE", "/api/mfa/usuarios/1/llaves", headers=auth)
        verificar("Retirar llaves de una cuenta que no tiene se rechaza",
                  r.status_code == 404)

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} de {cuenta} verificaciones fallaron:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {cuenta} verificaciones de llaves de seguridad pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
