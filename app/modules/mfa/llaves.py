"""
Llaves de seguridad (WebAuthn / FIDO2): YubiKey y equivalentes como segundo factor.

Qué aporta sobre el código de seis dígitos
──────────────────────────────────────────
Resistencia a la suplantación de sitio. La llave firma un reto que incluye el ORIGEN de la
página que lo pide, así que una página falsa obtiene una firma que no vale en el sitio real.
Un código de seis dígitos, en cambio, se teclea igual de bien en la página verdadera que en
una copia, y por eso el phishing sigue funcionando contra el TOTP.

Esa es la razón real por la que una entidad compra llaves físicas. Conviene decirlo porque
una YubiKey también puede guardar el TOTP —con Yubico Authenticator— y eso funciona hoy con
lo que el sistema ya tiene, sin cambiar nada: pero sigue siendo un código, y no protege de
lo que las llaves están ahí para evitar.

Lo que el servidor guarda
─────────────────────────
Sólo la clave pública y el identificador de la credencial. La privada nunca sale de la llave.
Robar la base de datos no permite suplantar a nadie, que es lo contrario de lo que pasa con
el secreto TOTP: ése sí es simétrico y quien lo copia genera códigos válidos para siempre.

El origen y el dominio
──────────────────────
WebAuthn ata cada credencial al dominio donde se registró. Eso obliga a dos cosas:

· HTTPS, salvo en localhost. Sobre http:// simple el navegador ni siquiera ofrece la API.
· Que el RP ID coincida con el dominio. Se deriva del anfitrión de la petición en vez de
  fijarlo en configuración, porque las dos entidades se despliegan en hosts distintos y un
  valor fijo dejaría a una de las dos sin poder registrar llaves. Si un día hay un dominio
  propio por entidad, esto sigue funcionando sin tocar nada.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.domain.models import LlaveSeguridad, Usuario

# Los retos pendientes viven en memoria y duran poco: un reto es de un solo uso y de un solo
# ingreso. Guardarlos en base dejaría rastro de material criptográfico efímero sin ganar nada,
# y con varios procesos el reto se resuelve en el mismo que lo emitió porque la sesión del
# navegador va al mismo sitio.
_RETOS: dict[str, tuple[bytes, datetime]] = {}
VIDA_RETO_SEGUNDOS = 180


def _b64(datos: bytes) -> str:
    """base64url sin relleno, que es como WebAuthn transporta los binarios."""
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


def _desde_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _limpiar_retos() -> None:
    ahora = datetime.now(timezone.utc)
    for clave, (_, vence) in list(_RETOS.items()):
        if vence < ahora:
            _RETOS.pop(clave, None)


def _guardar_reto(clave: str, reto: bytes) -> None:
    from datetime import timedelta

    _limpiar_retos()
    _RETOS[clave] = (reto, datetime.now(timezone.utc) + timedelta(seconds=VIDA_RETO_SEGUNDOS))


def _tomar_reto(clave: str) -> bytes:
    _limpiar_retos()
    guardado = _RETOS.pop(clave, None)      # de un solo uso
    if guardado is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "error": "El reto caducó o ya se usó.",
                "detalles": ["Vuelve a empezar: cada intento usa un reto nuevo."],
            },
        )
    return guardado[0]


# ═════════════════════════════════════════════════════════════════════════════
# Dominio y origen
# ═════════════════════════════════════════════════════════════════════════════


def datos_del_sitio(request: Request) -> tuple[str, str]:
    """
    El RP ID y el origen esperado, deducidos de la petición.

    El RP ID es el dominio SIN puerto; el origen lo lleva. Detrás de un proxy inverso el
    anfitrión real viaja en X-Forwarded-Host: sin mirarlo, el sistema creería estar en
    «127.0.0.1» y las credenciales quedarían atadas a un dominio que nadie visita.
    """
    # Si la entidad fijó el RP ID y el origen en la configuración, se usan esos y NO se deducen
    # de cabeceras (Host / X-Forwarded-Host) que el cliente puede falsificar (CWE-290). Es lo
    # recomendado cuando hay un proxy delante.
    from app.core.config import settings
    if settings.RP_ID_WEBAUTHN and settings.ORIGEN_WEBAUTHN:
        return settings.RP_ID_WEBAUTHN, settings.ORIGEN_WEBAUTHN

    # X-Forwarded-Host solo se respeta si hay un proxy inverso declarado; sin él, esa cabecera
    # la pone cualquiera y no debe alimentar un parámetro de verificación de firma.
    reenviado = request.headers.get("x-forwarded-host") if settings.PROXY_CONFIABLE else None
    anfitrion = (reenviado or request.headers.get("host") or "localhost").split(",")[0].strip()
    esquema = (
        (request.headers.get("x-forwarded-proto") if settings.PROXY_CONFIABLE else None)
        or request.url.scheme
        or "http"
    ).split(",")[0].strip()

    dominio = anfitrion.split(":")[0]
    origen = f"{esquema}://{anfitrion}"
    return dominio, origen


def biblioteca_instalada() -> bool:
    """
    Si la dependencia de WebAuthn está en el entorno.

    Se comprueba porque es el fallo más probable al actualizar: quien reemplaza los archivos y
    reinicia sin correr `pip install -r requirements.txt` tiene el código nuevo y la biblioteca
    vieja. Sin esta comprobación, el panel ofrecía el botón, el registro moría con un error
    del intérprete y la pantalla mostraba «No se pudo completar la operación», que no dice
    nada de lo que de verdad pasó.
    """
    from importlib.util import find_spec

    return find_spec("webauthn") is not None


def disponible(request: Request) -> tuple[bool, str | None]:
    """
    Si el sitio puede usar llaves, y si no, por qué.

    Se comprueba acá y no sólo en el navegador para poder explicarlo: el navegador se limita a
    no ofrecer la API, y quien no sepa por qué pensará que el sistema está roto.
    """
    if not biblioteca_instalada():
        return False, (
            "Falta instalar la biblioteca de WebAuthn en el servidor. Suele pasar al "
            "actualizar: el código nuevo ya está, la dependencia todavía no. Ejecuta "
            "«pip install -r requirements.txt» en el servidor y reinícialo."
        )

    dominio, origen = datos_del_sitio(request)
    if origen.startswith("https://"):
        return True, None
    if dominio in ("localhost", "127.0.0.1"):
        return True, None
    return False, (
        f"Las llaves de seguridad exigen HTTPS. Este sitio responde en «{origen}», así que el "
        "navegador no ofrece la API. Publica el sistema detrás de un proxy inverso con "
        "certificado y las llaves quedan disponibles sin cambiar nada más."
    )


def _exigir_disponible(request: Request) -> None:
    ok, motivo = disponible(request)
    if not ok:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"error": "Este sitio no admite llaves de seguridad.", "detalles": [motivo]},
        )


# ═════════════════════════════════════════════════════════════════════════════
# Registro de una llave
# ═════════════════════════════════════════════════════════════════════════════


def llaves_de(db: Session, usuario_id: int) -> list[LlaveSeguridad]:
    return list(db.execute(
        select(LlaveSeguridad)
        .where(LlaveSeguridad.usuario_id == usuario_id)
        .order_by(LlaveSeguridad.id)
    ).scalars().all())


def opciones_de_registro(db: Session, usuario: Usuario, request: Request) -> dict:
    from webauthn import generate_registration_options, options_to_json
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
        ResidentKeyRequirement, UserVerificationRequirement,
    )

    _exigir_disponible(request)
    dominio, _ = datos_del_sitio(request)

    # Las ya registradas se excluyen: sin esto, la misma llave puede registrarse dos veces y
    # la persona acaba con dos credenciales del mismo dispositivo creyendo que tiene respaldo.
    ya = [
        PublicKeyCredentialDescriptor(id=_desde_b64(ll.credencial_id))
        for ll in llaves_de(db, usuario.id)
    ]

    opciones = generate_registration_options(
        rp_id=dominio,
        rp_name=settings.ENTIDAD,
        user_id=str(usuario.id).encode(),
        user_name=usuario.usuario,
        user_display_name=usuario.nombre,
        exclude_credentials=ya,
        authenticator_selection=AuthenticatorSelectionCriteria(
            # No se exige llave residente: obligarla descarta modelos que la entidad ya tiene
            # y no aporta nada mientras la llave sea SEGUNDO factor y no sustituto de la
            # contraseña.
            resident_key=ResidentKeyRequirement.DISCOURAGED,
            # Preferida y no obligatoria: exigir PIN o huella en cada ingreso convierte el
            # segundo factor en dos, y con llaves sin teclado directamente impide entrar.
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
    )
    _guardar_reto(f"reg:{usuario.id}", opciones.challenge)
    return json.loads(options_to_json(opciones))


def registrar(
    db: Session, usuario: Usuario, request: Request, respuesta: dict, nombre: str
) -> LlaveSeguridad:
    from webauthn import verify_registration_response
    from webauthn.helpers.exceptions import InvalidRegistrationResponse

    _exigir_disponible(request)
    dominio, origen = datos_del_sitio(request)
    reto = _tomar_reto(f"reg:{usuario.id}")

    try:
        verificada = verify_registration_response(
            credential=respuesta,
            expected_challenge=reto,
            expected_rp_id=dominio,
            expected_origin=origen,
        )
    except InvalidRegistrationResponse as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "error": "La llave no pudo verificarse.",
                "detalles": [
                    str(exc),
                    "Comprueba que estás en la dirección habitual del sistema: una credencial "
                    "sólo vale en el dominio donde se creó, y eso es justamente lo que "
                    "protege del phishing.",
                ],
            },
        ) from exc

    credencial_id = _b64(verificada.credential_id)
    if db.execute(
        select(LlaveSeguridad).where(LlaveSeguridad.credencial_id == credencial_id)
    ).scalar_one_or_none():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Esa llave ya está registrada en una cuenta de este sistema.",
        )

    llave = LlaveSeguridad(
        usuario_id=usuario.id,
        nombre=(nombre or "").strip()[:200] or "Llave de seguridad",
        credencial_id=credencial_id,
        clave_publica=_b64(verificada.credential_public_key),
        contador=verificada.sign_count or 0,
        aaguid=str(verificada.aaguid) if verificada.aaguid else None,
        transportes=",".join(
            t.value if hasattr(t, "value") else str(t)
            for t in (respuesta.get("response", {}).get("transports") or [])
        )[:120] or None,
    )
    db.add(llave)
    db.flush()
    return llave


# ═════════════════════════════════════════════════════════════════════════════
# Ingreso con llave
# ═════════════════════════════════════════════════════════════════════════════


def opciones_de_ingreso(db: Session, usuario: Usuario, request: Request) -> dict:
    from webauthn import generate_authentication_options, options_to_json
    from webauthn.helpers.structs import (
        PublicKeyCredentialDescriptor, UserVerificationRequirement,
    )

    _exigir_disponible(request)
    dominio, _ = datos_del_sitio(request)
    llaves = llaves_de(db, usuario.id)
    if not llaves:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Esta cuenta no tiene llaves registradas."
        )

    opciones = generate_authentication_options(
        rp_id=dominio,
        allow_credentials=[
            PublicKeyCredentialDescriptor(id=_desde_b64(ll.credencial_id)) for ll in llaves
        ],
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    _guardar_reto(f"ing:{usuario.id}", opciones.challenge)
    return json.loads(options_to_json(opciones))


def verificar_ingreso(
    db: Session, usuario: Usuario, request: Request, respuesta: dict
) -> LlaveSeguridad:
    from webauthn import verify_authentication_response
    from webauthn.helpers.exceptions import InvalidAuthenticationResponse

    _exigir_disponible(request)
    dominio, origen = datos_del_sitio(request)
    reto = _tomar_reto(f"ing:{usuario.id}")

    credencial_id = respuesta.get("id") or respuesta.get("rawId")
    llave = db.execute(
        select(LlaveSeguridad).where(
            LlaveSeguridad.credencial_id == credencial_id,
            LlaveSeguridad.usuario_id == usuario.id,
        )
    ).scalar_one_or_none()
    if llave is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Esa llave no está registrada en esta cuenta."
        )

    try:
        verificada = verify_authentication_response(
            credential=respuesta,
            expected_challenge=reto,
            expected_rp_id=dominio,
            expected_origin=origen,
            credential_public_key=_desde_b64(llave.clave_publica),
            credential_current_sign_count=llave.contador,
        )
    except InvalidAuthenticationResponse as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            {"error": "La llave no validó.", "detalles": [str(exc)]},
        ) from exc

    # El contador delata una clonación: la llave lo incrementa en cada uso, y un valor que no
    # avanza significa que dos dispositivos responden por la misma credencial. No todas las
    # llaves lo implementan —las que no, lo dejan en cero—, así que sólo se vigila cuando
    # ambos valores son distintos de cero.
    if llave.contador and verificada.new_sign_count and \
            verificada.new_sign_count <= llave.contador:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            {
                "error": "La llave respondió con un contador que no avanzó.",
                "detalles": [
                    "Puede indicar que existe una copia de la llave. Retírala del sistema y "
                    "avisa al administrador antes de volver a usarla.",
                ],
            },
        )

    llave.contador = verificada.new_sign_count or llave.contador
    llave.ultimo_uso = datetime.now(timezone.utc)
    db.flush()
    return llave


def retirar(db: Session, usuario: Usuario, llave_id: int) -> LlaveSeguridad:
    llave = db.get(LlaveSeguridad, llave_id)
    if llave is None or llave.usuario_id != usuario.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe esa llave en tu cuenta.")
    db.delete(llave)
    db.flush()
    return llave
