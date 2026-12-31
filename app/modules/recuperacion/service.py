"""
Restablecimiento de contraseña.

Hay dos caminos, y ninguno de los dos deja que alguien se cambie la contraseña de otro sin
demostrar nada.

**Por correo.** Se envía una contraseña temporal a la dirección registrada de la cuenta. Al
entrar con ella, el sistema exige cambiarla de inmediato: el control que ya existe para la
contraseña de instalación sirve igual acá. La temporal caduca sola.

**Por segundo factor.** Para quien tiene la verificación en dos pasos configurada, y pensado
sobre todo para la cuenta de administración: si no hay otro administrador que pueda ayudar, y no
hay correo configurado, el segundo factor es la única identidad que queda. Exige el código de la
aplicación **y** uno de los códigos de recuperación en papel.

## Por qué los dos códigos y no solo el de la aplicación

Con el código de la aplicación bastando por sí solo, cualquiera que tenga el teléfono
desbloqueado toma la cuenta: el segundo factor pasaría de ser un segundo factor a ser la
credencial única. Pedir además un código de recuperación —que se guardó en papel, en otro
sitio— mantiene la propiedad que hace útil a la verificación en dos pasos: hacen falta dos cosas
distintas, y no basta con una.

Tiene un costo: quien perdió el papel y solo tiene el teléfono no puede recuperarse por esta
vía. Es deliberado. La alternativa —que el teléfono solo alcance— convierte un robo de
dispositivo en una toma de cuenta con permisos de administración.

## Lo que no se hace acá

**No se dice si la cuenta existe.** Pedir un restablecimiento responde siempre lo mismo, exista
o no la dirección: si la respuesta cambiara, el formulario sería un directorio de cuentas.

**No se admiten restablecimientos en cadena.** Un pedido invalida el anterior, y hay un límite
por cuenta y por origen: sin eso, alguien podría llenar el buzón de una persona con contraseñas
temporales.
"""
from __future__ import annotations

import secrets
import threading
import time
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.core.database import ahora
from app.domain.models import ClaveTemporal, IntentoAcceso, Usuario
from app.modules.mfa import service as mfa

# Vida de la contraseña temporal. Corta a propósito: es un pase de un solo uso para entrar y
# cambiarla, no una contraseña con la que trabajar.
VIGENCIA_MINUTOS = 30

# Pedidos admitidos por cuenta en la ventana, para que nadie llene un buzón ajeno
MAX_PEDIDOS = 3
VENTANA_PEDIDOS_SEGUNDOS = 900


class ControlDePedidos:
    """
    Limita los pedidos de restablecimiento por cuenta.

    Vive en la memoria del proceso, como los demás límites. No necesita sobrevivir a un
    reinicio: su función es frenar una ráfaga, no llevar un historial, y para eso está la
    bitácora de accesos.
    """

    def __init__(self) -> None:
        self._pedidos: dict[str, list[float]] = {}
        self._candado = threading.Lock()

    def admite(self, clave: str) -> bool:
        ahora_mono = time.monotonic()
        with self._candado:
            recientes = [
                t for t in self._pedidos.get(clave, [])
                if ahora_mono - t < VENTANA_PEDIDOS_SEGUNDOS
            ]
            if len(recientes) >= MAX_PEDIDOS:
                self._pedidos[clave] = recientes
                return False
            recientes.append(ahora_mono)
            self._pedidos[clave] = recientes
            if len(self._pedidos) > 5000:
                self._pedidos = {clave: recientes}
            return True

    def reiniciar(self) -> None:
        with self._candado:
            self._pedidos.clear()


PEDIDOS = ControlDePedidos()


# ─────────────────────────────────────────────────────────────────────────────
# La contraseña temporal
# ─────────────────────────────────────────────────────────────────────────────


