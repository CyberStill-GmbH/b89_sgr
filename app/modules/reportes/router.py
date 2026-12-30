"""Rutas de reportes y exportación (/api/reportes)."""
from __future__ import annotations

import unicodedata
from datetime import date, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response

from app.core.deps import DbSession, requiere
from app.domain.models import Usuario
from app.modules.auditoria import service as auditoria
from app.modules.reportes import gerencial, service as svc

router = APIRouter(prefix="/api/reportes", tags=["Reportes"])

TIPO_EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _nombre_archivo(base: str, extension: str) -> str:
    return f"SGR_{base}_{date.today():%Y%m%d}.{extension}"


def _sin_tildes(texto: str) -> str:
    """
    Versión solo-ASCII de un nombre de archivo.

    Las cabeceras HTTP son latin-1: un nombre con «Áreas» o «Evaluación» rompe la respuesta
    entera —no el nombre del archivo, la respuesta— con un error de codificación. Se descubrió
    al agregar el reporte de Áreas, que fue el primero cuyo título llevaba tilde.
    """
    plano = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in plano if not unicodedata.combining(c)).encode(
        "ascii", "ignore"
    ).decode("ascii") or "reporte"


def _descarga(contenido: bytes | str, nombre: str, tipo: str) -> Response:
    cuerpo = contenido.encode("utf-8-sig") if isinstance(contenido, str) else contenido
    # Se manda el nombre dos veces: `filename` en ASCII para cualquier cliente, y `filename*`
    # con el original codificado (RFC 5987) para los navegadores, que lo prefieren y así la
    # persona ve «Áreas» y no «Areas» al guardar.
    ascii_ = _sin_tildes(nombre)
    return Response(
        content=cuerpo,
        media_type=tipo,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_}"; '
                f"filename*=UTF-8''{quote(nombre)}"
            ),
            "Content-Length": str(len(cuerpo)),
        },
    )


def _validar_reporte(nombre: str) -> str:
    if nombre not in svc.REPORTES:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {
                "error": f"No existe el reporte «{nombre}».",
                "detalles": [f"Reportes disponibles: {', '.join(sorted(svc.REPORTES))}."],
            },
        )
    return nombre


@router.get("/catalogo", summary="Reportes disponibles")
def catalogo(_: Usuario = Depends(requiere("reporte:ver"))) -> dict:
    """Lista de reportes con su descripción, para armar la pantalla de exportación."""
    return {
        "consolidado": {
            "titulo": "Reporte consolidado",
            "descripcion": (
                "Un solo libro con portada, resumen calculado con fórmulas, la matriz "
                "completa, controles, planes, eventos, indicadores, mediciones, "
                "seguimiento y la metodología aplicada."
            ),
            "formatos": ["xlsx"],
        },
        "individuales": [
            {
                "nombre": nombre,
                "titulo": definicion["titulo"],
                "descripcion": definicion["subtitulo"],
                "formatos": ["xlsx", "csv"],
            }
            for nombre, definicion in svc.REPORTES.items()
        ],
        "nota": (
            "Cada libro deja constancia de la calibración con la que se generó, porque la "
            "misma matriz produce criticidades distintas según la escala vigente."
        ),
    }


@router.get("/informe-comite", summary="Informe para el Comité de Riesgos")
def informe_comite(db: DbSession, _: Usuario = Depends(requiere("reporte:ver"))) -> dict:
    """Lo que obliga a decidir en la sesión, no un volcado de tablas."""
    return svc.informe_comite(db)


TIPO_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@router.get("/gerencial/secciones", summary="Secciones del reporte gerencial")
def secciones_gerencial(_: Usuario = Depends(requiere("reporte:ver"))) -> dict:
    """
    Qué se puede incluir en el reporte gerencial y en qué orden se arma.

    Sirve tanto para un reporte de un solo tema —indicadores, controles, planes— como para
    uno integral, o cualquier combinación.
    """
    return {
        "secciones": [
            {
                "clave": clave,
                "nombre": nombre,
                "acotada_al_periodo": clave in (
                    "eventos", "planes", "proyectos", "indicadores", "seguimiento",
                    "resumen"
                ),
            }
            for clave, nombre in gerencial.SECCIONES.items()
        ],
        "nota": (
            "Las secciones acotadas al periodo reportan lo que ocurrió dentro de él: eventos, "
            "avances, mediciones y revisiones. Las demás describen el estado al cierre del "
            "periodo, porque un riesgo o un control no «ocurren» dentro de un mes."
        ),
        "formato": "Word (.docx), con texto explicativo además de los cuadros, para revisarlo "
                   "y darle la forma final antes de presentarlo.",
    }


