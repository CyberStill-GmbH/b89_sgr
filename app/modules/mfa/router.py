"""
Rutas del segundo factor de autenticación (/api/mfa).

Tres grupos, con reglas distintas:

**El propio.** Cada persona configura y retira su segundo factor. No hace falta permiso
especial: es su cuenta.

**El segundo paso del ingreso.** Sin sesión, porque todavía no hay ninguna: se presenta el
testigo que devolvió el primer paso y el código de la aplicación.

**El administrativo.** Ver quién tiene el factor activo y revocarlo. Exige
`usuario:administrar`, y existe para el caso que ocurre de verdad: alguien cambió de teléfono, o
lo perdió, y necesita volver a configurarlo. Sin esta vía, la única salida sería intervenir la
base de datos.
"""
from __future__ import annotations

import io
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import settings
from app.core.deps import DbSession, UsuarioActual, requiere
from app.core.red import ip_de_origen
from app.core.tasa import LimitePorOrigen
from app.domain.models import SegundoFactor, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.auth import service as auth_svc
from app.modules.mfa import llaves as llaves_svc
from app.modules.mfa import service as svc

router = APIRouter(prefix="/api/mfa", tags=["Segundo factor"])


class CodigoEntrada(BaseModel):
    codigo: str = Field(
        min_length=6, max_length=20,
        description="Los seis dígitos que muestra la aplicación, o un código de recuperación",
    )


class SegundoPasoEntrada(BaseModel):
    testigo: str = Field(min_length=10, max_length=200,
                         description="El que devolvió el primer paso del ingreso")
    codigo: str = Field(min_length=6, max_length=20)
    solo_cookie: bool = False


class RevocacionEntrada(BaseModel):
    motivo: str | None = Field(
        default=None, max_length=500,
        description="Por qué se revoca. Queda en la pista de auditoría.",
    )


def _ip(request: Request) -> str | None:
    return ip_de_origen(request)


# Límite de intentos del SEGUNDO FACTOR por cuenta (CWE-307). El límite por IP ya existe, pero
# no frena a un atacante distribuido que, con la contraseña ya acertada, tantee el código de
# seis dígitos desde muchas direcciones dentro de la vida del testigo. Este contador, por
# cuenta, cierra esa vía: agotado, la reautenticación con contraseña debe empezar de nuevo.
LIMITE_2FA = LimitePorOrigen(maximo=8, ventana_segundos=180, nombre="mfa")


# ═════════════════════════════════════════════════════════════════════════════
# El segundo factor propio
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/mi-estado", summary="Cómo está mi segundo factor")
def mi_estado(db: DbSession, usuario: UsuarioActual) -> dict:
    """
    El estado del segundo factor de quien pregunta, sin exponer el secreto.

    El secreto solo se entrega una vez, en el momento de configurarlo. Después no hay forma de
    recuperarlo: si se pierde el dispositivo, se revoca y se configura de nuevo.
    """
    estado = svc.estado_de(db, usuario)
    return {
        **estado,
        "como_funciona": [
            "Necesitas una aplicación autenticadora en el teléfono: Microsoft Authenticator, "
            "Google Authenticator, Authy, 1Password o Bitwarden sirven.",
            "La aplicación genera un código de seis dígitos que cambia cada treinta segundos. "
            "No necesita internet: el código se calcula con la hora del dispositivo.",
            "Al ingresar, el sistema te pedirá ese código después de la contraseña.",
        ],
        "digitos": svc.DIGITOS,
        "periodo_segundos": svc.PERIODO_SEGUNDOS,
    }