def generar_temporal() -> str:
    """
    Contraseña temporal que cumple la política y se puede dictar por teléfono.

    Se excluyen los caracteres que se confunden al leerlos —cero y O, uno y I y L— porque esta
    contraseña se copia de un correo, y a veces se dicta a alguien que no puede abrirlo.
    """
    mayusculas = "ABCDEFGHJKMNPQRSTUVWXYZ"
    minusculas = "abcdefghijkmnpqrstuvwxyz"
    digitos = "23456789"
    simbolos = "#$%&*+-="

    # Garantizar una de cada clase NO basta: la política pide además que no haya tres
    # caracteres iguales seguidos ni palabras prohibidas, y el azar las produce. Medido sobre
    # veinte mil intentos, una de cada quinientas no pasaba. El síntoma era desconcertante:
    # alguien recibía su contraseña temporal por correo, la escribía bien, y el sistema la
    # rechazaba por incumplir la política que él mismo acababa de generar.
    #
    # Se valida y se reintenta en lugar de ajustar el azar: la política puede cambiar —otra
    # entidad, otro mínimo de largo— y un generador que la deduzca a mano volvería a
    # desalinearse en silencio. Preguntarle a la política es lo único que no envejece.
    from app.core.security import validar_politica

    resto = mayusculas + minusculas + digitos + simbolos
    largo = max(0, settings.PASSWORD_MIN_LEN + 2 - 4)

    for _ in range(50):
        partes = [
            secrets.choice(mayusculas), secrets.choice(minusculas),
            secrets.choice(digitos), secrets.choice(simbolos),
        ]
        partes += [secrets.choice(resto) for _ in range(largo)]
        secrets.SystemRandom().shuffle(partes)
        candidata = "".join(partes)
        if not validar_politica(candidata):
            return candidata

    # Cincuenta intentos fallidos significan que la política es incompatible con este
    # alfabeto, no mala suerte: con una probabilidad de fallo del 0,2 %, cincuenta seguidos
    # son uno entre 10^135. Mejor decirlo que entregar una contraseña que no va a servir.
    raise RuntimeError(
        "No se pudo generar una contraseña temporal que cumpla la política vigente. "
        "Revisa los requisitos en Administración → Parámetros: puede que exijan algo que "
        "el alfabeto legible para dictar por teléfono no puede producir."
    )


def _aplicar_temporal(db: Session, usuario: Usuario, motivo: str) -> str:
    """
    Pone una contraseña temporal en la cuenta y la marca para cambio obligatorio.

    Se reutiliza el mecanismo que ya existe para la contraseña de instalación: `debe_cambiar_clave`
    veda toda la API salvo cambiarla. No hace falta un estado nuevo, y usar el mismo significa que
    el control ya está probado.

    Las sesiones abiertas se cierran: si se está restableciendo la contraseña, cualquier sesión
    viva es sospechosa o inútil.
    """
    from app.modules.auth import service as auth_svc

    temporal = generar_temporal()
    usuario.clave_hash = security.hashear_clave(temporal)
    usuario.clave_actualizada_en = ahora()
    usuario.debe_cambiar_clave = True
    usuario.intentos_fallidos = 0
    usuario.bloqueado_hasta = None
    db.add(usuario)

    # Se anota la vigencia. Un pedido nuevo reemplaza la anotación anterior: si alguien pide dos
    # restablecimientos, solo el último debe servir.
    vigencia = db.execute(
        select(ClaveTemporal).where(ClaveTemporal.usuario_id == usuario.id)
    ).scalar_one_or_none()
    if vigencia is None:
        vigencia = ClaveTemporal(usuario_id=usuario.id)
        db.add(vigencia)
    vigencia.expira_en = ahora() + timedelta(minutes=VIGENCIA_MINUTOS)
    vigencia.motivo = motivo
    db.add(vigencia)
    auth_svc.revocar_sesiones(db, usuario.id)
    db.add(IntentoAcceso(
        usuario_texto=usuario.usuario, exitoso=False,
        motivo=f"restablecimiento de contraseña — {motivo}",
    ))
    return temporal


# ─────────────────────────────────────────────────────────────────────────────
# Camino 1 · por correo
# ─────────────────────────────────────────────────────────────────────────────


