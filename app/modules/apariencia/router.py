"""Rutas de personalización de la apariencia (/api/apariencia)."""
from __future__ import annotations


from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from app.core.deps import DbSession, requiere
from app.core.database import SessionLocal
from app.domain.models import Usuario
from app.modules.apariencia import service as svc
from app.modules.auditoria import service as auditoria

router = APIRouter(prefix="/api/apariencia", tags=["Apariencia"])


class Personalizacion(BaseModel):
    colores: dict[str, str] | None = Field(
        default=None,
        description="Clave del color y su valor hexadecimal. Un valor vacío devuelve ese "
                    "color a su valor de fábrica.",
    )
    tipografias: dict[str, str] | None = None
    texto: dict[str, str] | None = Field(
        default=None, description="Sigla y sufijo del membrete",
    )


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Hoja de estilos y logotipo — sin sesión, a propósito
#
# El navegador pide la hoja de estilos y el logotipo antes de que exista una sesión, en la
# pantalla de ingreso, y una etiqueta <link> no envía el encabezado de autorización. Ambos
# recursos exponen únicamente colores, tipografías y una imagen institucional: no hay
# información de riesgos en ellos.
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/tema.css", include_in_schema=False)
def hoja_tema() -> Response:
    """Variables personalizadas, para cargarse después de la hoja base."""
    with SessionLocal() as sesion:
        contenido = svc.hoja_css(sesion)
    return Response(
        content=contenido,
        media_type="text/css",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/logo", include_in_schema=False)
def ver_logo() -> Response:
    archivo = svc.ruta_logo()
    if archivo is None:
        return Response(status_code=204)
    return FileResponse(
        archivo,
        media_type=svc.EXTENSIONES_LOGO.get(archivo.suffix, "application/octet-stream"),
        headers={"Cache-Control": "no-cache"},
    )


# ═════════════════════════════════════════════════════════════════════════════
# Consulta y edición
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", summary="Personalización vigente y qué se puede cambiar")
def ver(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    """
    Lo que la entidad haya personalizado, junto con el catálogo de lo personalizable.

    Un valor ausente significa que ese elemento conserva su apariencia de fábrica. No se
    devuelven los valores originales como si estuvieran configurados: así queda claro qué se
    cambió y qué no, y restablecer es borrar y no reescribir.
    """
    datos = svc.vigente(db)
    return {
        "personalizado": bool(
            (datos.get("colores") or {}) or (datos.get("tipografias") or {})
            or (datos.get("texto") or {}) or svc.logo_cargado() is not None
        ),
        "colores": datos.get("colores") or {},
        "tipografias": datos.get("tipografias") or {},
        "texto": datos.get("texto") or {},
        # «presente» significa que la entidad CARGÓ un logotipo, no que haya uno en
        # pantalla: la marca institucional viaja con el sistema y siempre se muestra.
        # Confundir las dos cosas haría que «Restablecer» pareciera no haber hecho nada.
        "logo": (
            {"presente": True, "de_fabrica": False,
             "formato": svc.logo_cargado().suffix.lstrip("."),
             "tamano_bytes": svc.logo_cargado().stat().st_size}
            if svc.logo_cargado() else {"presente": False, "de_fabrica": True}
        ),
        "catalogo": {
            "colores": [
                {k: v for k, v in color.items() if k != "sobre"} for color in svc.COLORES
            ],
            "tipografias": list(svc.TIPOGRAFIAS),
            "familias": list(svc.FAMILIAS_DISPONIBLES),
            "formatos_logo": sorted(svc.EXTENSIONES_LOGO),
            "max_logo_kb": svc.MAX_LOGO_KB,
        },
        "advertencias": svc.advertencias(db, {}),
        "notas": [
            "Lo que no cambies conserva su apariencia actual: esta pantalla no reescribe la "
            "hoja de estilos, solo añade encima las variables que modifiques.",
            "El verde, el ámbar y el rojo comunican criticidad y semáforo. Se pueden cambiar, "
            "pero conviene que sigan leyéndose como lo que significan: en un reporte al "
            "Comité, un «Muy alto» en color frío no transmite lo mismo.",
            "Las tipografías se eligen entre las que ya están instaladas en Windows y macOS. "
            "El sistema debe funcionar sin conexión, así que no se descargan familias.",
        ],
    }


@router.post("/previsualizar", summary="Contraste de una combinación, sin guardarla")
def previsualizar(
    datos: Personalizacion,
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
) -> dict:
    """
    Revisa la legibilidad de una combinación antes de aplicarla.

    No bloquea nada: la identidad la decide la entidad. Pero un acento claro con texto claro
    produce botones que no se leen, y es mejor saberlo antes de guardar.
    """
    contenido = datos.model_dump(exclude_none=True)
    problemas = svc.validar(contenido)
    return {
        "valida": not problemas,
        "problemas": problemas,
        "advertencias": svc.advertencias(db, contenido),
        "hoja_resultante": svc.hoja_css(db) if not contenido else None,
    }


@router.put("", summary="Guardar la personalización")
def guardar(
    datos: Personalizacion,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    contenido = datos.model_dump(exclude_none=True)
    resultado = svc.guardar(db, contenido)

    cambiados = sorted(
        list((contenido.get("colores") or {}))
        + list((contenido.get("tipografias") or {}))
        + list((contenido.get("texto") or {}))
    )
    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="apariencia",
        descripcion=(
            "Se ajustó la apariencia del sistema. Elementos modificados: "
            + (", ".join(cambiados) if cambiados else "ninguno") + "."
        ),
        despues=resultado, ruta=str(request.url.path), origen_ip=_ip(request),
        confirmar=False,
    )
    db.commit()

    return {
        "mensaje": "Apariencia actualizada. Recarga la pantalla para verla aplicada.",
        "personalizacion": resultado,
        "advertencias": svc.advertencias(db, {}),
    }


@router.post("/logo", summary="Cargar el logotipo")
async def cargar_logo(
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
    archivo: UploadFile = File(..., description="PNG, JPG, SVG o WEBP"),
) -> dict:
    """
    Reemplaza el logotipo del membrete.

    Un SVG con código ejecutable se rechaza: el logotipo se muestra en todas las pantallas,
    así que un script incrustado en él se ejecutaría en la sesión de cada usuario.
    """
    resultado = await svc.guardar_logo(archivo)
    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="apariencia",
        descripcion=(
            f"Se cargó el logotipo «{resultado['nombre_original']}» "
            f"({resultado['tamano_bytes']:,} bytes)."
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"mensaje": "Logotipo actualizado.", **resultado}


@router.delete("/logo", summary="Quitar el logotipo")
def borrar_logo(
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    retirado = svc.quitar_logo()
    if retirado:
        auditoria.registrar(
            db, usuario=autor, accion="configurar", entidad="apariencia",
            descripcion="Se retiró el logotipo; el membrete vuelve a mostrar la sigla.",
            ruta=str(request.url.path), origen_ip=_ip(request),
        )
    return {
        "mensaje": "Logotipo retirado." if retirado else "No había ningún logotipo cargado.",
        "retirado": retirado,
    }


@router.post("/restablecer", summary="Volver a la apariencia de fábrica")
def restablecer(
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    """
    Borra toda la personalización, incluido el logotipo.

    Se elimina el parámetro en lugar de escribir los valores originales, así que el sistema
    vuelve a leerlos de la hoja de estilos y no queda una copia que pueda quedar desalineada.
    """
    svc.restablecer(db)
    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="apariencia",
        descripcion="Se restableció la apariencia de fábrica y se retiró el logotipo.",
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {"mensaje": "Apariencia restablecida. Recarga la pantalla."}