@router.post("/preparar", summary="Generar el secreto para configurar la aplicación")
def preparar(request: Request, db: DbSession, usuario: UsuarioActual) -> dict:
    """
    Genera el secreto y devuelve lo necesario para configurar la aplicación.

    **El segundo factor todavía no queda activo.** Se activa al confirmar con un código válido,
    que es la prueba de que la aplicación quedó bien configurada. Sin ese paso, un error al
    escanear dejaría a la persona fuera de su cuenta.

    Los códigos de recuperación se devuelven **una sola vez**: se guardan como hash, así que
    después no hay forma de recuperarlos, ni para un administrador.
    """
    factor, codigos = svc.preparar(db, usuario)
    uri = svc.uri_de_configuracion(usuario, factor.secreto)

    auditoria.registrar(
        db, usuario=usuario, accion="configurar", entidad="segundo_factor",
        descripcion=(
            "Se generó un secreto de segundo factor. Queda pendiente de confirmar con un "
            "código: hasta entonces no se exige al ingresar."
        ),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()

    return {
        "uri": uri,
        "secreto": factor.secreto,
        "secreto_legible": svc.secreto_legible(factor.secreto),
        "codigos_de_respaldo": codigos,
        "digitos": svc.DIGITOS,
        "periodo_segundos": svc.PERIODO_SEGUNDOS,
        "pasos": [
            "Abre tu aplicación autenticadora y elige añadir una cuenta.",
            "Escanea el código QR. Si no puedes escanearlo, elige escribir la clave a mano y "
            "usa el texto que aparece debajo.",
            "Escribe acá el código de seis dígitos que muestre la aplicación para confirmar.",
        ],
        "advertencia_codigos": (
            "Guarda los códigos de recuperación en un sitio seguro antes de continuar. Son tu "
            "única salida si pierdes el teléfono, sirven una sola vez, y no se pueden volver a "
            "consultar: solo se guardan cifrados."
        ),
    }


@router.get("/qr.svg", include_in_schema=False)
def codigo_qr(db: DbSession, usuario: UsuarioActual) -> Response:
    """
    Código QR del secreto pendiente de confirmar, en SVG.

    Se genera en el servidor y no se cachea. Solo funciona mientras el secreto esté sin
    confirmar: una vez activo, el QR ya no se sirve, porque sería una forma de volver a obtener
    una credencial que ya se entregó.
    """
    factor = svc.factor_de(db, usuario.id)
    if factor is None or not factor.secreto or factor.confirmado:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No hay ningún segundo factor pendiente de confirmar para esta cuenta.",
        )

    try:
        import qrcode
        import qrcode.image.svg
    except ImportError:  # pragma: no cover
        # Se dice exactamente qué falta y cómo resolverlo. Un «no se pudo generar» deja a quien
        # lo lee sin saber si es un fallo del sistema, de su navegador o de su instalación, y
        # esta es la causa habitual: la biblioteca se añadió a las dependencias después de que
        # la instalación se hiciera.
        raise HTTPException(
            status.HTTP_501_NOT_IMPLEMENTED,
            {
                "error": "Falta la biblioteca que genera los códigos QR.",
                "detalles": [
                    "Se añadió a las dependencias después de que se hiciera esta instalación, "
                    "así que hay que instalarla una vez.",
                    "Con el sistema detenido y el entorno activado, ejecuta: "
                    "pip install qrcode==8.2",
                    "Mientras tanto puedes configurar la aplicación escribiendo la clave a "
                    "mano: es exactamente equivalente a escanear el código.",
                ],
                "falta_dependencia": "qrcode",
                "comando": "pip install qrcode==8.2",
            },
        ) from None

    imagen = qrcode.make(
        svc.uri_de_configuracion(usuario, factor.secreto),
        image_factory=qrcode.image.svg.SvgPathImage,
        box_size=11,
        border=2,
    )
    memoria = io.BytesIO()
    imagen.save(memoria)
    return Response(
        content=memoria.getvalue(),
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/confirmar", summary="Activar el segundo factor")
def confirmar(
    datos: CodigoEntrada, request: Request, db: DbSession, usuario: UsuarioActual
) -> dict:
    """Comprueba un código y activa el segundo factor. Desde acá se exige al ingresar."""
    factor = svc.confirmar(db, usuario, datos.codigo)
    auditoria.registrar(
        db, usuario=usuario, accion="configurar", entidad="segundo_factor",
        descripcion=(
            "Se activó el segundo factor de autenticación con una aplicación autenticadora. "
            f"Quedan {factor.codigos_disponibles} códigos de recuperación sin usar."
        ),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": "Segundo factor activado. La próxima vez que ingreses te pedirá el código.",
        "codigos_de_respaldo_disponibles": factor.codigos_disponibles,
    }


@router.delete("/mi-factor", summary="Retirar mi segundo factor")
def retirar_propio(
    request: Request, db: DbSession, usuario: UsuarioActual
) -> dict:
    """
    Retira el segundo factor de la propia cuenta.

    Se admite sin pedir el código: quien está dentro ya demostró su identidad al ingresar, y
    exigirlo dejaría sin salida a alguien que cambió de teléfono estando con la sesión abierta.
    """
    factor = svc.factor_de(db, usuario.id)
    if factor is None or not factor.secreto:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Tu cuenta no tiene segundo factor configurado."
        )
    svc.revocar(db, factor, por=usuario.usuario, motivo="Retirado por el propio usuario")
    auditoria.registrar(
        db, usuario=usuario, accion="configurar", entidad="segundo_factor",
        descripcion="Se retiró el segundo factor de la propia cuenta.",
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {"mensaje": "Segundo factor retirado. Puedes configurarlo de nuevo cuando quieras."}


# ═════════════════════════════════════════════════════════════════════════════
# El segundo paso del ingreso — sin sesión, porque todavía no existe
# ═════════════════════════════════════════════════════════════════════════════


@router.post("/ingresar", summary="Segundo paso del ingreso: presentar el código")
def segundo_paso(
    datos: SegundoPasoEntrada, request: Request, response: Response, db: DbSession
) -> Any:
    """
    Completa el ingreso presentando el código del segundo factor.

    El testigo lo devuelve el primer paso y solo se obtiene habiendo acertado la contraseña. No
    se consume al fallar el código: quien se equivoca al teclear debe poder reintentar sin
    volver a escribir la contraseña.

    Se admite también un código de recuperación, y la bitácora distingue cuál se usó: entrar con
    un código de recuperación significa que alguien perdió el acceso a su dispositivo, y eso
    conviene que se vea en la pista de auditoría.
    """
    from app.modules.auth.router import LIMITE_INGRESO, _salida
    from app.modules.auth.schemas import SesionSalida

    origen = _ip(request)
    LIMITE_INGRESO.registrar(origen)

    usuario_id = svc.PENDIENTES.resolver(datos.testigo)
    if usuario_id is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            {
                "error": "El ingreso caducó.",
                "detalles": [
                    "Pasó demasiado tiempo entre la contraseña y el código. Vuelve a empezar.",
                ],
            },
        )

    usuario = db.get(Usuario, usuario_id)
    if usuario is None or not usuario.activo:
        svc.PENDIENTES.cerrar(datos.testigo)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "La cuenta no está disponible.")

    # Límite de intentos del código por cuenta, antes de comprobarlo (CWE-307).
    LIMITE_2FA.registrar(f"mfa:{usuario_id}")
    request.state.usuario_intentado = usuario.usuario
    via = svc.validar_al_ingresar(db, usuario, datos.codigo)
    LIMITE_2FA.perdonar(f"mfa:{usuario_id}")  # un acierto no consume la cuota
    svc.PENDIENTES.cerrar(datos.testigo)

    # Con el código validado se emite la sesión. Se pide sin volver a comprobar el segundo
    # factor, porque es justo lo que se acaba de comprobar.
    _, token, sesion = auth_svc.emitir_sesion(
        db, usuario, ip=origen, agente=request.headers.get("User-Agent"),
        via_segundo_factor=via,
    )
    response.set_cookie(
        "sgr_sesion", token, httponly=True, samesite="lax",
        secure=settings.COOKIE_SECURE, max_age=settings.TOKEN_MINUTES * 60, path="/",
    )
    LIMITE_INGRESO.perdonar(origen)
    request.state.usuario = usuario

    salida = SesionSalida(
        token=None if datos.solo_cookie else token,
        expira_en=sesion.expira_en,
        debe_cambiar_clave=usuario.debe_cambiar_clave,
        usuario=_salida(usuario),
        permisos=sorted(usuario.permisos),
    )
    resultado = salida.model_dump()
    resultado["via_segundo_factor"] = via
    factor = svc.factor_de(db, usuario.id)
    if via == "respaldo" and factor is not None:
        resultado["aviso"] = (
            "Entraste con un código de recuperación, que ya quedó gastado. Te quedan "
            f"{factor.codigos_disponibles}. Si perdiste el teléfono, configura el segundo "
            "factor de nuevo desde tu perfil."
        )
    return resultado


