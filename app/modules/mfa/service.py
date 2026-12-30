"""
Segundo factor de autenticación por aplicación autenticadora (TOTP).

Implementa el RFC 6238 con la biblioteca estándar —`hmac`, `hashlib`, `base64`— y no con una
dependencia externa. La razón no es evitar una biblioteca por gusto: el algoritmo son cuarenta
líneas, está especificado sin ambigüedad, y trae vectores de prueba oficiales que se comprueban
en cada ejecución de la suite. Una dependencia para esto añadiría superficie sin añadir
garantía, y el sistema tiene que funcionar sin conexión.

Compatible con Microsoft Authenticator, Google Authenticator, Authy, 1Password, Bitwarden y
cualquier aplicación que siga el estándar.

## Tres decisiones que conviene conocer

**El secreto no basta para activar el factor.** Al generarlo queda en estado *sin confirmar* y
el sistema no lo exige. Solo se activa cuando la persona escribe un código válido, lo que
demuestra que la aplicación quedó bien configurada. Sin ese paso, un error al escanear el código
QR dejaría a alguien fuera de su propia cuenta sin forma de entrar.

**Un código no se puede usar dos veces.** Un código TOTP vale treinta segundos, así que alguien
que lo viera —por encima del hombro, en una captura compartida— podría usarlo dentro de esa
ventana. Se guarda el contador del último código aceptado y no se admite ninguno igual o
anterior.

**Se toleran treinta segundos de desfase en cada dirección.** Los relojes de los teléfonos se
desvían, y rechazar un código correcto porque el reloj va un poco adelantado es una fuente de
llamadas al área de sistemas. Se admite la ventana anterior y la siguiente, que es la práctica
habitual; ampliar más debilitaría el control.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import threading
import time
from urllib.parse import quote

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.core.database import ahora
from app.domain.models import SegundoFactor, Usuario

# Parámetros del estándar. Son los que asumen todas las aplicaciones autenticadoras: cambiarlos
# obligaría a la persona a configurar la aplicación a mano en lugar de escanear el código.
DIGITOS = 6
PERIODO_SEGUNDOS = 30
ALGORITMO = "SHA1"

# Ventanas de desfase admitidas hacia atrás y hacia adelante
TOLERANCIA_VENTANAS = 1

CODIGOS_RESPALDO = 8
LONGITUD_CODIGO_RESPALDO = 10


# ─────────────────────────────────────────────────────────────────────────────
# El algoritmo
# ─────────────────────────────────────────────────────────────────────────────


def generar_secreto() -> str:
    """Secreto nuevo en base32, de 160 bits, que es lo que recomienda el RFC 4226."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _clave(secreto_b32: str) -> bytes:
    relleno = "=" * (-len(secreto_b32) % 8)
    try:
        return base64.b32decode(secreto_b32.upper() + relleno)
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "El secreto del segundo factor está corrupto. Revócalo y vuelve a configurarlo.",
        ) from error


def codigo_en(secreto_b32: str, contador: int) -> str:
    """Código de seis dígitos para un contador de tiempo dado."""
    mac = hmac.new(_clave(secreto_b32), struct.pack(">Q", contador), hashlib.sha1).digest()
    desplazamiento = mac[-1] & 0x0F
    truncado = struct.unpack(">I", mac[desplazamiento:desplazamiento + 4])[0] & 0x7FFFFFFF
    return str(truncado % (10 ** DIGITOS)).zfill(DIGITOS)


