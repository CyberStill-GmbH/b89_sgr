"""Rutas de evidencias documentales (/api/evidencias)."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from app.core.config import settings
from app.core.deps import DbSession, UsuarioActual
from app.domain.models import Usuario
from app.modules.auditoria import service as auditoria
from app.modules.evidencias import service as svc

router = APIRouter(prefix="/api/evidencias", tags=["Evidencias"])


class EvidenciaSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entidad: str
    entidad_id: int
    nombre_original: str
    tipo_mime: str | None = None
    tamano_bytes: int
    sha256: str | None = None
    descripcion: str | None = None
    subido_por: str | None = None
    creado_en: datetime


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _exigir(usuario: Usuario, entidad: str, operacion: str) -> None:
    """
    Comprueba el permiso según la entidad a la que se adjunta.

    No se usa un permiso propio de evidencias: quien puede evaluar un control puede
    adjuntar su evidencia, y quien solo puede consultarlo solo puede descargarla. Así el
    modelo de permisos sigue siendo uno y no dos que haya que mantener alineados.
    """
    definicion = svc.ENTIDADES.get(entidad)
    if definicion is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {
                "error": f"No se puede adjuntar evidencia a «{entidad}».",
                "detalles": [f"Entidades admitidas: {', '.join(sorted(svc.ENTIDADES))}."],
            },
        )
    admitidos = definicion[operacion]
    if not any(usuario.puede(p) for p in admitidos):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Tu perfil no permite esta acción sobre la evidencia de un "
            f"{definicion['etiqueta']} (requiere {' o '.join(admitidos)}).",
        )


@router.get("/tipos", summary="Qué se puede adjuntar")
def tipos(usuario: UsuarioActual) -> dict:
    return {
        "extensiones": sorted(svc.TIPOS_ADMITIDOS),
        "limite_mb": settings.MAX_UPLOAD_MB,
        "entidades": {
            nombre: definicion["etiqueta"] for nombre, definicion in svc.ENTIDADES.items()
        },
        "nota": (
            "El sistema calcula el hash SHA-256 de cada archivo al guardarlo, de modo que "
            "después se pueda demostrar que la evidencia no se alteró."
        ),
    }


@router.get("/cobertura", summary="Dónde falta respaldo documental")
def cobertura(db: DbSession, usuario: UsuarioActual) -> dict:
    """
    Controles evaluados sin evidencia, planes cerrados sin acta y eventos sin sustento.

    Es la vista que anticipa el hallazgo de auditoría: una evaluación sin respaldo afirma
    que el control opera, pero no lo demuestra.
    """
    if not usuario.puede("control:ver"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Tu perfil no permite consultar la cobertura documental."
        )
    return svc.cobertura(db)


# ─────────────────────────────────────────────────────────────────────────────
# Operaciones sobre un archivo concreto
#
# Se declaran antes de las rutas genéricas /{entidad}/{entidad_id}: FastAPI resuelve por
# orden de declaración, y sin esto una descarga de /archivo/7 encajaría como la entidad
# «archivo» con identificador 7.
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/archivo/{evidencia_id}", summary="Descargar un documento")
def descargar(
    evidencia_id: int, db: DbSession, usuario: UsuarioActual
) -> FileResponse:
    evidencia = svc.obtener(db, evidencia_id)
    _exigir(usuario, evidencia.entidad, "ver")
    svc.exigir_alcance_de_area(db, usuario, evidencia)

    ruta = svc.ruta_de(evidencia)
    if not ruta.exists():
        raise HTTPException(
            status.HTTP_410_GONE,
            {
                "error": "El archivo ya no está en la carpeta de evidencias.",
                "detalles": [
                    "El registro existe, pero el documento no. Restaura la carpeta de "
                    "evidencias desde el respaldo o vuelve a adjuntarlo.",
                ],
            },
        )

    # El nombre se codifica para que un acento no rompa el encabezado de descarga
    nombre = quote(evidencia.nombre_original)
    return FileResponse(
        path=ruta,
        media_type=evidencia.tipo_mime or "application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{nombre}",
        },
    )


@router.post("/archivo/{evidencia_id}/verificar", summary="Verificar la integridad")
def verificar(
    evidencia_id: int, request: Request, db: DbSession, usuario: UsuarioActual
) -> dict:
    """Recalcula el hash y lo compara con el registrado al adjuntar."""
    evidencia = svc.obtener(db, evidencia_id)
    _exigir(usuario, evidencia.entidad, "ver")
    svc.exigir_alcance_de_area(db, usuario, evidencia)

    resultado = svc.verificar(db, evidencia)
    auditoria.registrar(
        db, usuario=usuario, accion="verificar", entidad="evidencia", entidad_id=evidencia.id,
        descripcion=(
            f"Verificación de «{evidencia.nombre_original}»: "
            + ("íntegra." if resultado["integra"] else f"NO íntegra — {resultado['motivo']}")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {
        "evidencia": {
            "id": evidencia.id,
            "nombre": evidencia.nombre_original,
            "adjuntada": evidencia.creado_en,
            "subido_por": evidencia.subido_por,
        },
        **resultado,
    }


@router.delete("/archivo/{evidencia_id}", summary="Retirar un documento")
def retirar(
    evidencia_id: int, request: Request, db: DbSession, usuario: UsuarioActual
) -> dict:
    """
    Retira el documento del registro y lo borra del disco.

    El asiento de auditoría conserva el nombre y el hash del archivo retirado, de modo que
    la pista siga mostrando qué evidencia existió y quién la quitó.
    """
    evidencia = svc.obtener(db, evidencia_id)
    _exigir(usuario, evidencia.entidad, "eliminar")

    descripcion = (
        f"Se retiró la evidencia «{evidencia.nombre_original}» del "
        f"{svc.ENTIDADES[evidencia.entidad]['etiqueta']} #{evidencia.entidad_id}. "
        f"SHA-256 del archivo retirado: {evidencia.sha256}."
    )
    antes = auditoria.instantanea(evidencia)
    nombre = evidencia.nombre_original

    auditoria.registrar(
        db, usuario=usuario, accion="eliminar", entidad="evidencia", entidad_id=evidencia.id,
        descripcion=descripcion, antes=antes,
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    svc.eliminar(db, evidencia)
    db.commit()

    return {
        "mensaje": f"Se retiró «{nombre}».",
        "nota": "El asiento de auditoría conserva su nombre y su hash.",
    }


@router.get("/{entidad}/{entidad_id}", response_model=list[EvidenciaSalida],
            summary="Listar la evidencia de un registro")
def listar(
    entidad: str, entidad_id: int, db: DbSession, usuario: UsuarioActual
) -> Any:
    _exigir(usuario, entidad, "ver")
    svc.obtener_registro(db, entidad, entidad_id)
    return svc.listar(db, entidad, entidad_id)


@router.post("/{entidad}/{entidad_id}", status_code=201, summary="Adjuntar un documento")
async def adjuntar(
    entidad: str,
    entidad_id: int,
    request: Request,
    db: DbSession,
    usuario: UsuarioActual,
    archivo: UploadFile = File(..., description="Documento a adjuntar"),
    descripcion: str | None = Form(default=None, description="Qué demuestra este documento"),
) -> dict:
    """
    Guarda el documento y lo asocia al registro.

    Devuelve advertencias cuando el contenido no coincide con la extensión o cuando el
    archivo es idéntico a otro ya adjunto en el mismo registro: ninguna de las dos cosas
    impide guardar, pero conviene que quien lo sube lo sepa.
    """
    _exigir(usuario, entidad, "adjuntar")
    objeto = svc.obtener_registro(db, entidad, entidad_id)

    evidencia, advertencias = await svc.guardar(
        db, entidad, entidad_id, archivo, descripcion, usuario.nombre
    )

    auditoria.registrar(
        db, usuario=usuario, accion="adjuntar", entidad="evidencia", entidad_id=evidencia.id,
        descripcion=(
            f"Se adjuntó «{evidencia.nombre_original}» "
            f"({evidencia.tamano_bytes:,} bytes) al {svc.ENTIDADES[entidad]['etiqueta']} "
            f"{svc.etiqueta_de(objeto)}. SHA-256 {evidencia.sha256}."
        ),
        despues=auditoria.instantanea(evidencia),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(evidencia)

    return {
        "evidencia": EvidenciaSalida.model_validate(evidencia),
        "advertencias": advertencias,
    }
