"""
Guardar una credencial en la base de datos sin dejarla legible.

El problema que resuelve
────────────────────────

Hay credenciales que tienen que poder configurarse desde la pantalla: la contraseña del buzón
de correo la cambia el área de sistemas cada tanto, y obligar a editar un archivo del servidor
y reiniciar el sistema cada vez es fricción que termina en que nadie la rote.

Pero una contraseña en claro dentro de la base es una contraseña que viaja en cada respaldo, en
cada exportación y en cada copia que alguien se lleva a un entorno de pruebas. Con la del buzón
de correo el daño es concreto: quien la tenga puede mandar correo **como la entidad**, que es
la mitad del trabajo de una campaña de suplantación contra sus propios empleados.

La solución es que la base no baste. La credencial se guarda cifrada con una clave que **no
está en la base**: se deriva de `SECRET_KEY`, que vive en el archivo `.env` del servidor. Quien
se lleve un respaldo se lleva un texto ilegible; hacen falta las dos cosas, y las dos cosas no
suelen estar en el mismo sitio.

Lo que esto NO es
─────────────────

No protege contra alguien que ya tiene el servidor entero: con la base y el `.env` en la mano,
la credencial se recupera. Nada guardado en un servidor que tiene que poder usar esa credencial
sin intervención humana puede protegerse de eso. Lo que se busca es que un respaldo perdido, un
volcado enviado por correo o una copia en un entorno de pruebas no entreguen la credencial, y
eso sí lo consigue.

Sobre la biblioteca
───────────────────

Se usa Fernet, de `cryptography`, en lugar de componer primitivas a mano. Cifrado autenticado,
nonce por mensaje y marca de tiempo, ya revisado por mucha más gente de la que revisará este
archivo. Si la biblioteca no está instalada, el sistema **sigue arrancando**: las credenciales
en base quedan deshabilitadas y se anuncia que hay que usar el archivo `.env`. Un sistema de
gestión de riesgos que no arranca por no poder guardar una contraseña de correo sería una
prioridad mal puesta.
"""
from __future__ import annotations

import base64
import hashlib
import logging

from app.core.config import settings

log = logging.getLogger("sgr.secretos")

try:  # pragma: no cover - depende del entorno de instalación
    from cryptography.fernet import Fernet, InvalidToken
    DISPONIBLE = True
except ImportError:  # pragma: no cover
    Fernet = None  # type: ignore[assignment]
    InvalidToken = Exception  # type: ignore[assignment]
    DISPONIBLE = False
    log.warning(
        "La biblioteca «cryptography» no está instalada. Las credenciales no se podrán "
        "guardar desde la pantalla; hay que ponerlas en el archivo .env. "
        "Para habilitarlo: pip install cryptography"
    )

# Marca que antecede a todo valor cifrado. Sirve para distinguirlo de un valor en claro que
# hubiera quedado de una versión anterior, y para que quien mire la tabla vea de un vistazo que
# eso no es un descuido sino un contenido cifrado a propósito.
PREFIJO = "cif$v1$"


class SecretoIlegible(Exception):
    """El valor guardado no se pudo descifrar con la clave actual."""


def _clave() -> bytes:
    """
    La clave de cifrado, derivada de `SECRET_KEY`.

    Se deriva y no se usa directamente porque `SECRET_KEY` es una frase escrita por una
    persona, de largo y entropía variables, y Fernet necesita exactamente 32 bytes. El
    contexto («correo-v1») separa esta clave de cualquier otro uso futuro de la misma pimienta:
    dos propósitos distintos no deben compartir clave, aunque nazcan del mismo secreto.
    """
    material = hashlib.pbkdf2_hmac(
        "sha256",
        settings.SECRET_KEY.encode("utf-8"),
        b"sgr$secretos$correo-v1",
        200_000,
    )
    return base64.urlsafe_b64encode(material)


def cifrar(valor: str) -> str:
    """Convierte una credencial en algo que un respaldo de la base no revela."""
    if not DISPONIBLE:
        raise SecretoIlegible(
            "No se puede guardar la credencial cifrada porque falta la biblioteca "
            "«cryptography». Instálala con «pip install cryptography» o configura la "
            "credencial en el archivo .env del servidor."
        )
    return PREFIJO + Fernet(_clave()).encrypt(valor.encode("utf-8")).decode("ascii")


def descifrar(guardado: str) -> str:
    """
    Recupera la credencial. Vacío si no hay nada guardado.

    Un valor que no se puede descifrar casi siempre significa una sola cosa: `SECRET_KEY`
    cambió, o la base se restauró en un servidor con otro `.env`. Se dice así, porque el
    mensaje genérico de la biblioteca —«InvalidToken»— no le sugiere a nadie que la causa fue
    editar una línea del archivo de configuración hace tres semanas.
    """
    if not guardado:
        return ""
    if not guardado.startswith(PREFIJO):
        # Valor en claro de una versión anterior. Se acepta para no romper una instalación en
        # marcha; se anota para que quede constancia de que conviene volver a guardarlo.
        log.warning("Se leyó una credencial sin cifrar. Vuelve a guardarla desde la pantalla.")
        return guardado
    if not DISPONIBLE:
        raise SecretoIlegible(
            "Hay una credencial cifrada guardada, pero falta la biblioteca «cryptography» "
            "para leerla. Instálala con «pip install cryptography»."
        )
    try:
        return Fernet(_clave()).decrypt(guardado[len(PREFIJO):].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise SecretoIlegible(
            "La credencial guardada no se puede descifrar con la configuración actual. "
            "Suele significar que SECRET_KEY cambió en el archivo .env, o que esta base de "
            "datos se restauró en un servidor distinto. Vuelve a escribir la credencial "
            "desde la pantalla."
        ) from exc
