"""
Lógica de acceso: autenticación con bloqueo por intentos fallidos, emisión y revocación
de sesiones, y administración de contraseñas conforme a la política institucional.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.core.database import ahora
from app.core.tasa import BloqueoSimulado
from app.domain.models import IntentoAcceso, Rol, Sesion, Usuario
from app.modules.auditoria import service as auditoria

# Reproduce el bloqueo para cuentas inexistentes, de modo que las respuestas sean idénticas
# a las de una cuenta real y el texto no delate cuáles existen.
BLOQUEO_INEXISTENTES = BloqueoSimulado(
    maximo=settings.MAX_INTENTOS_FALLIDOS,
    bloqueo_minutos=settings.BLOQUEO_MINUTOS,
)


def _texto_bloqueada(minutos: int) -> str:
    """
    Aviso de cuenta bloqueada, idéntico exista o no la cuenta.

    Deliberadamente NO cuenta los minutos que faltan. Los dos caminos —una cuenta real y el
    bloqueo simulado de una inexistente— arrancan su cuenta atrás en instantes distintos, y una
    diferencia de milisegundos bastaba para que uno dijera «14 minutos» y el otro «15»: un
    oráculo estrecho, pero oráculo. Enunciar la regla en lugar del tiempo restante es igual de
    útil para quien se quedó fuera, y no delata nada.
    """
    return (
        "La cuenta está bloqueada temporalmente. El bloqueo dura "
        f"{minutos} minutos contados desde el último intento fallido."
    )


def _texto_intentos(restantes: int) -> str:
    """Mensaje de credenciales incorrectas, idéntico exista o no la cuenta."""
    return "Usuario o contraseña incorrectos. " + (
        f"Te queda {restantes} intento antes del bloqueo temporal."
        if restantes == 1
        else f"Te quedan {restantes} intentos antes del bloqueo temporal."
    )


# ─────────────────────────────────────────────────────────────────────────────
# Autenticación
# ─────────────────────────────────────────────────────────────────────────────


class SegundoFactorRequerido(Exception):
    """
    Las credenciales son correctas pero falta el código del segundo factor.

    Se señala con una excepción y no con un valor de retorno para que sea imposible ignorarla
    por descuido: un llamador que no la contemple falla de forma ruidosa, en lugar de emitir una
    sesión completa sin haber pedido el segundo factor.
    """

    def __init__(self, usuario: Usuario) -> None:
        self.usuario = usuario
        super().__init__("Se requiere el segundo factor de autenticación.")


def autenticar(
    db: Session,
    nombre_usuario: str,
    clave: str,
    ip: str | None = None,
    agente: str | None = None,
    segundo_factor_pendiente: bool = True,
) -> tuple[Usuario, str, Sesion]:
    """
    Valida credenciales y emite una sesión.

    Aplica bloqueo temporal tras `MAX_INTENTOS_FALLIDOS` y registra todo intento,
    exitoso o no, en la bitácora de accesos.
    """
    nombre_usuario = (nombre_usuario or "").strip()
    # La comparación no distingue mayúsculas. Los nombres se guardan en minúsculas, pero una
    # instalación anterior puede tener alguno con mayúsculas, y quien escribe «Admin» busca
    # la cuenta «admin».
    nombre_usuario = (nombre_usuario or "").strip()
    usuario = db.execute(
        select(Usuario).where(func.lower(Usuario.usuario) == nombre_usuario.lower())
    ).scalar_one_or_none()

    # La política de acceso se lee de los parámetros del sistema, no de la configuración fija:
    # el responsable de seguridad la ajusta desde Administración y surte efecto en el siguiente
    # intento, sin editar archivos ni reiniciar el servicio.
    from app.modules.catalogos.service import valor_de_acceso

    maximo_intentos = valor_de_acceso(db, "max_intentos_fallidos")
    minutos_bloqueo = valor_de_acceso(db, "bloqueo_minutos")

    def rechazar(motivo: str, mensaje: str, codigo: int = status.HTTP_401_UNAUTHORIZED):
        db.add(
            IntentoAcceso(
                usuario_texto=nombre_usuario or "(vacío)",
                exitoso=False,
                motivo=motivo,
                origen_ip=ip,
                agente=(agente or "")[:255] or None,
            )
        )
        db.commit()
        raise HTTPException(codigo, mensaje)

    # Mensaje genérico ante usuario inexistente o clave incorrecta: no se revela cuál falló.
    #
    # El mensaje por sí solo no basta. Si se rechazara aquí sin más, la respuesta llegaría en
    # unos milisegundos, mientras que con un usuario existente el sistema calcula PBKDF2 con
    # 240 000 iteraciones y tarda cerca de 180. Esa diferencia permite enumerar cuentas
    # válidas midiendo el tiempo, sin necesidad de acertar ninguna contraseña (CWE-208).
    #
    # Verificar contra un hash señuelo iguala el costo de las dos ramas.
    if usuario is None:
        # Se verifica contra el señuelo para igualar el TIEMPO de respuesta, y se responde con
        # el mismo texto y el mismo código que recibiría una cuenta real: si el mensaje
        # difiriera, la diferencia revelaría en el primer intento si el usuario existe, y el
        # trabajo de igualar los tiempos no serviría de nada.
        security.verificar_clave(clave, security.hash_senuelo())

        if BLOQUEO_INEXISTENTES.minutos_de_bloqueo_restantes(nombre_usuario or "") is not None:
            rechazar(
                "usuario inexistente — figura bloqueado",
                _texto_bloqueada(minutos_bloqueo),
                status.HTTP_403_FORBIDDEN,
            )

        BLOQUEO_INEXISTENTES.ajustar(maximo_intentos, minutos_bloqueo)
        restantes = BLOQUEO_INEXISTENTES.registrar_fallo(nombre_usuario or "")
        if restantes == 0:
            rechazar(
                "usuario inexistente — bloqueo simulado",
                f"Demasiados intentos fallidos. La cuenta se bloqueó por "
                f"{minutos_bloqueo} minutos.",
                status.HTTP_403_FORBIDDEN,
            )
        rechazar("usuario inexistente", _texto_intentos(restantes))

    if usuario.esta_bloqueado:
        rechazar("usuario bloqueado", _texto_bloqueada(minutos_bloqueo), status.HTTP_403_FORBIDDEN)

    if not usuario.activo:
        rechazar(
            "usuario inactivo",
            "La cuenta está desactivada. Contacta al administrador del sistema.",
            status.HTTP_403_FORBIDDEN,
        )

    if not security.verificar_clave(clave, usuario.clave_hash):
        usuario.intentos_fallidos += 1
        restantes = maximo_intentos - usuario.intentos_fallidos
        if restantes <= 0:
            usuario.bloqueado_hasta = ahora() + timedelta(minutes=minutos_bloqueo)
            usuario.intentos_fallidos = 0
            db.add(usuario)
            rechazar(
                "clave incorrecta — bloqueo aplicado",
                f"Demasiados intentos fallidos. La cuenta se bloqueó por "
                f"{minutos_bloqueo} minutos.",
                status.HTTP_403_FORBIDDEN,
            )
        db.add(usuario)
        rechazar("clave incorrecta", _texto_intentos(restantes))

    # Una contraseña temporal de restablecimiento caduca aunque no se use: viaja por correo, y
    # un mensaje que queda en un buzón no debería seguir sirviendo para entrar semanas después.
    from app.domain.models import ClaveTemporal

    temporal = db.execute(
        select(ClaveTemporal).where(ClaveTemporal.usuario_id == usuario.id)
    ).scalar_one_or_none()
    if temporal is not None and temporal.vencida:
        rechazar(
            "contraseña temporal vencida",
            {
                "error": "La contraseña temporal ya venció.",
                "detalles": [
                    "Las contraseñas temporales de un restablecimiento valen poco tiempo a "
                    "propósito. Pide otra desde «¿Olvidaste tu contraseña?».",
                ],
            },
            status.HTTP_403_FORBIDDEN,
        )

    # ── Credenciales correctas ───────────────────────────────────────────────
    #
    # Acá terminan las comprobaciones de contraseña. Si la cuenta tiene segundo factor, el
    # ingreso NO se completa: el llamador recibe el usuario sin sesión y pide el código. Se
    # comprueba en este punto y no antes porque anunciar que una cuenta tiene segundo factor
    # sin haber validado la contraseña revelaría qué cuentas existen.
    from app.modules.mfa import service as mfa_svc

    if segundo_factor_pendiente and mfa_svc.exige_segundo_factor(db, usuario):
        usuario.intentos_fallidos = 0
        usuario.bloqueado_hasta = None
        db.add(usuario)
        db.add(IntentoAcceso(
            usuario_texto=usuario.usuario, exitoso=False,
            motivo="clave correcta — pendiente de segundo factor",
            origen_ip=ip, agente=(agente or "")[:255] or None,
        ))
        db.commit()
        raise SegundoFactorRequerido(usuario)

    usuario.intentos_fallidos = 0
    usuario.bloqueado_hasta = None
    usuario.ultimo_acceso = ahora()

    # Si el hash está en el formato anterior, sin la pimienta del servidor, se reemplaza
    # ahora que la contraseña en claro está disponible. Es el único momento en que se puede
    # hacer sin pedirle nada al usuario.
    if security.requiere_rehash(usuario.clave_hash):
        usuario.clave_hash = security.hashear_clave(clave)

    if _clave_vencida(usuario):
        usuario.debe_cambiar_clave = True

    return emitir_sesion(db, usuario, ip=ip, agente=agente)


def emitir_sesion(
    db: Session,
    usuario: Usuario,
    ip: str | None = None,
    agente: str | None = None,
    via_segundo_factor: str | None = None,
    via_directorio: bool = False,
) -> tuple[Usuario, str, Sesion]:
    """
    Emite la sesión de un usuario cuya identidad ya se comprobó.

    Está separada de `autenticar` porque el ingreso con segundo factor ocurre en dos peticiones:
    la primera valida la contraseña y la segunda el código. Sin esta separación, la segunda
    tendría que repetir la comprobación de la contraseña —que no tiene— o duplicar el código
    de creación de sesión, que es peor.

    **No comprueba credenciales.** Quien la llama debe haberlo hecho: es la razón por la que no
    es pública en la API y solo se invoca desde los dos caminos de ingreso.
    """
    from app.modules.catalogos.service import valor_de_acceso

    usuario.ultimo_acceso = ahora()

    token = security.generar_token()
    sesion = Sesion(
        usuario_id=usuario.id,
        huella=security.huella_token(token),
        expira_en=ahora() + timedelta(
            minutes=valor_de_acceso(db, "sesion_maxima_minutos")),
        origen_ip=ip,
        agente=(agente or "")[:255] or None,
    )
    db.add_all(
        [
            usuario,
            sesion,
            IntentoAcceso(
                usuario_texto=usuario.usuario, exitoso=True, origen_ip=ip,
                motivo=(f"segundo factor por {via_segundo_factor}"
                        if via_segundo_factor
                        else ("directorio corporativo" if via_directorio else None)),
                agente=(agente or "")[:255] or None,
            ),
        ]
    )
    auditoria.registrar(
        db,
        usuario=usuario,
        accion="acceder",
        entidad="sesion",
        descripcion=(
            ("Inicio de sesión con la cuenta corporativa (Microsoft Entra ID). La identidad "
             "y la contraseña las validó Microsoft; el sistema comprobó además que la persona "
             "siguiera en el grupo autorizado.")
            if via_directorio and not via_segundo_factor
            else "Inicio de sesión."
            if not via_segundo_factor
            else ("Inicio de sesión con segundo factor" + (
                " (código de la aplicación)." if via_segundo_factor == "aplicacion"
                else " mediante un CÓDIGO DE RECUPERACIÓN: la persona no tuvo acceso a su "
                     "aplicación autenticadora."))
        ),
        origen_ip=ip,
        confirmar=False,
    )
    db.commit()
    db.refresh(sesion)
    return usuario, token, sesion


def _clave_vencida(usuario: Usuario) -> bool:
    if settings.PASSWORD_DIAS_VIGENCIA <= 0:
        return False
    limite = usuario.clave_actualizada_en + timedelta(days=settings.PASSWORD_DIAS_VIGENCIA)
    return ahora() > limite


def cerrar_sesion(db: Session, token: str, usuario: Usuario | None = None) -> None:
    sesion = db.execute(
        select(Sesion).where(Sesion.huella == security.huella_token(token))
    ).scalar_one_or_none()
    if sesion:
        sesion.revocada = True
        db.add(sesion)
        auditoria.registrar(
            db, usuario=usuario, accion="cerrar_sesion", entidad="sesion",
            entidad_id=sesion.id, descripcion="Cierre de sesión.", confirmar=False,
        )
        db.commit()


def revocar_sesiones(
    db: Session, usuario_id: int, excepto_huella: str | None = None
) -> int:
    """
    Cierra las sesiones vigentes de un usuario. Devuelve cuántas revocó.

    `excepto_huella` conserva una sesión, que se usa al cambiar la propia contraseña: cierra
    las demás sin expulsar a quien está haciendo el cambio.
    """
    condiciones = [Sesion.usuario_id == usuario_id, Sesion.revocada == False]
    if excepto_huella:
        condiciones.append(Sesion.huella != excepto_huella)
    resultado = db.execute(
        update(Sesion).where(*condiciones).values(revocada=True)
    )
    db.commit()
    return resultado.rowcount or 0


def purgar_sesiones_expiradas(db: Session) -> int:
    """Marca como revocadas las sesiones ya vencidas. Pensada para el vigilante periódico."""
    resultado = db.execute(
        update(Sesion)
        .where(Sesion.revocada == False, Sesion.expira_en < ahora())
        .values(revocada=True)
    )
    db.commit()
    return resultado.rowcount or 0


# ─────────────────────────────────────────────────────────────────────────────
# Contraseñas
# ─────────────────────────────────────────────────────────────────────────────


def establecer_clave(
    db: Session, usuario: Usuario, clave_nueva: str, exigir_cambio: bool = False
) -> None:
    """Asigna una contraseña validándola contra la política institucional."""
    fallas = security.validar_politica(
        clave_nueva, minimo=settings.PASSWORD_MIN_LEN, usuario=usuario.usuario
    )
    if fallas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": "La contraseña no cumple la política de seguridad.", "detalles": fallas},
        )
    usuario.clave_hash = security.hashear_clave(clave_nueva)
    usuario.clave_actualizada_en = ahora()
    usuario.debe_cambiar_clave = exigir_cambio

    # Al definir una contraseña propia, la anotación de temporal deja de tener sentido: si se
    # conservara, la cuenta seguiría figurando con una temporal a punto de vencer.
    if not exigir_cambio:
        from app.domain.models import ClaveTemporal

        pendiente = db.execute(
            select(ClaveTemporal).where(ClaveTemporal.usuario_id == usuario.id)
        ).scalar_one_or_none()
        if pendiente is not None:
            db.delete(pendiente)
    db.add(usuario)


def cambiar_clave_propia(
    db: Session, usuario: Usuario, clave_actual: str, clave_nueva: str
) -> None:
    if not security.verificar_clave(clave_actual, usuario.clave_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La contraseña actual no es correcta.")
    if security.verificar_clave(clave_nueva, usuario.clave_hash):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "La nueva contraseña debe ser distinta de la actual."
        )
    establecer_clave(db, usuario, clave_nueva, exigir_cambio=False)
    auditoria.registrar(
        db, usuario=usuario, accion="editar", entidad="usuario", entidad_id=usuario.id,
        descripcion="El usuario cambió su propia contraseña.", confirmar=False,
    )
    db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Roles
# ─────────────────────────────────────────────────────────────────────────────


def asignar_roles(db: Session, usuario: Usuario, ids_rol: list[int]) -> None:
    if not ids_rol:
        usuario.roles = []
        return
    roles = db.execute(select(Rol).where(Rol.id.in_(ids_rol))).scalars().all()
    encontrados = {r.id for r in roles}
    faltantes = sorted(set(ids_rol) - encontrados)
    if faltantes:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"No existen los roles con identificador: {faltantes}."
        )
    usuario.roles = list(roles)


def validar_permisos(permisos: list[str]) -> None:
    desconocidos = sorted(set(permisos) - set(security.PERMISOS))
    if desconocidos:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Se indicaron permisos que no existen en el catálogo.",
                "desconocidos": desconocidos,
            },
        )