# ═════════════════════════════════════════════════════════════════════════════
# Control administrativo
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/usuarios", summary="Quién tiene segundo factor")
def listar(db: DbSession, _: Usuario = Depends(requiere("usuario:administrar"))) -> dict:
    """
    El estado del segundo factor de todas las cuentas.

    Se expone para poder responder a la pregunta que hace una auditoría —qué proporción de las
    cuentas con permisos de escritura tiene segundo factor— sin recorrer una por una.
    """
    from app.domain.models import LlaveSeguridad

    usuarios = list(db.execute(select(Usuario).order_by(Usuario.usuario)).scalars().all())
    factores = {
        f.usuario_id: f
        for f in db.execute(select(SegundoFactor)).scalars().all()
    }
    # Las llaves cuentan como segundo factor desde que una llave registrada obliga a
    # presentarla. Sin mostrarlas acá, el administrador vería «sin segundo factor» a alguien
    # que sí lo tiene, y la respuesta a la auditoría saldría mal.
    llaves: dict[int, list] = {}
    for ll in db.execute(select(LlaveSeguridad)).scalars().all():
        llaves.setdefault(ll.usuario_id, []).append(ll)

    filas = []
    for u in usuarios:
        f = factores.get(u.id)
        filas.append({
            "usuario_id": u.id,
            "usuario": u.usuario,
            "nombre": u.nombre,
            "activo": u.activo,
            "roles": [r.nombre for r in (u.roles or [])],
            "llaves": [
                {"id": ll.id, "nombre": ll.nombre, "ultimo_uso": ll.ultimo_uso}
                for ll in llaves.get(u.id, [])
            ],
            "segundo_factor": {
                "activo": bool(f and f.vigente),
                "pendiente_de_confirmar": bool(f and f.secreto and not f.confirmado),
                "confirmado_en": f.confirmado_en if f else None,
                "ultimo_uso": f.ultimo_uso if f else None,
                "codigos_de_respaldo_disponibles": f.codigos_disponibles if f else 0,
                "revocado_en": f.revocado_en if f else None,
                "revocado_por": f.revocado_por if f else None,
            },
        })

    # «Protegida» es tener CUALQUIERA de los dos, que es lo que el sistema exige de verdad.
    activos = sum(
        1 for x in filas if x["segundo_factor"]["activo"] or x["llaves"]
    )
    return {
        "usuarios": filas,
        "resumen": {
            "total": len(filas),
            "con_segundo_factor": activos,
            "sin_segundo_factor": len(filas) - activos,
            "pendientes_de_confirmar": sum(
                1 for x in filas if x["segundo_factor"]["pendiente_de_confirmar"]
            ),
        },
        "con_llave": sum(1 for x in filas if x["llaves"]),
        "nota": (
            "Revocar el segundo factor de alguien le permite volver a configurarlo desde su "
            "perfil. Es lo que corresponde cuando cambió de teléfono o lo perdió. Retirar "
            "sus llaves es lo equivalente cuando perdió la llave física: sin esto, quien "
            "pierde su única llave no puede entrar ni puede registrar otra, porque para "
            "registrarla hay que estar dentro."
        ),
    }


