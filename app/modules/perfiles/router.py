"""Rutas del detalle y la aprobación de los perfiles del sistema (/api/perfiles)."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.core.deps import DbSession, requiere
from app.domain.models import Rol, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.perfiles import service as svc

router = APIRouter(prefix="/api/perfiles", tags=["Perfiles del sistema"])


class AprobacionEntrada(BaseModel):
    tipo: str = Field(
        default="Aprobación",
        description="Aprobación para la primera, Modificación para un cambio, Revisión para una "
                    "recertificación sin cambios.",
    )
    aprobado_por: str = Field(min_length=3, max_length=160,
                              description="Quién autorizó este alcance")
    fecha_aprobacion: date
    ejecutado_por: str | None = Field(
        default=None, max_length=160,
        description="Quién aplicó el cambio en el sistema. Se pide aparte de quien aprueba "
                    "porque que sean la misma persona es un hallazgo de segregación de funciones.",
    )
    fecha_ejecucion: date | None = None
    referencia: str | None = Field(default=None, max_length=160,
                                   description="Acta, ticket o memorando")
    observaciones: str | None = None


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("", summary="Panorama de todos los perfiles")
def panorama(db: DbSession, _: Usuario = Depends(requiere("usuario:ver"))) -> dict:
    """
    Todos los perfiles con su estado de aprobación.

    Es la vista que pide una revisión de accesos: no el detalle de uno, sino **dónde están los
    huecos** — qué perfiles no tienen aprobación registrada y cuáles cambiaron después de
    aprobarse.
    """
    return svc.panorama(db)


# Antes de «/{rol_id}» a propósito: FastAPI resuelve por orden de declaración, y con la
# ruta del parámetro primero, «reporte.xlsx» encajaría como identificador del perfil.
@router.get("/reporte.xlsx", include_in_schema=False)
def reporte(
    request: Request, db: DbSession, autor: Usuario = Depends(requiere("usuario:ver"))
) -> Response:
    """Libro con el alcance de cada perfil y su historial de aprobación."""
    from app.modules.perfiles import reporte as generador

    contenido = generador.generar(db)
    auditoria.registrar(
        db, usuario=autor, accion="exportar", entidad="rol",
        descripcion="Se exportó el reporte de perfiles del sistema y sus aprobaciones.",
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":
                 f'attachment; filename="perfiles_{date.today():%Y%m%d}.xlsx"'},
    )


@router.get("/{rol_id}", summary="Detalle del alcance de un perfil")
def detalle(
    rol_id: int, db: DbSession, _: Usuario = Depends(requiere("usuario:ver"))
) -> dict:
    """
    El alcance del perfil pantalla por pantalla, con su historial de aprobación.

    Se devuelven **todas** las pantallas, incluidas las que el perfil no ve: una revisión necesita
    comprobar que ciertas pantallas estén fuera del alcance, y una lista que solo muestre lo
    concedido no permite verificarlo.
    """
    rol = db.get(Rol, rol_id)
    if rol is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el perfil indicado.")
    return svc.detalle(db, rol)


@router.post("/{rol_id}/aprobaciones", status_code=201,
             summary="Registrar la aprobación del alcance")
def registrar(
    rol_id: int, datos: AprobacionEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    """
    Anota quién aprobó el alcance actual del perfil y quién lo ejecutó.

    La instantánea de los permisos se toma en este momento: es lo que se está aprobando. Si el
    perfil cambia después, el detalle lo señalará como desvío.
    """
    rol = db.get(Rol, rol_id)
    if rol is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el perfil indicado.")

    registro = svc.registrar_aprobacion(db, rol, datos.model_dump(), autor)
    misma = bool(
        registro.ejecutado_por
        and registro.aprobado_por.strip().lower() == registro.ejecutado_por.strip().lower()
    )
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="rol", entidad_id=rol.id,
        descripcion=(
            f"{registro.tipo} del alcance del perfil «{rol.nombre}». Aprobó "
            f"{registro.aprobado_por} el {registro.fecha_aprobacion:%d/%m/%Y}"
            + (f"; ejecutó {registro.ejecutado_por}" if registro.ejecutado_por else
               "; sin ejecutor registrado")
            + (f", según {registro.referencia}" if registro.referencia else "")
            + f". Se dejó constancia de {len(registro.permisos_aprobados)} permiso(s)."
            + (" ATENCIÓN: la misma persona aprobó y ejecutó el cambio."
               if misma else "")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {
        "id": registro.id,
        "mensaje": f"Se registró la {registro.tipo.lower()} del perfil «{rol.nombre}».",
        "permisos_aprobados": len(registro.permisos_aprobados),
        "misma_persona_aprueba_y_ejecuta": misma,
        "aviso": (
            "La misma persona figura como quien aprueba y quien ejecuta. Es un hallazgo de "
            "segregación de funciones: conviene que sean distintas, o que quede explicado en "
            "las observaciones por qué no pudieron serlo."
        ) if misma else None,
        "siguiente_paso": (
            "Adjunta el acta o el correo de aprobación como evidencia de este registro."
        ),
    }


