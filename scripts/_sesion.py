"""
Ayudante de sesión para los guiones de prueba y de carga.

Desde que el sistema exige cambiar la contraseña de instalación antes de admitir cualquier
operación —el control que antes existía sin aplicarse—, un guion no puede limitarse a
ingresar: tiene que renovar la clave igual que lo haría una persona en su primer acceso.

Este ayudante hace ese primer acceso completo y devuelve la cabecera de autorización, de modo
que los quince guiones no repitan la secuencia ni se salten el control para que «funcionen».
"""
from __future__ import annotations

from app.core.config import settings

# Contraseña con la que operan los guiones tras el primer cambio obligatorio
CLAVE_OPERATIVA = "Retama#Costera2026x"


def ingresar_admin(cliente, clave: str | None = None) -> dict[str, str]:
    """
    Ingresa como administrador, renovando la contraseña si el sistema lo exige.

    Devuelve la cabecera lista para usar. Si no se puede ingresar, lanza una excepción con
    el motivo, para que el guion falle con un mensaje claro y no con un KeyError.
    """
    inicial = clave or settings.ADMIN_CLAVE
    respuesta = cliente.post(
        "/api/auth/ingresar",
        json={"usuario": settings.ADMIN_USUARIO, "clave": inicial},
    )
    if respuesta.status_code != 200:
        # Puede ser que otra ejecución ya haya cambiado la clave
        respuesta = cliente.post(
            "/api/auth/ingresar",
            json={"usuario": settings.ADMIN_USUARIO, "clave": CLAVE_OPERATIVA},
        )
    if respuesta.status_code != 200:
        raise RuntimeError(
            "No se pudo iniciar sesión como administrador. Elimina datos/sgr.db y vuelve a "
            f"ejecutar. Respuesta: {respuesta.status_code} {respuesta.text[:160]}"
        )

    datos = respuesta.json()
    cabecera = {"Authorization": f"Bearer {datos['token']}"}

    # El sistema veda toda la API mientras la contraseña esté pendiente de cambio, así que el
    # guion la renueva como haría un usuario real en su primer ingreso.
    if datos.get("debe_cambiar_clave"):
        cambio = cliente.post(
            "/api/auth/cambiar-clave",
            headers=cabecera,
            json={"clave_actual": inicial, "clave_nueva": CLAVE_OPERATIVA},
        )
        if cambio.status_code != 200:
            raise RuntimeError(
                "No se pudo renovar la contraseña de instalación: "
                f"{cambio.status_code} {cambio.text[:160]}"
            )
        respuesta = cliente.post(
            "/api/auth/ingresar",
            json={"usuario": settings.ADMIN_USUARIO, "clave": CLAVE_OPERATIVA},
        )
        cabecera = {"Authorization": f"Bearer {respuesta.json()['token']}"}

    return cabecera