@router.delete("/usuarios/{usuario_id}", summary="Revocar el segundo factor de una cuenta")
def revocar(
    usuario_id: int,
    datos: RevocacionEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    """
    Retira el segundo factor de otra cuenta, para que pueda configurarlo de nuevo.

    Es la vía prevista para el caso que ocurre de verdad: alguien cambió de teléfono o lo perdió
    y ya gastó sus códigos de recuperación. Sin esto, la única salida sería intervenir la base
    de datos.

    **Queda anotado con el motivo y con quién lo hizo.** Revocar un segundo factor debilita el
    acceso de esa cuenta hasta que se vuelva a configurar, así que la constancia importa: es
    exactamente el movimiento que alguien haría para tomar una cuenta ajena.
    """
    objetivo = db.get(Usuario, usuario_id)
    if objetivo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el usuario indicado.")

    factor = svc.factor_de(db, objetivo.id)
    if factor is None or not factor.secreto:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"La cuenta «{objetivo.usuario}» no tiene segundo factor configurado.",
        )

    svc.revocar(
        db, factor, por=autor.usuario,
        motivo=datos.motivo or "Revocado por administración, sin motivo indicado",
    )
    # Las sesiones abiertas de esa cuenta se cierran: si el segundo factor se revoca porque el
    # dispositivo se perdió, dejar viva una sesión abierta desde ese dispositivo no tendría
    # sentido.
    cerradas = auth_svc.revocar_sesiones(db, objetivo.id)

    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="segundo_factor",
        entidad_id=objetivo.id,
        descripcion=(
            f"Se revocó el segundo factor de «{objetivo.usuario}» ({objetivo.nombre}). "
            f"Motivo: {datos.motivo or 'no indicado'}. Se cerraron {cerradas} sesión(es) "
            "abiertas de esa cuenta. Podrá configurarlo de nuevo desde su perfil."
        ),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()

    return {
        "mensaje": f"Se revocó el segundo factor de «{objetivo.usuario}».",
        "sesiones_cerradas": cerradas,
        "nota": (
            "La persona puede configurarlo de nuevo desde su perfil. Hasta que lo haga, su "
            "cuenta entra solo con contraseña."
        ),
    }


