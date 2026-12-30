"""Rutas de restablecimiento de contraseña (/api/recuperacion)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from app.core.deps import DbSession, requiere
from app.domain.models import Usuario
from app.modules.auditoria import service as auditoria
from app.modules.recuperacion import service as svc

router = APIRouter(prefix="/api/recuperacion", tags=["Restablecer contraseña"])


class PedidoPorCorreo(BaseModel):
    identificador: str = Field(
        min_length=3, max_length=160,
        description="Nombre de usuario o dirección de correo de la cuenta",
    )

    @field_validator("identificador")
    @classmethod
    def _normalizar(cls, valor: str) -> str:
        return valor.strip().lower()


class PedidoPorSegundoFactor(BaseModel):
    identificador: str = Field(min_length=3, max_length=60)
    codigo_aplicacion: str = Field(min_length=6, max_length=10)
    codigo_respaldo: str = Field(min_length=10, max_length=20)

    @field_validator("identificador")
    @classmethod
    def _normalizar(cls, valor: str) -> str:
        return valor.strip().lower()


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/opciones", summary="Qué vías de recuperación hay disponibles")
def opciones(db: DbSession) -> dict:
    """
    Las vías que ofrece esta instalación.

    No dice nada de ninguna cuenta concreta: solo qué está configurado. Si dijera qué tiene cada
    cuenta, sería una forma de averiguar quién tiene correo o verificación en dos pasos.
    """
    from app.modules.notificaciones.service import _correo_habilitado

    return {
        "por_correo": {
            "disponible": _correo_habilitado(db),
            "como_funciona": "Se envía una contraseña temporal a la dirección registrada de la "
                             "cuenta. Al entrar con ella, el sistema exige definir una propia.",
            "vigencia_minutos": svc.VIGENCIA_MINUTOS,
            "nota": None if _correo_habilitado(db) else (
                "El envío de correo no está configurado en esta instalación, así que esta vía "
                "no entrega nada. Pide el restablecimiento a un administrador."
            ),
        },
        "por_segundo_factor": {
            "disponible": True,
            "como_funciona": "Para cuentas con verificación en dos pasos activa. Exige el código "
                             "de la aplicación Y uno de los códigos de recuperación en papel.",
            "por_que_los_dos": "Con el código de la aplicación solo, quien tuviera el teléfono "
                               "desbloqueado tomaría la cuenta, y el segundo factor dejaría de "
                               "ser un segundo factor. Pidiendo además el código en papel hacen "
                               "falta dos cosas distintas.",
        },
        "por_administrador": {
            "disponible": True,
            "como_funciona": "Un administrador restablece la contraseña desde la pantalla de "
                             "usuarios y entrega la temporal. Funciona siempre, incluso sin "
                             "correo configurado.",
        },
    }


@router.post("/por-correo", summary="Pedir una contraseña temporal por correo")
def por_correo(datos: PedidoPorCorreo, request: Request, db: DbSession) -> dict:
    """
    Envía una contraseña temporal a la dirección registrada.

    **La respuesta es siempre la misma**, exista o no la cuenta y tenga o no correo. Si cambiara,
    el formulario serviría para averiguar qué cuentas existen, que es lo que no debe poder
    deducirse desde fuera.
    """
    return svc.pedir_por_correo(db, datos.identificador, _ip(request))


@router.post("/por-segundo-factor", summary="Recuperar con la verificación en dos pasos")
def por_segundo_factor(
    datos: PedidoPorSegundoFactor, request: Request, db: DbSession
) -> dict:
    """
    Devuelve el acceso presentando el código de la aplicación y uno de recuperación.

    Pensado para la cuenta de administración cuando no hay nadie más que pueda ayudar. Un fallo
    responde siempre igual, sin decir en qué paso falló: distinguir «esa cuenta no tiene segundo
    factor» de «el código no es correcto» convertiría esto en una forma de averiguar quién tiene
    la verificación puesta.
    """
    return svc.recuperar_por_segundo_factor(
        db, datos.identificador, datos.codigo_aplicacion, datos.codigo_respaldo, _ip(request)
    )


@router.post("/usuarios/{usuario_id}", summary="Restablecer la contraseña de una cuenta")
def restablecer(
    usuario_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    """
    Restablece la contraseña de otra cuenta y devuelve la temporal.

    Es el camino que funciona siempre, incluso sin correo configurado. La temporal se devuelve
    **una sola vez**: no queda guardada en claro en ninguna parte, así que si se pierde hay que
    restablecer otra vez.
    """
    objetivo = db.get(Usuario, usuario_id)
    if objetivo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el usuario indicado.")

    resultado = svc.restablecer_como_administrador(db, objetivo, autor)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="usuario", entidad_id=objetivo.id,
        descripcion=(
            f"Se restableció la contraseña de «{objetivo.usuario}» ({objetivo.nombre}). "
            f"Se emitió una contraseña temporal por {svc.VIGENCIA_MINUTOS} minutos y se cerraron "
            "sus sesiones abiertas. "
            + (f"Se envió por correo a {resultado['correo_destino']}."
               if resultado["enviada_por_correo"]
               else "Se entregó al administrador para su traslado.")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return resultado