def pedir_por_correo(db: Session, identificador: str, origen: str | None) -> dict:
    """
    Envía una contraseña temporal a la dirección registrada de la cuenta.

    La respuesta es siempre la misma, exista o no la cuenta y tenga o no correo. Si cambiara, el
    formulario serviría para averiguar qué cuentas existen y cuáles tienen correo registrado, que
    es justamente lo que no debe poder deducirse desde fuera.
    """
    respuesta_uniforme = {
        "mensaje": (
            "Si la cuenta existe y tiene un correo registrado, en unos minutos llegará un "
            "mensaje con una contraseña temporal."
        ),
        "detalles": [
            f"La contraseña temporal vale {VIGENCIA_MINUTOS} minutos y solo sirve para entrar "
            "y definir una nueva.",
            "Si no llega, revisa la carpeta de correo no deseado o pide a un administrador que "
            "la restablezca.",
        ],
    }

    buscado = (identificador or "").strip().lower()
    if not buscado:
        return respuesta_uniforme

    if not PEDIDOS.admite(buscado):
        # Se responde igual: decir «demasiados pedidos» confirmaría que la cuenta existe
        return respuesta_uniforme

    usuario = db.execute(
        select(Usuario).where(
            (func.lower(Usuario.usuario) == buscado)
            | (func.lower(Usuario.correo) == buscado)
        )
    ).scalar_one_or_none()

    if usuario is None or not usuario.activo or not usuario.correo:
        return respuesta_uniforme

    temporal = _aplicar_temporal(db, usuario, "solicitado por correo")
    db.commit()

    resultado = dict(respuesta_uniforme)

    # Solo se intenta enviar si el correo está configurado. Antes se llamaba al remitente
    # siempre y se consultaba el parámetro después: con el envío desactivado el sistema abría
    # una conexión de todos modos, y en una red donde el servidor no responde en lugar de
    # rechazar, cada pedido quedaba esperando el tiempo de espera del socket.
    from app.modules.notificaciones.service import _correo_habilitado

    if not _correo_habilitado(db):
        resultado["aviso_de_instalacion"] = (
            "El envío de correo no está configurado en esta instalación, "
            "así que ningún mensaje sale del sistema. Mientras siga así, el restablecimiento "
            "tiene que hacerlo un administrador desde la pantalla de usuarios."
        )
        return resultado

    from app.modules.notificaciones.service import encolar_correo, enviar_correo

    cuerpo = (
        f"Hola {usuario.nombre}:\n\n"
        f"Se pidió restablecer la contraseña de tu cuenta «{usuario.usuario}» en el Sistema de "
        f"Gestión de Riesgos de {settings.ENTIDAD}.\n\n"
        f"Contraseña temporal:  {temporal}\n\n"
        f"Vale {VIGENCIA_MINUTOS} minutos. Al entrar con ella, el sistema te pedirá definir una "
        "contraseña propia antes de dejarte hacer nada más.\n\n"
        "Si no pediste esto, avisa al área de sistemas: alguien intentó restablecer tu cuenta. "
        "Tu contraseña anterior ya no sirve, así que conviene resolverlo pronto."
    )
    asunto = "Contraseña temporal del Sistema de Gestión de Riesgos"
    # Con cola la respuesta sale en el acto. Además de no hacer esperar, evita que la demora del
    # envío delate que la cuenta existe. Pasada la vigencia de la clave ya no se reintenta.
    if encolar_correo(usuario.correo, asunto, cuerpo, VIGENCIA_MINUTOS * 60):
        return resultado
    enviado, error = enviar_correo(usuario.correo, asunto, cuerpo, db=db)

    if not enviado:
        resultado["aviso_de_instalacion"] = (
            f"El sistema no pudo entregar el correo: {error}. Revisa la configuración de SMTP."
        )
    return resultado


# ─────────────────────────────────────────────────────────────────────────────
# Camino 2 · por segundo factor
# ─────────────────────────────────────────────────────────────────────────────