# ═════════════════════════════════════════════════════════════════════════════
# Llaves de seguridad (WebAuthn / FIDO2)
# ═════════════════════════════════════════════════════════════════════════════


class LlaveRegistro(BaseModel):
    nombre: str = Field(default="Llave de seguridad", max_length=200)
    respuesta: dict


class LlaveIngreso(BaseModel):
    testigo: str
    respuesta: dict
    solo_cookie: bool = False


@router.get("/llaves", summary="Mis llaves de seguridad")
def mis_llaves(request: Request, db: DbSession, usuario: UsuarioActual) -> dict:
    disponible, motivo = llaves_svc.disponible(request)
    metodos = svc.metodos_de(db, usuario)
    return {
        "disponible": disponible,
        "motivo": motivo,
        # La pantalla necesita saber si la cuenta tiene además aplicación autenticadora: sin
        # eso, el aviso al retirar la última llave no puede decir con qué se queda la cuenta.
        "tiene_codigo": metodos["codigo"],
        "llaves": [
            {
                "id": ll.id, "nombre": ll.nombre, "aaguid": ll.aaguid,
                "transportes": ll.transportes, "creada_en": ll.creado_en,
                "ultimo_uso": ll.ultimo_uso,
            }
            for ll in llaves_svc.llaves_de(db, usuario.id)
        ],
    }


@router.post("/llaves/registro/inicio", summary="Empezar a registrar una llave")
def iniciar_registro_llave(
    request: Request, db: DbSession, usuario: UsuarioActual
) -> dict:
    return llaves_svc.opciones_de_registro(db, usuario, request)