def contador_actual(momento: float | None = None) -> int:
    return int((momento if momento is not None else time.time()) // PERIODO_SEGUNDOS)


def codigo_actual(secreto_b32: str, momento: float | None = None) -> str:
    """El código que la aplicación autenticadora está mostrando ahora."""
    return codigo_en(secreto_b32, contador_actual(momento))


def verificar_codigo(
    secreto_b32: str, codigo: str, ultimo_contador: int | None = None,
    momento: float | None = None,
) -> int | None:
    """
    Comprueba un código y devuelve el contador con que encajó, o None si no encaja.

    La comparación es en tiempo constante: comparar cadenas con `==` cortocircuita en el primer
    carácter distinto, y esa diferencia de tiempo se puede medir para adivinar el código dígito
    a dígito.
    """
    limpio = re.sub(r"\D", "", codigo or "")
    if len(limpio) != DIGITOS:
        return None

    base = contador_actual(momento)
    for desvio in range(-TOLERANCIA_VENTANAS, TOLERANCIA_VENTANAS + 1):
        contador = base + desvio
        if ultimo_contador is not None and contador <= ultimo_contador:
            # Ya se usó un código de esta ventana o de una posterior: no se reutiliza
            continue
        if hmac.compare_digest(codigo_en(secreto_b32, contador), limpio):
            return contador
    return None


def uri_de_configuracion(usuario: Usuario, secreto_b32: str) -> str:
    """
    Dirección `otpauth://` que consumen las aplicaciones autenticadoras.

    El emisor aparece dos veces —en la etiqueta y como parámetro— porque las aplicaciones
    antiguas leen uno y las nuevas el otro, y sin ambos algunas muestran la cuenta sin nombre.
    """
    emisor = quote(settings.ENTIDAD, safe="")
    cuenta = quote(f"{usuario.usuario}", safe="")
    return (
        f"otpauth://totp/{emisor}:{cuenta}"
        f"?secret={secreto_b32}"
        f"&issuer={emisor}"
        f"&algorithm={ALGORITMO}"
        f"&digits={DIGITOS}"
        f"&period={PERIODO_SEGUNDOS}"
    )


def secreto_legible(secreto_b32: str) -> str:
    """El secreto en grupos de cuatro, para quien tenga que escribirlo a mano."""
    return " ".join(secreto_b32[i:i + 4] for i in range(0, len(secreto_b32), 4))


# ─────────────────────────────────────────────────────────────────────────────
# Códigos de recuperación
# ─────────────────────────────────────────────────────────────────────────────


def generar_codigos_respaldo() -> tuple[list[str], list[str]]:
    """
    Genera los códigos de recuperación y sus hashes.

    Devuelve (visibles, hashes). Los visibles se muestran **una sola vez**: se guardan como
    hash, igual que una contraseña, así que ni un administrador puede recuperarlos después. Si
    la persona los pierde, hay que generar otros.

    Se excluyen los caracteres que se confunden al leerlos a mano —cero y O, uno y I y L—
    porque estos códigos se apuntan en papel y se teclean bajo presión, cuando alguien ya se
    quedó fuera.
    """
    alfabeto = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    visibles, hashes = [], []
    for _ in range(CODIGOS_RESPALDO):
        crudo = "".join(secrets.choice(alfabeto) for _ in range(LONGITUD_CODIGO_RESPALDO))
        legible = f"{crudo[:5]}-{crudo[5:]}"
        visibles.append(legible)
        hashes.append(security.hashear_clave(crudo))
    return visibles, hashes


def _normalizar_respaldo(codigo: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (codigo or "").upper())


def consumir_codigo_respaldo(factor: SegundoFactor, codigo: str) -> bool:
    """
    Gasta un código de recuperación si es válido.

    El código consumido se reemplaza por una marca en lugar de borrarse de la lista, para que el
    conteo de cuántos quedaban siga siendo cierto y quede claro que se usó.
    """
    candidato = _normalizar_respaldo(codigo)
    if len(candidato) != LONGITUD_CODIGO_RESPALDO:
        return False

    restantes = list(factor.codigos_respaldo or [])
    for indice, guardado in enumerate(restantes):
        if guardado == "usado":
            continue
        if security.verificar_clave(candidato, guardado):
            restantes[indice] = "usado"
            factor.codigos_respaldo = restantes
            factor.codigos_usados = (factor.codigos_usados or 0) + 1
            return True
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Consulta y ciclo de vida
# ─────────────────────────────────────────────────────────────────────────────


def factor_de(db: Session, usuario_id: int) -> SegundoFactor | None:
    return db.execute(
        select(SegundoFactor).where(SegundoFactor.usuario_id == usuario_id)
    ).scalar_one_or_none()


def exige_segundo_factor(db: Session, usuario: Usuario) -> bool:
    """
    Si esta cuenta tiene que presentar algo más que la contraseña para entrar.

    Cuenta la aplicación autenticadora Y las llaves de seguridad. Mirar sólo la aplicación
    —como hacía antes— abría un agujero silencioso: quien registraba una llave y después
    retiraba el autenticador se quedaba entrando con sola contraseña, con una llave registrada
    que el sistema nunca le pedía. Peor que no tener segundo factor, porque la pantalla de la
    cuenta mostraba una llave activa y daba la sensación de estar protegido.

    La regla es la que cabe esperar: mientras haya UN método registrado, se exige.
    """
    factor = factor_de(db, usuario.id)
    if factor and factor.vigente:
        return True
    from app.modules.mfa import llaves as llaves_svc

    return bool(llaves_svc.llaves_de(db, usuario.id))


def metodos_de(db: Session, usuario: Usuario) -> dict:
    """Con qué puede acreditarse esta cuenta. Lo usa la pantalla para no ofrecer lo que no hay."""
    from app.modules.mfa import llaves as llaves_svc

    factor = factor_de(db, usuario.id)
    return {
        "codigo": bool(factor and factor.vigente),
        "llaves": len(llaves_svc.llaves_de(db, usuario.id)),
    }


def preparar(db: Session, usuario: Usuario) -> tuple[SegundoFactor, list[str]]:
    """
    Genera un secreto nuevo sin activarlo, y devuelve los códigos de recuperación.

    Si ya había uno sin confirmar, se reemplaza: alguien que empezó a configurarlo y lo dejó a
    medias debe poder volver a empezar sin pedir ayuda. Uno ya confirmado no se toca acá; para
    eso está la revocación.
    """
    factor = factor_de(db, usuario.id)
    if factor and factor.vigente:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "Esta cuenta ya tiene un segundo factor activo.",
                "detalles": [
                    "Para configurar otro dispositivo hay que revocar el actual primero. "
                    "Puedes hacerlo tú desde tu perfil, o pedirlo a un administrador.",
                ],
            },
        )

    visibles, hashes = generar_codigos_respaldo()
    if factor is None:
        factor = SegundoFactor(usuario_id=usuario.id)
        db.add(factor)

    factor.secreto = generar_secreto()
    factor.confirmado = False
    factor.confirmado_en = None
    factor.ultimo_contador = None
    factor.ultimo_uso = None
    factor.codigos_respaldo = hashes
    factor.codigos_usados = 0
    factor.revocado_en = None
    factor.revocado_por = None
    factor.motivo_revocacion = None
    db.flush()
    return factor, visibles