@router.get("/gerencial.docx", summary="Descargar el reporte gerencial")
def gerencial_docx(
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("reporte:exportar")),
    secciones: str = Query(
        "resumen,perfil,riesgos,controles,planes,proyectos,eventos,indicadores,apetito,"
        "seguimiento,metodologia",
        description="Claves separadas por coma. Vacío o inválidas dan el reporte integral.",
    ),
    desde: date | None = Query(None, description="Inicio del periodo; por defecto, hace 3 meses"),
    hasta: date | None = Query(None, description="Fin del periodo; por defecto, hoy"),
    titulo: str | None = Query(None, description="Si se omite, se deriva de las secciones"),
) -> Response:
    """
    Documento de Word con texto explicativo y cuadros, por tema o integral.

    El texto se redacta a partir de las cifras reales: si no hay planes vencidos el párrafo lo
    dice, y si un indicador se deterioró lo señala con sus valores. Es un borrador para que el
    área de riesgos lo revise y le dé la forma definitiva, no un documento final.
    """
    hasta = hasta or date.today()
    desde = desde or (hasta - timedelta(days=90))
    if desde > hasta:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de inicio del periodo no puede ser posterior a la de fin.",
        )

    elegidas = [s.strip() for s in (secciones or "").split(",") if s.strip()]
    validas = [s for s in elegidas if s in gerencial.SECCIONES]
    if not validas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "No se indicó ninguna sección válida.",
                "detalles": [
                    f"Secciones disponibles: {', '.join(gerencial.SECCIONES)}.",
                ],
            },
        )

    contenido = gerencial.generar(
        db, validas, desde, hasta, autor=autor.nombre, titulo=titulo
    )
    auditoria.registrar(
        db, usuario=autor, accion="exportar", entidad="reporte",
        descripcion=(
            f"Se exportó el reporte gerencial en Word del {desde:%d/%m/%Y} al "
            f"{hasta:%d/%m/%Y}, con las secciones: "
            f"{', '.join(gerencial.SECCIONES[s] for s in validas)}."
        ),
        ruta=str(request.url.path),
        origen_ip=request.client.host if request.client else None,
    )
    return _descarga(
        contenido,
        _nombre_archivo("Gerencial", "docx"),
        TIPO_WORD,
    )


@router.get("/consolidado.xlsx", summary="Descargar el reporte consolidado")
def consolidado(
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("reporte:exportar")),
) -> Response:
    contenido = svc.generar_consolidado(db)
    auditoria.registrar(
        db, usuario=autor, accion="exportar", entidad="reporte",
        descripcion="Se exportó el reporte consolidado en Excel.",
        ruta=str(request.url.path),
        origen_ip=request.client.host if request.client else None,
    )
    return _descarga(contenido, _nombre_archivo("Consolidado", "xlsx"), TIPO_EXCEL)


@router.get("/{nombre}.xlsx", summary="Descargar un reporte en Excel")
def excel(
    nombre: str,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("reporte:exportar")),
) -> Response:
    _validar_reporte(nombre)
    contenido = svc.generar_excel(db, nombre)
    auditoria.registrar(
        db, usuario=autor, accion="exportar", entidad="reporte",
        descripcion=f"Se exportó el reporte «{svc.REPORTES[nombre]['titulo']}» en Excel.",
        ruta=str(request.url.path),
        origen_ip=request.client.host if request.client else None,
    )
    return _descarga(
        contenido, _nombre_archivo(svc.REPORTES[nombre]["hoja"], "xlsx"), TIPO_EXCEL
    )


@router.get("/{nombre}.csv", summary="Descargar un reporte en CSV")
def csv_(
    nombre: str,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("reporte:exportar")),
) -> Response:
    """
    Misma información en texto delimitado por punto y coma.

    Se usa punto y coma y no coma porque Excel en configuración regional peruana espera
    ese separador, y con coma abriría todo el contenido en una sola columna.
    """
    _validar_reporte(nombre)
    contenido = svc.generar_csv(db, nombre)
    auditoria.registrar(
        db, usuario=autor, accion="exportar", entidad="reporte",
        descripcion=f"Se exportó el reporte «{svc.REPORTES[nombre]['titulo']}» en CSV.",
        ruta=str(request.url.path),
        origen_ip=request.client.host if request.client else None,
    )
    return _descarga(
        contenido, _nombre_archivo(svc.REPORTES[nombre]["hoja"], "csv"),
        "text/csv; charset=utf-8",
    )
