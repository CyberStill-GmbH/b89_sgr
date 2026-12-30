"""Rutas de plantillas e importación (/api/importacion)."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import Response

from app.core.deps import DbSession, requiere
from app.domain.models import Usuario
from app.modules.auditoria import service as auditoria
from app.modules.importacion import lector, service as svc
from app.modules.importacion.plantillas import PLANTILLAS, por_orden

router = APIRouter(prefix="/api/importacion", tags=["Importación"])

TIPO_EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _descarga(contenido: bytes, nombre: str) -> Response:
    return Response(
        content=contenido,
        media_type=TIPO_EXCEL,
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}"',
            "Content-Length": str(len(contenido)),
        },
    )


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/catalogo", summary="Plantillas disponibles")
def catalogo(_: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    """
    Qué se puede importar, en qué orden y qué debe existir antes.

    El orden importa: un control necesita su riesgo y un plan necesita su control, así que
    cargar en desorden produce errores de referencia que parecen del archivo y no lo son.
    """
    return {
        "plantillas": [
            {
                "clave": p.clave,
                "nombre": p.nombre,
                "descripcion": p.descripcion,
                "orden": p.orden,
                "requiere": [PLANTILLAS[r].nombre for r in p.requiere if r in PLANTILLAS],
                "columnas": len(p.columnas),
                "obligatorias": [c.titulo for c in p.columnas if c.obligatoria],
                "notas": list(p.notas),
            }
            for p in por_orden()
        ],
        "como_funciona": [
            "Descarga la plantilla de lo que quieras cargar.",
            "Llénala. La hoja «Instrucciones» explica cada columna y la hoja «Valores "
            "admitidos» trae las opciones y los códigos que ya existen.",
            "Súbela para revisión: el sistema informa los errores fila por fila y no "
            "modifica nada.",
            "Cuando no queden errores, confirma la carga.",
        ],
        "limite_filas": lector.MAX_FILAS,
        "advertencia": (
            "La importación crea registros nuevos; no actualiza los existentes. La carga es "
            "completa o no es: si una fila falla, no se guarda ninguna."
        ),
    }


@router.get("/plantilla/{clave}.xlsx", summary="Descargar una plantilla")
def plantilla(
    clave: str,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:ver")),
) -> Response:
    """
    Plantilla de Excel con tres hojas: los datos por llenar, las instrucciones y los
    valores admitidos con los códigos que ya existen en el sistema.
    """
    definicion = svc.obtener_plantilla(clave)
    contenido = svc.generar_plantilla(db, clave)
    auditoria.registrar(
        db, usuario=autor, accion="exportar", entidad="plantilla",
        descripcion=f"Se descargó la plantilla de importación de {definicion.nombre}.",
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return _descarga(
        contenido, f"Plantilla_{definicion.hoja}_{date.today():%Y%m%d}.xlsx"
    )


@router.get("/plantillas.xlsx", summary="Descargar el juego completo de plantillas")
def juego_completo(
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:ver")),
) -> Response:
    """Un solo libro con todas las plantillas, en el orden en que hay que cargarlas."""
    contenido = svc.generar_juego_completo(db)
    auditoria.registrar(
        db, usuario=autor, accion="exportar", entidad="plantilla",
        descripcion="Se descargó el juego completo de plantillas de importación.",
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return _descarga(contenido, f"Plantillas_SGR_{date.today():%Y%m%d}.xlsx")


@router.post("/{clave}/revisar", summary="Revisar un archivo sin cargarlo")
async def revisar(
    clave: str,
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
    archivo: UploadFile = File(..., description="Plantilla llena"),
) -> dict:
    """
    Lee el archivo completo e informa los problemas fila por fila. **No modifica nada.**

    Es el paso que evita una carga a medias: se corrige el archivo hasta que no queden
    errores y solo entonces se confirma.
    """
    plantilla_def = svc.obtener_plantilla(clave)
    filas = await lector.leer_archivo(archivo, plantilla_def)
    return lector.validar(db, clave, filas)


@router.post("/{clave}/aplicar", summary="Cargar un archivo revisado")
async def aplicar(
    clave: str,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
    archivo: UploadFile = File(..., description="Plantilla llena"),
) -> dict:
    """
    Da de alta las filas del archivo en una sola transacción.

    Se vuelve a validar antes de escribir. Si una fila falla, se deshace todo: no queda
    media matriz cargada sin saber cuál mitad.
    """
    plantilla_def = svc.obtener_plantilla(clave)
    filas = await lector.leer_archivo(archivo, plantilla_def)
    resultado = lector.aplicar(db, clave, filas, autor)

    auditoria.registrar(
        db, usuario=autor, accion="importar", entidad=plantilla_def.clave,
        descripcion=(
            f"Importación de {plantilla_def.nombre}: se crearon "
            f"{resultado['creados']} registro(s) desde el archivo "
            f"«{archivo.filename}»."
        ),
        despues={"codigos": [c["codigo"] for c in resultado["detalle"] if c["codigo"]][:80]},
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()

    return {
        **resultado,
        "mensaje": (
            f"Se cargaron {resultado['creados']} registro(s) de "
            f"{plantilla_def.nombre.lower()}."
        ),
    }