def confirmar(db: Session, usuario: Usuario, codigo: str) -> SegundoFactor:
    """
    Activa el segundo factor comprobando que la aplicación quedó bien configurada.

    Es el paso que evita el problema más común de esta función: alguien escanea mal el código,
    el sistema activa el factor de todos modos, y a partir de ahí no puede entrar y nadie sabe
    por qué.
    """
    factor = factor_de(db, usuario.id)
    if factor is None or not factor.secreto:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No hay ningún segundo factor a medio configurar. Empieza por generar el código.",
        )
    if factor.vigente:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "El segundo factor de esta cuenta ya está activo."
        )

    contador = verificar_codigo(factor.secreto, codigo)
    if contador is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "El código no es correcto.",
                "detalles": [
                    "Comprueba que la aplicación muestre la cuenta de "
                    f"{settings.ENTIDAD} y escribe el código que aparece en ese momento.",
                    "Si el código cambia antes de que termines de escribirlo, espera al "
                    "siguiente: cada uno vale treinta segundos.",
                    "Si sigue sin funcionar, revisa que la hora del teléfono esté en "
                    "automático: un reloj desviado genera códigos que no encajan.",
                ],
            },
        )

    factor.confirmado = True
    factor.confirmado_en = ahora()
    factor.ultimo_contador = contador
    factor.ultimo_uso = ahora()
    db.add(factor)
    db.flush()
    return factor


def validar_al_ingresar(db: Session, usuario: Usuario, codigo: str) -> str:
    """
    Comprueba el código en el segundo paso del ingreso.

    Admite un código de la aplicación o uno de recuperación. Devuelve cuál se usó, para que la
    bitácora lo distinga: entrar con un código de recuperación es un hecho que conviene ver en
    la pista de auditoría, porque significa que alguien perdió el acceso a su dispositivo.
    """
    factor = factor_de(db, usuario.id)
    if factor is None or not factor.vigente:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Esta cuenta no tiene segundo factor activo."
        )

    contador = verificar_codigo(factor.secreto, codigo, factor.ultimo_contador)
    if contador is not None:
        factor.ultimo_contador = contador
        factor.ultimo_uso = ahora()
        db.add(factor)
        return "aplicacion"

    if consumir_codigo_respaldo(factor, codigo):
        factor.ultimo_uso = ahora()
        db.add(factor)
        return "respaldo"

    # Se distingue el código ya usado para poder explicarlo: si se responde «incorrecto» a un
    # código que la aplicación está mostrando, la persona repite el intento y no entiende nada.
    if verificar_codigo(factor.secreto, codigo) is not None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Ese código ya se usó.",
                "detalles": [
                    "Cada código sirve una sola vez. Espera a que la aplicación muestre el "
                    "siguiente e inténtalo con ese.",
                ],
            },
        )

    raise HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        {
            "error": "El código no es correcto.",
            "detalles": [
                "Escribe el código que la aplicación muestra en este momento, o uno de tus "
                "códigos de recuperación.",
            ],
        },
    )