@router.post("/llaves/registro", status_code=201, summary="Terminar de registrar una llave")
def terminar_registro_llave(
    datos: LlaveRegistro, request: Request, db: DbSession, usuario: UsuarioActual
) -> dict:
    llave = llaves_svc.registrar(db, usuario, request, datos.respuesta, datos.nombre)
    auditoria.registrar(
        db, usuario=usuario, accion="crear", entidad="llave_seguridad", entidad_id=llave.id,
        descripcion=(
            f"Se registró la llave de seguridad «{llave.nombre}» como segundo factor. "
            f"El servidor guarda sólo la clave pública."
        ),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(llave)
    return {"id": llave.id, "nombre": llave.nombre}


@router.delete("/llaves/{llave_id}", status_code=204, summary="Retirar una llave")
def retirar_llave(
    llave_id: int, request: Request, db: DbSession, usuario: UsuarioActual
) -> None:
    llave = llaves_svc.retirar(db, usuario, llave_id)
    auditoria.registrar(
        db, usuario=usuario, accion="eliminar", entidad="llave_seguridad",
        entidad_id=llave_id,
        descripcion=f"Se retiró la llave de seguridad «{llave.nombre}».",
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()


@router.post("/llaves/desafio", summary="Reto para ingresar con llave")
def desafio_llave(datos: dict, request: Request, db: DbSession) -> dict:
    """
    Se pide con el testigo del primer paso, no con la sesión: quien llega acá acertó la
    contraseña y todavía no tiene sesión, que es el momento exacto del segundo factor.
    """
    usuario_id = svc.PENDIENTES.resolver(datos.get("testigo", ""))
    if usuario_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "El ingreso caducó.")
    usuario = db.get(Usuario, usuario_id)
    if usuario is None or not usuario.activo:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "La cuenta no está disponible.")
    return llaves_svc.opciones_de_ingreso(db, usuario, request)


@router.post("/llaves/ingresar", summary="Ingresar con la llave de seguridad")
def ingresar_con_llave(
    datos: LlaveIngreso, request: Request, response: Response, db: DbSession
) -> Any:
    """
    Segundo paso del ingreso, con llave en vez de código.

    Es la misma puerta que `/verificar`: cambia lo que se presenta, no lo que se obtiene. Por
    eso emite la sesión igual y consume el testigo igual; duplicar la emisión en dos sitios
    habría sido la forma de que una de las dos se quedara sin algún control.
    """
    from app.modules.auth.router import LIMITE_INGRESO, _salida
    from app.modules.auth.schemas import SesionSalida

    origen = _ip(request)
    LIMITE_INGRESO.registrar(origen)

    usuario_id = svc.PENDIENTES.resolver(datos.testigo)
    if usuario_id is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            {
                "error": "El ingreso caducó.",
                "detalles": ["Pasó demasiado tiempo desde la contraseña. Vuelve a empezar."],
            },
        )
    usuario = db.get(Usuario, usuario_id)
    if usuario is None or not usuario.activo:
        svc.PENDIENTES.cerrar(datos.testigo)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "La cuenta no está disponible.")

    request.state.usuario_intentado = usuario.usuario
    llave = llaves_svc.verificar_ingreso(db, usuario, request, datos.respuesta)
    svc.PENDIENTES.cerrar(datos.testigo)

    _, token, sesion = auth_svc.emitir_sesion(
        db, usuario, ip=origen, agente=request.headers.get("User-Agent"),
        via_segundo_factor="llave",
    )
    auditoria.registrar(
        db, usuario=usuario, accion="ingresar", entidad="llave_seguridad",
        entidad_id=llave.id,
        descripcion=f"Ingreso verificado con la llave de seguridad «{llave.nombre}».",
        origen_ip=origen, confirmar=False,
    )
    response.set_cookie(
        "sgr_sesion", token, httponly=True, samesite="lax",
        secure=settings.COOKIE_SECURE, max_age=settings.TOKEN_MINUTES * 60, path="/",
    )
    LIMITE_INGRESO.perdonar(origen)
    request.state.usuario = usuario
    db.commit()

    # La MISMA respuesta que el ingreso con código: la pantalla necesita el usuario y sus
    # permisos para dibujar el menú, y sin ellos no tiene con qué arrancar. Faltaban los dos,
    # así que la llave firmaba, la sesión se emitía y todo moría al construir la respuesta.
    salida = SesionSalida(
        token=None if datos.solo_cookie else token,
        expira_en=sesion.expira_en,
        debe_cambiar_clave=usuario.debe_cambiar_clave,
        usuario=_salida(usuario),
        permisos=sorted(usuario.permisos),
    )
    resultado = salida.model_dump()
    resultado["via_segundo_factor"] = "llave"
    resultado["llave"] = {"id": llave.id, "nombre": llave.nombre}
    return resultado


