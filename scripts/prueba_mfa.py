"""
Prueba del segundo factor de autenticación.

Se comprueban tres cosas distintas: que el algoritmo sea el del estándar —contra los vectores
oficiales del RFC 6238, no contra lo que este código produzca—, que el ciclo de vida no deje a
nadie fuera de su propia cuenta, y que la revocación administrativa exista y quede registrada.

Uso:  PYTHONPATH=. python scripts/prueba_mfa.py
"""
from __future__ import annotations

import base64
import sys

from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.router import LIMITE_INGRESO
from app.modules.mfa import service as mfa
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
    print("\n── El algoritmo es el del estándar, no una versión propia ───────────")

    # Vectores del RFC 6238, apéndice B. Se comprueban contra la especificación y no contra lo
    # que este código produzca: una implementación consistente consigo misma pero equivocada
    # generaría códigos que ninguna aplicación autenticadora reconoce.
    secreto_rfc = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    oficiales = {
        59: "287082", 1111111109: "081804", 1111111111: "050471",
        1234567890: "005924", 2000000000: "279037",
    }
    calculados = {t: mfa.codigo_actual(secreto_rfc, t) for t in oficiales}
    verificar(
        "Los cinco vectores de prueba del RFC 6238 coinciden",
        calculados == oficiales,
        ", ".join(f"t={t}→{v}" for t, v in list(calculados.items())[:3]) + "…"
        if calculados == oficiales else f"difieren: {calculados}",
    )
    verificar(
        "Los parámetros son los que asumen las aplicaciones autenticadoras",
        mfa.DIGITOS == 6 and mfa.PERIODO_SEGUNDOS == 30 and mfa.ALGORITMO == "SHA1",
        f"{mfa.DIGITOS} dígitos · {mfa.PERIODO_SEGUNDOS} s · {mfa.ALGORITMO}",
    )

    secreto = mfa.generar_secreto()
    verificar(
        "El secreto se genera con 160 bits, como recomienda el RFC 4226",
        len(base64.b32decode(secreto + "=" * (-len(secreto) % 8))) == 20,
        f"{len(secreto)} caracteres en base32",
    )

    print("\n── Tolerancia de reloj: ni rígida ni laxa ───────────────────────────")

    import time as _t

    momento = _t.time()
    aceptados = {
        desvio: mfa.verificar_codigo(
            secreto, mfa.codigo_actual(secreto, momento + desvio), None, momento
        ) is not None
        for desvio in (-90, -60, -30, 0, 30, 60, 90)
    }
    verificar(
        "Se admite medio minuto de desfase en cada dirección",
        aceptados[-30] and aceptados[0] and aceptados[30],
        "un reloj de teléfono ligeramente desviado no deja a nadie fuera",
    )
    verificar(
        "Y no más: un minuto de desfase se rechaza",
        not aceptados[-60] and not aceptados[60] and not aceptados[90],
        "ampliar la ventana debilitaría el control",
    )

    print("\n── Un código no se puede reutilizar ────────────────────────────────")

    codigo = mfa.codigo_actual(secreto)
    primero = mfa.verificar_codigo(secreto, codigo, None)
    verificar("Un código válido se acepta", primero is not None)
    verificar(
        "Y el mismo código ya no se acepta después",
        mfa.verificar_codigo(secreto, codigo, primero) is None,
        "quien lo viera por encima del hombro no podría usarlo en su ventana de 30 segundos",
    )

    for basura in ("", "12345", "1234567", "abcdef", "12 34 56"):
        if mfa.verificar_codigo(secreto, basura) is not None:
            verificar(f"Se rechaza «{basura}»", False)
            break
    else:
        verificar("Se rechaza cualquier cosa que no sean seis dígitos", True,
                  "vacío, corto, largo, letras")

    print("\n── Códigos de recuperación ─────────────────────────────────────────")

    visibles, hashes = mfa.generar_codigos_respaldo()
    verificar(
        "Se generan ocho códigos de recuperación",
        len(visibles) == len(hashes) == 8,
        f"ejemplo: {visibles[0]}",
    )
    verificar(
        "Se guardan como hash, no en claro",
        all(v.replace("-", "") not in h for v, h in zip(visibles, hashes))
        and all(h.startswith("pbkdf2") for h in hashes),
        "ni un administrador puede volver a leerlos",
    )
    verificar(
        "Sin caracteres que se confundan al leerlos a mano",
        not any(c in "01OIL" for c in "".join(visibles)),
        "se apuntan en papel y se teclean cuando alguien ya se quedó fuera",
    )

    with TestClient(app) as c:
        try:
            auth = ingresar_admin(c)
        except RuntimeError as error:
            print(f"  {error}")
            return 1

        roles = {x["nombre"]: x["id"] for x in c.get("/api/admin/roles", headers=auth).json()}

        print("\n── Configurar el factor no lo activa todavía ───────────────────────")

        estado = c.get("/api/mfa/mi-estado", headers=auth).json()
        verificar(
            "Una cuenta nueva no tiene segundo factor",
            estado["activo"] is False and estado["configurado"] is False,
        )

        prep = c.post("/api/mfa/preparar", headers=auth).json()
        secreto_admin = prep["secreto"]
        respaldo_admin = prep["codigos_de_respaldo"]
        verificar(
            "Al prepararlo se entrega la dirección otpauth, el secreto y los códigos",
            prep["uri"].startswith("otpauth://totp/")
            and "secret=" in prep["uri"]
            and len(respaldo_admin) == 8,
            prep["secreto_legible"],
        )
        verificar(
            "La dirección incluye el emisor dos veces, que es lo que esperan las aplicaciones",
            prep["uri"].count("B89") >= 2,
            "sin ambos, algunas aplicaciones muestran la cuenta sin nombre",
        )

        # La biblioteca del QR se añadió a las dependencias después de las primeras
        # instalaciones. Se comprueba que esté declarada Y presente: si falta, el sistema debe
        # degradarse con un mensaje que diga qué instalar, no con un «no se pudo».
        import importlib.util
        from pathlib import Path as _R

        declarada = any(
            l.strip().startswith("qrcode==")
            for l in _R("requirements.txt").read_text().splitlines()
        )
        instalada = importlib.util.find_spec("qrcode") is not None
        verificar(
            "La biblioteca del código QR está declarada en las dependencias",
            declarada,
            "sin esto, una instalación nueva no la traería",
        )
        verificar(
            "Y está instalada en este entorno",
            instalada,
            "si falta, la pantalla explica qué ejecutar en lugar de fallar sin motivo"
            if instalada else "ejecuta: pip install qrcode==8.2",
        )

        qr = c.get("/api/mfa/qr.svg", headers=auth)
        verificar(
            "El código QR se sirve como SVG y sin cachear",
            qr.status_code == 200
            and qr.headers["content-type"] == "image/svg+xml"
            and qr.headers.get("Cache-Control") == "no-store",
            f"{len(qr.content):,} bytes",
        )

        LIMITE_INGRESO.reiniciar()
        sin_confirmar = c.post("/api/auth/ingresar", json={
            "usuario": "admin", "clave": CLAVE_OPERATIVA,
        }).json()
        verificar(
            "Mientras no se confirme, el ingreso NO pide el código",
            sin_confirmar.get("segundo_factor_requerido") is not True,
            "un error al escanear no puede dejar a nadie fuera de su cuenta",
        )

        print("\n── Confirmar lo activa ─────────────────────────────────────────────")

        errado = c.post("/api/mfa/confirmar", headers=auth, json={"codigo": "000000"})
        verificar(
            "Un código errado no activa el factor y explica qué revisar",
            errado.status_code == 422
            and "hora del teléfono" in str(errado.json()["error"]["detalles"]),
            "un reloj desviado es la causa más frecuente",
        )

        bueno = c.post("/api/mfa/confirmar", headers=auth,
                       json={"codigo": mfa.codigo_actual(secreto_admin)})
        verificar(
            "Con un código válido se activa",
            bueno.status_code == 200
            and c.get("/api/mfa/mi-estado", headers=auth).json()["activo"] is True,
            bueno.json().get("mensaje", "")[:46],
        )

        qr_cerrado = c.get("/api/mfa/qr.svg", headers=auth)
        verificar(
            "Y el código QR deja de servirse: la credencial ya se entregó",
            qr_cerrado.status_code == 404,
            "no debe haber una segunda forma de obtener el secreto",
        )

        print("\n── El ingreso pasa a tener dos pasos ───────────────────────────────")

        def codigo_fresco() -> str:
            """Código de la ventana siguiente: cada uno sirve una sola vez."""
            return mfa.codigo_en(secreto_admin, mfa.contador_actual() + 1)

        LIMITE_INGRESO.reiniciar()
        primer_paso = c.post("/api/auth/ingresar", json={
            "usuario": "admin", "clave": CLAVE_OPERATIVA,
        })
        d1 = primer_paso.json()
        verificar(
            "El primer paso pide el código y no emite sesión",
            primer_paso.status_code == 200
            and d1.get("segundo_factor_requerido") is True
            and "token" not in d1
            and "sgr_sesion" not in primer_paso.headers.get("set-cookie", ""),
            "ni token ni cookie hasta presentar el código",
        )
        verificar(
            "Y entrega un testigo que ata el segundo paso al primero",
            len(d1.get("testigo", "")) > 20,
            "sin él, cualquiera podría saltarse la contraseña enviando solo un código",
        )

        testigo = d1["testigo"]
        malo = c.post("/api/mfa/ingresar", json={"testigo": testigo, "codigo": "123456"})
        verificar(
            "Un código errado en el segundo paso se rechaza",
            malo.status_code == 401,
            f"HTTP {malo.status_code}",
        )
        segundo = c.post("/api/mfa/ingresar",
                         json={"testigo": testigo, "codigo": codigo_fresco()})
        verificar(
            "Pero el testigo sigue vivo: quien se equivoca al teclear puede reintentar",
            segundo.status_code == 200,
            "no hay que volver a escribir la contraseña",
        )
        verificar(
            "Con el código correcto se completa el ingreso",
            segundo.json().get("via_segundo_factor") == "aplicacion"
            and bool(segundo.json().get("token")),
        )
        gastado = c.post("/api/mfa/ingresar",
                         json={"testigo": testigo, "codigo": codigo_fresco()})
        verificar(
            "Y el testigo se consume: no sirve para una segunda sesión",
            gastado.status_code == 401,
        )

        verificar(
            "Un testigo inventado no abre nada",
            c.post("/api/mfa/ingresar", json={
                "testigo": "x" * 40, "codigo": codigo_fresco(),
            }).status_code == 401,
        )

        print("\n── Códigos de recuperación en el ingreso ───────────────────────────")

        LIMITE_INGRESO.reiniciar()
        t = c.post("/api/auth/ingresar", json={
            "usuario": "admin", "clave": CLAVE_OPERATIVA}).json()["testigo"]
        con_respaldo = c.post("/api/mfa/ingresar",
                              json={"testigo": t, "codigo": respaldo_admin[0]})
        verificar(
            "Un código de recuperación permite entrar",
            con_respaldo.status_code == 200
            and con_respaldo.json().get("via_segundo_factor") == "respaldo",
            "es la salida cuando alguien perdió el teléfono",
        )
        verificar(
            "Y se avisa de cuántos quedan",
            "quedan 7" in str(con_respaldo.json().get("aviso", "")),
            str(con_respaldo.json().get("aviso", ""))[:58],
        )

        LIMITE_INGRESO.reiniciar()
        t = c.post("/api/auth/ingresar", json={
            "usuario": "admin", "clave": CLAVE_OPERATIVA}).json()["testigo"]
        verificar(
            "El mismo código de recuperación no sirve dos veces",
            c.post("/api/mfa/ingresar",
                   json={"testigo": t, "codigo": respaldo_admin[0]}).status_code == 401,
        )

        print("\n── Control administrativo ──────────────────────────────────────────")

        creado = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "gestor.factor", "nombre": "Gestor con segundo factor",
            "clave": CLAVE, "roles": [roles["Gestor de Riesgos"]],
            "debe_cambiar_clave": False,
        }).json()
        LIMITE_INGRESO.reiniciar()
        gestor = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "gestor.factor", "clave": CLAVE}).json()["token"]}
        p = c.post("/api/mfa/preparar", headers=gestor).json()
        c.post("/api/mfa/confirmar", headers=gestor,
               json={"codigo": mfa.codigo_actual(p["secreto"])})

        panel = c.get("/api/mfa/usuarios", headers=auth).json()
        verificar(
            "El panel muestra quién tiene el factor activo y quién no",
            panel["resumen"]["con_segundo_factor"] == 2
            and panel["resumen"]["total"] == len(panel["usuarios"]),
            f"{panel['resumen']['con_segundo_factor']} de {panel['resumen']['total']}",
        )
        verificar(
            "Sin exponer el secreto de nadie",
            "secreto" not in str(panel),
            "el panel sirve para decidir, no para obtener credenciales",
        )

        verificar(
            "Un perfil sin permiso de administración no ve el panel",
            c.get("/api/mfa/usuarios", headers=gestor).status_code == 403,
        )
        verificar(
            "Ni puede revocar el factor de otra cuenta",
            c.request("DELETE", "/api/mfa/usuarios/1", headers=gestor,
                      json={}).status_code == 403,
            "revocar debilita el acceso de una cuenta: es administrativo",
        )

        revocacion = c.request("DELETE", f"/api/mfa/usuarios/{creado['id']}", headers=auth,
                               json={"motivo": "Cambió de teléfono y ya gastó sus códigos"})
        verificar(
            "Administración puede revocar el factor de una cuenta",
            revocacion.status_code == 200,
            revocacion.json().get("mensaje", ""),
        )
        verificar(
            "Y se cierran las sesiones abiertas de esa cuenta",
            revocacion.json().get("sesiones_cerradas", 0) >= 1,
            "si el dispositivo se perdió, una sesión abierta desde él no debe seguir viva",
        )

        LIMITE_INGRESO.reiniciar()
        tras = c.post("/api/auth/ingresar", json={"usuario": "gestor.factor", "clave": CLAVE})
        verificar(
            "Tras revocarlo, esa cuenta entra solo con contraseña",
            tras.status_code == 200
            and tras.json().get("segundo_factor_requerido") is not True,
            "podrá configurarlo de nuevo desde su perfil",
        )

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "segundo_factor"}).json()["filas"]
        verificar(
            "La revocación queda en la pista de auditoría con su motivo",
            any("Cambió de teléfono" in (x["descripcion"] or "") for x in asientos),
            "es el movimiento que alguien haría para tomar una cuenta ajena",
        )
        verificar(
            "Y entrar con un código de recuperación también queda anotado",
            any("CÓDIGO DE RECUPERACIÓN" in (x["descripcion"] or "")
                for x in c.get("/api/auditoria", headers=auth,
                               params={"entidad": "sesion"}).json()["filas"]),
            "significa que alguien no tuvo acceso a su aplicación autenticadora",
        )

        print("\n── Retirar el propio ───────────────────────────────────────────────")

        propio = c.delete("/api/mfa/mi-factor", headers=auth)
        verificar(
            "Cada persona puede retirar su propio segundo factor",
            propio.status_code == 200
            and c.get("/api/mfa/mi-estado", headers=auth).json()["activo"] is False,
            "quien está dentro ya demostró su identidad al ingresar",
        )
        verificar(
            "Y volver a configurarlo",
            c.post("/api/mfa/preparar", headers=auth).status_code == 200,
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones del segundo factor pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