def revocar(
    db: Session, factor: SegundoFactor, por: str, motivo: str | None = None
) -> None:
    """
    Retira el segundo factor de una cuenta.

    El secreto se borra, no se conserva inactivo: es una credencial, y una credencial revocada
    que sigue guardada es una credencial que alguien puede volver a poner en circulación. Los
    datos de quién lo revocó y por qué sí se conservan.
    """
    factor.secreto = ""
    factor.confirmado = False
    factor.confirmado_en = None
    factor.ultimo_contador = None
    factor.codigos_respaldo = []
    factor.codigos_usados = 0
    factor.revocado_por = por
    factor.revocado_en = ahora()
    factor.motivo_revocacion = motivo
    db.add(factor)
    db.flush()


def estado_de(db: Session, usuario: Usuario) -> dict:
    """Cómo está el segundo factor de una cuenta, para mostrarlo sin exponer el secreto."""
    factor = factor_de(db, usuario.id)
    if factor is None:
        return {"configurado": False, "activo": False, "pendiente_de_confirmar": False}
    return {
        "configurado": bool(factor.secreto) or factor.revocado_en is not None,
        "activo": factor.vigente,
        "pendiente_de_confirmar": bool(factor.secreto) and not factor.confirmado,
        "confirmado_en": factor.confirmado_en,
        "ultimo_uso": factor.ultimo_uso,
        "codigos_de_respaldo_disponibles": factor.codigos_disponibles,
        "revocado_en": factor.revocado_en,
        "revocado_por": factor.revocado_por,
        "motivo_revocacion": factor.motivo_revocacion,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Ingresos a medio completar
# ─────────────────────────────────────────────────────────────────────────────


class PendientesDeCodigo:
    """
    Ingresos con la contraseña ya validada y el código todavía sin presentar.

    Entre los dos pasos hace falta algo que los ate, y ese algo no puede ser el nombre de
    usuario: si lo fuera, cualquiera podría saltarse el primer paso enviando un nombre y un
    código. Se entrega un identificador de un solo uso, con vida corta, que solo se obtiene
    habiendo acertado la contraseña.

    Vive en la memoria del proceso a propósito. No necesita sobrevivir a un reinicio —quien
    estuviera a medias simplemente vuelve a ingresar— y guardarlo en la base dejaría constancia
    de credenciales a medio validar, que es justo lo que no conviene conservar.

    Con varios trabajadores haría falta un almacén compartido; en la instalación de un solo
    proceso, que es la prevista, funciona tal cual.
    """

    VIDA_SEGUNDOS = 180

    def __init__(self) -> None:
        self._pendientes: dict[str, tuple[int, float]] = {}
        self._candado = threading.Lock()

    def abrir(self, usuario_id: int) -> str:
        testigo = secrets.token_urlsafe(32)
        with self._candado:
            self._purgar()
            self._pendientes[testigo] = (usuario_id, time.monotonic() + self.VIDA_SEGUNDOS)
        return testigo

    def resolver(self, testigo: str) -> int | None:
        """Devuelve el usuario del testigo. No lo consume: un código errado no debe perderlo."""
        with self._candado:
            self._purgar()
            registro = self._pendientes.get(testigo or "")
            return registro[0] if registro else None

    def cerrar(self, testigo: str) -> None:
        """Consume el testigo. Se llama cuando el segundo paso resulta correcto."""
        with self._candado:
            self._pendientes.pop(testigo or "", None)

    def _purgar(self) -> None:
        ahora_mono = time.monotonic()
        for clave in [k for k, (_, vence) in self._pendientes.items() if vence <= ahora_mono]:
            del self._pendientes[clave]

    def reiniciar(self) -> None:
        with self._candado:
            self._pendientes.clear()


PENDIENTES = PendientesDeCodigo()