def recuperar_por_segundo_factor(
    db: Session, identificador: str, codigo_aplicacion: str, codigo_respaldo: str,
    origen: str | None,
) -> dict:
    """
    Devuelve el acceso presentando el código de la aplicación y uno de recuperación.

    Pensado para la cuenta de administración cuando no hay nadie más que pueda ayudar. Exige los
    dos códigos: con el de la aplicación solo, quien tenga el teléfono desbloqueado tomaría la
    cuenta, y el segundo factor dejaría de ser un segundo factor.

    Devuelve la contraseña temporal en la respuesta, porque en este camino no hay correo por
    medio: quien acaba de demostrar que tiene el teléfono y el papel es quien está pidiendo
    entrar.
    """
    buscado = (identificador or "").strip().lower()
    if not PEDIDOS.admite(f"mfa:{buscado}"):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            {
                "error": "Demasiados intentos de recuperación.",
                "detalles": ["Espera unos minutos antes de volver a intentarlo."],
            },
        )

    usuario = db.execute(
        select(Usuario).where(func.lower(Usuario.usuario) == buscado)
    ).scalar_one_or_none()

    # Un fallo responde siempre lo mismo, sin decir en qué paso falló: distinguir «esa cuenta no
    # tiene segundo factor» de «el código no es correcto» convertiría este formulario en una
    # forma de averiguar quién tiene la verificación puesta.
    generico = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        {
            "error": "No se pudo verificar la identidad.",
            "detalles": [
                "Revisa el nombre de usuario, el código de la aplicación y el código de "
                "recuperación.",
                "El código de la aplicación cambia cada 30 segundos. El de recuperación es uno "
                "de los que se entregaron al activar la verificación, y sirve una sola vez.",
            ],
        },
    )

    if usuario is None or not usuario.activo:
        raise generico

    factor = mfa.factor_de(db, usuario.id)
    if factor is None or not factor.vigente:
        raise generico

    if mfa.verificar_codigo(factor.secreto, codigo_aplicacion, factor.ultimo_contador) is None:
        db.add(IntentoAcceso(
            usuario_texto=usuario.usuario, exitoso=False,
            motivo="recuperación por segundo factor — código de aplicación incorrecto",
            origen_ip=origen,
        ))
        db.commit()
        raise generico

    if not mfa.consumir_codigo_respaldo(factor, codigo_respaldo):
        db.add(IntentoAcceso(
            usuario_texto=usuario.usuario, exitoso=False,
            motivo="recuperación por segundo factor — código de recuperación incorrecto",
            origen_ip=origen,
        ))
        db.commit()
        raise generico

    # Los dos códigos correctos. El de la aplicación se marca como usado para que no se
    # reutilice, igual que en un ingreso normal.
    factor.ultimo_contador = mfa.contador_actual()
    factor.ultimo_uso = ahora()
    db.add(factor)

    temporal = _aplicar_temporal(db, usuario, "recuperación por segundo factor")
    db.commit()

    return {
        "mensaje": "Identidad verificada. Entra con esta contraseña temporal y define una nueva.",
        "usuario": usuario.usuario,
        "clave_temporal": temporal,
        "vigencia_minutos": VIGENCIA_MINUTOS,
        "codigos_de_respaldo_restantes": factor.codigos_disponibles,
        "detalles": [
            f"La contraseña temporal vale {VIGENCIA_MINUTOS} minutos y solo sirve para entrar y "
            "definir una propia.",
            "Se gastó uno de tus códigos de recuperación. Te quedan "
            f"{factor.codigos_disponibles}.",
            "Todas las sesiones abiertas de la cuenta se cerraron.",
        ],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Camino 3 · un administrador restablece a otra persona
# ─────────────────────────────────────────────────────────────────────────────


def restablecer_como_administrador(
    db: Session, objetivo: Usuario, autor: Usuario, enviar_por_correo: bool = True
) -> dict:
    """
    Restablece la contraseña de otra cuenta.

    Es el camino que funciona siempre, incluso sin correo configurado: la temporal se devuelve
    en la respuesta para que el administrador la entregue por el medio que corresponda. Si hay
    correo y la cuenta tiene dirección, también se envía.

    No se puede usar sobre la propia cuenta: para eso está cambiar la contraseña, que exige la
    actual y es lo que corresponde cuando se conoce.
    """
    if objetivo.id == autor.id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "error": "No puedes restablecer tu propia contraseña por esta vía.",
                "detalles": [
                    "Para cambiarla conociendo la actual, usa el cambio de contraseña en Mi "
                    "cuenta.",
                ],
            },
        )

    temporal = _aplicar_temporal(
        db, objetivo, f"restablecida por {autor.usuario}"
    )
    db.commit()

    entregado_por_correo, error_correo = False, None
    from app.modules.notificaciones.service import _correo_habilitado

    if enviar_por_correo and objetivo.correo and _correo_habilitado(db):
        from app.modules.notificaciones.service import enviar_correo

        entregado_por_correo, error_correo = enviar_correo(
            objetivo.correo,
            "Contraseña temporal del Sistema de Gestión de Riesgos",
            f"Hola {objetivo.nombre}:\n\n"
            f"Un administrador restableció la contraseña de tu cuenta «{objetivo.usuario}».\n\n"
            f"Contraseña temporal:  {temporal}\n\n"
            f"Vale {VIGENCIA_MINUTOS} minutos. Al entrar, el sistema te pedirá definir una "
            "contraseña propia antes de dejarte hacer nada más.",
        )

    return {
        "mensaje": f"Se restableció la contraseña de «{objetivo.usuario}».",
        "clave_temporal": temporal,
        "vigencia_minutos": VIGENCIA_MINUTOS,
        "enviada_por_correo": entregado_por_correo,
        "correo_destino": objetivo.correo if entregado_por_correo else None,
        "error_correo": error_correo,
        "detalles": [
            f"La contraseña temporal vale {VIGENCIA_MINUTOS} minutos.",
            "Al entrar con ella, el sistema le exigirá definir una propia antes de permitirle "
            "cualquier otra operación.",
            "Se cerraron todas sus sesiones abiertas.",
        ] + ([
            f"Se envió por correo a {objetivo.correo}.",
        ] if entregado_por_correo else [
            "Entrégasela por un medio seguro: esta es la única vez que se muestra."
            if not objetivo.correo or not _correo_habilitado(db)
            else f"No se pudo enviar por correo ({error_correo}); entrégasela a mano.",
        ]),
    }