@router.delete("/usuarios/{usuario_id}/llaves", summary="Retirar las llaves de una cuenta")
def retirar_llaves_de(
    usuario_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
    llave_id: int | None = None,
) -> dict:
    """
    Retira una llave concreta, o todas si no se indica cuál.

    Es la salida cuando alguien pierde su llave física. Sin esto no había ninguna: para
    registrar una llave nueva hay que estar dentro, y para entrar hacía falta la llave
    perdida. La persona quedaba encerrada fuera de su propia cuenta.

    NO se pide confirmación del titular a propósito: quien perdió la llave, por definición,
    no puede acreditarse con ella. La garantía es que el administrador queda nombrado en la
    pista de auditoría, que es donde se responde por esto.
    """
    from app.domain.models import LlaveSeguridad

    objetivo = db.get(Usuario, usuario_id)
    if objetivo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe esa cuenta.")

    consulta = select(LlaveSeguridad).where(LlaveSeguridad.usuario_id == usuario_id)
    if llave_id is not None:
        consulta = consulta.where(LlaveSeguridad.id == llave_id)
    objetivos = list(db.execute(consulta).scalars().all())
    if not objetivos:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Esa cuenta no tiene llaves registradas."
        )

    nombres = [ll.nombre for ll in objetivos]
    for ll in objetivos:
        db.delete(ll)
    db.flush()

    # Si al retirarlas la cuenta se queda sin ningún segundo factor, se dice: el administrador
    # está dejando una cuenta con sola contraseña y tiene que saberlo en ese momento, no
    # descubrirlo en la próxima revisión de accesos.
    quedan = svc.metodos_de(db, objetivo)
    sin_factor = not quedan["codigo"] and not quedan["llaves"]

    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="llave_seguridad",
        entidad_id=usuario_id,
        descripcion=(
            f"Se retiraron {len(objetivos)} llave(s) de {objetivo.usuario}: "
            + ", ".join(nombres)
            + ("... La cuenta queda SIN segundo factor, sólo con contraseña."
               if sin_factor else ".")
        ),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "retiradas": len(objetivos),
        "sin_segundo_factor": sin_factor,
        "aviso": (
            f"{objetivo.nombre} queda sólo con contraseña. Pídele que configure la "
            "aplicación autenticadora o registre una llave nueva en cuanto entre."
            if sin_factor else None
        ),
    }


@router.post("/metodos", summary="Con qué puede acreditarse quien está a medio ingresar")
def metodos_pendiente(datos: dict, db: DbSession) -> dict:
    """
    Los métodos de la cuenta, a partir del testigo del primer paso.

    La pantalla lo pregunta acá en vez de fiarse de lo que devolvió el primer paso, porque al
    sistema se entra por dos puertas: con contraseña, que sí devolvía los métodos, y volviendo
    de Microsoft, que sólo devolvía el testigo. Por esa segunda puerta la pantalla creía que
    la cuenta no tenía llaves y pedía un código que la persona no tiene.

    No revela nada que quien llega acá no sepa ya: para tener un testigo válido hubo que
    acreditar la identidad en el primer paso.
    """
    usuario_id = svc.PENDIENTES.resolver(datos.get("testigo", ""))
    if usuario_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "El ingreso caducó.")
    usuario = db.get(Usuario, usuario_id)
    if usuario is None or not usuario.activo:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "La cuenta no está disponible.")

    metodos = svc.metodos_de(db, usuario)
    return {
        # Se devuelve de QUÉ cuenta se habla. Parece redundante —quien llega ya se acreditó—
        # pero no lo es: una llave pertenece a la cuenta, no al equipo, y cuando alguien entra
        # a veces con su usuario local y a veces por Microsoft está usando DOS cuentas sin
        # darse cuenta. Verlo en pantalla convierte media hora de desconcierto en un vistazo.
        "cuenta": usuario.usuario,
        "codigo": metodos["codigo"],
        "llaves": metodos["llaves"],
        "mensaje": (
            "Escribe el código de seis dígitos de tu aplicación autenticadora."
            if metodos["codigo"] else "Acredítate con tu llave de seguridad."
        ),
    }
