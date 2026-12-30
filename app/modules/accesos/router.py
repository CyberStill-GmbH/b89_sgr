"""Rutas de la matriz de accesos y los permisos temporales (/api/accesos)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from sqlalchemy import select
from app.core.deps import DbSession, requiere
from app.domain.models import (
    AccesoMatriz, Aplicativo, Cargo, PantallaAplicativo, PerfilAcceso, PermisoTemporal, Usuario,
)
from app.modules.accesos import service as svc
from app.modules.auditoria import service as auditoria

router = APIRouter(prefix="/api/accesos", tags=["Matriz de accesos"])


class CargoEntrada(BaseModel):
    nombre: str = Field(min_length=2, max_length=160)
    area_id: int | None = None
    descripcion: str | None = None


class AplicativoEntrada(BaseModel):
    nombre: str = Field(min_length=2, max_length=160)
    descripcion: str | None = None
    responsable: str | None = Field(default=None, max_length=160)
    critico: bool = False
    activo_informacion_id: int | None = None


class CargoCambio(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=160)
    area_id: int | None = None
    descripcion: str | None = None
    activo: bool | None = None


class AplicativoCambio(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=160)
    descripcion: str | None = None
    responsable: str | None = Field(default=None, max_length=160)
    critico: bool | None = None
    activo_informacion_id: int | None = None
    activo: bool | None = None


class PerfilEntrada(BaseModel):
    nombre: str = Field(min_length=2, max_length=80)
    descripcion: str | None = None
    privilegiado: bool = Field(
        default=False,
        description="Marca los perfiles que conceden privilegios amplios, para poder responder "
                    "«cuántos cargos tienen acceso administrativo» sin depender de cómo se "
                    "llame el perfil en cada aplicativo.",
    )
    orden: int = 50


class PerfilCambio(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=80)
    descripcion: str | None = None
    privilegiado: bool | None = None
    orden: int | None = None


class PantallaEntrada(BaseModel):
    nombre: str = Field(min_length=2, max_length=160)
    descripcion: str | None = None
    orden: int = 100
    sensible: bool = Field(
        default=False,
        description="Márcala si su uso indebido tiene consecuencia directa: aprobar un "
                    "desembolso, modificar una tasa, cerrar un periodo.",
    )


class PantallaCambio(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=160)
    descripcion: str | None = None
    orden: int | None = None
    sensible: bool | None = None
    activa: bool | None = None


class AsignacionPantalla(BaseModel):
    perfil_id: int
    pantalla_id: int
    nivel: str = Field(
        default="",
        description="«lectura», «escritura», o vacío para retirar el acceso.",
    )
    observacion: str | None = None


class CeldaEntrada(BaseModel):
    cargo_id: int
    aplicativo_id: int
    perfil_id: int
    observacion: str | None = None
    aprobado_por: str | None = Field(default=None, max_length=160)
    fecha_aprobacion: date | None = None


class PermisoEntrada(BaseModel):
    persona: str = Field(min_length=3, max_length=160)
    cargo_id: int | None = None
    aplicativo_id: int
    perfil_id: int
    motivo: str = Field(min_length=10, max_length=2000)
    solicitado_por: str | None = Field(default=None, max_length=160)
    aprobado_por: str = Field(min_length=3, max_length=160)
    fecha_inicio: date
    fecha_fin: date

    # Quién ejecuta el retiro. Es a este área o persona a quien llega el aviso de
    # vencimiento, no a quien aprobó: retirar un acceso lo hace mesa de ayuda o
    # infraestructura, y avisar a la gerencia que lo autorizó no consigue que se retire.
    ejecutor_tipo: str | None = None
    ejecutor_area_id: int | None = None
    ejecutor_usuario_id: int | None = None


class EjecutorEntrada(BaseModel):
    tipo: str | None = Field(
        default=None,
        description="«area» o «usuario». Con null se retira la designación.",
    )
    area_id: int | None = None
    usuario_id: int | None = None
    observacion: str | None = None


class RevocacionEntrada(BaseModel):
    constancia: str | None = Field(
        default=None, max_length=2000,
        description="Cómo se retiró el acceso en el aplicativo: quién lo hizo, con qué ticket. "
                    "Revocar acá es una anotación; sin la constancia no prueba nada.",
    )


class PermisoSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    persona: str
    cargo_id: int | None
    aplicativo_id: int
    perfil_id: int
    motivo: str
    solicitado_por: str | None
    aprobado_por: str
    fecha_inicio: date
    fecha_fin: date
    estado: str
    dias_restantes: int | None
    revocado_en: date | None
    revocado_por: str | None
    constancia_revocacion: str | None


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Catálogos
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/catalogos", summary="Cargos, aplicativos y perfiles")
def catalogos(db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))) -> dict:
    """Los tres catálogos que estructuran la matriz, con lo necesario para llenarla."""
    from sqlalchemy import select

    svc.sembrar_perfiles(db)
    db.commit()
    return {
        "cargos": [
            {"id": c.id, "nombre": c.nombre, "activo": c.activo,
             "area": c.area.nombre if c.area else None, "descripcion": c.descripcion}
            for c in db.execute(select(Cargo).order_by(Cargo.nombre)).scalars().all()
        ],
        "aplicativos": [
            {"id": a.id, "nombre": a.nombre, "activo": a.activo, "critico": a.critico,
             "responsable": a.responsable, "descripcion": a.descripcion}
            for a in db.execute(select(Aplicativo).order_by(Aplicativo.nombre)).scalars().all()
        ],
        "perfiles": [
            {"id": p.id, "nombre": p.nombre, "privilegiado": p.privilegiado,
             "descripcion": p.descripcion, "orden": p.orden}
            for p in db.execute(
                select(PerfilAcceso).order_by(PerfilAcceso.orden, PerfilAcceso.nombre)
            ).scalars().all()
        ],
    }


@router.get("/cargos", summary="Cargos registrados")
def listar_cargos(
    db: DbSession, _: Usuario = Depends(requiere("acceso:ver")),
) -> list[dict]:
    """
    El catálogo de cargos. Faltaba: se podían crear y modificar, pero no listar.

    Lo necesita el alta de usuarios, para que el cargo se elija de una lista en lugar de
    escribirse. Escrito a mano produce variantes de la misma cosa —«Analista Contable»,
    «ANALISTA CONTABLE»— y la matriz de accesos, que se arma por cargo, no puede cruzarlas.
    """
    cargos = db.execute(
        select(Cargo).where(Cargo.activo == True).order_by(Cargo.nombre)
    ).scalars().all()
    return [
        {"id": c.id, "nombre": c.nombre, "area_id": c.area_id,
         "descripcion": c.descripcion}
        for c in cargos
    ]


@router.post("/cargos", status_code=201, summary="Registrar un cargo")
def crear_cargo(
    datos: CargoEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    cargo = svc.crear_cargo(db, datos.nombre, datos.area_id, datos.descripcion)
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="cargo", entidad_id=cargo.id,
        descripcion=f"Se registró el cargo «{cargo.nombre}».",
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"id": cargo.id, "nombre": cargo.nombre}


@router.patch("/cargos/{cargo_id}", summary="Modificar un cargo")
def editar_cargo(
    cargo_id: int, datos: CargoCambio, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """
    Cambia el nombre, el área, la descripción o el estado de un cargo.

    Renombrar es imprescindible: recursos humanos cambia la denominación de los puestos, y sin
    poder editarla habría que crear un cargo nuevo, rehacer su fila de la matriz y perder el
    histórico de lo aprobado. El identificador no cambia, así que la matriz y los permisos siguen
    apuntando al mismo cargo.
    """
    cargo = db.get(Cargo, cargo_id)
    if cargo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el cargo indicado.")
    antes = cargo.nombre
    svc.editar_cargo(db, cargo, datos.model_dump(exclude_unset=True))
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="cargo", entidad_id=cargo.id,
        descripcion=(
            f"Se modificó el cargo «{antes}»"
            + (f", que ahora se llama «{cargo.nombre}»." if antes != cargo.nombre else ".")
            + (" Quedó inactivo: sale de la matriz vigente y conserva su histórico."
               if not cargo.activo else "")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"id": cargo.id, "nombre": cargo.nombre, "activo": cargo.activo}


@router.get("/cargos/{cargo_id}/dependencias", summary="Qué depende de un cargo")
def dependencias_cargo(
    cargo_id: int, db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))
) -> dict:
    cargo = db.get(Cargo, cargo_id)
    if cargo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el cargo indicado.")
    colgando = svc.dependencias_de(db, "cargo", cargo_id)
    return {
        "nombre": cargo.nombre, "dependencias": colgando, "eliminable": not colgando,
        "motivo_no_eliminable": (
            "Tiene " + ", ".join(colgando) + ". Desactívalo en lugar de borrarlo: sale de la "
            "matriz vigente y el histórico se conserva."
        ) if colgando else None,
    }


@router.delete("/cargos/{cargo_id}", summary="Eliminar un cargo creado por error")
def eliminar_cargo(
    cargo_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    cargo = db.get(Cargo, cargo_id)
    if cargo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el cargo indicado.")
    nombre = cargo.nombre
    svc.eliminar_catalogo(db, cargo, "cargo")
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="cargo", entidad_id=cargo_id,
        descripcion=f"Se eliminó el cargo «{nombre}», que no tenía accesos declarados.",
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"mensaje": f"Se eliminó el cargo «{nombre}»."}


@router.patch("/aplicativos/{aplicativo_id}", summary="Modificar un aplicativo")
def editar_aplicativo(
    aplicativo_id: int, datos: AplicativoCambio, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    aplicativo = db.get(Aplicativo, aplicativo_id)
    if aplicativo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el aplicativo indicado.")
    antes = aplicativo.nombre
    svc.editar_aplicativo(db, aplicativo, datos.model_dump(exclude_unset=True))
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="aplicativo", entidad_id=aplicativo.id,
        descripcion=(
            f"Se modificó el aplicativo «{antes}»"
            + (f", que ahora se llama «{aplicativo.nombre}»."
               if antes != aplicativo.nombre else ".")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"id": aplicativo.id, "nombre": aplicativo.nombre, "activo": aplicativo.activo}


@router.get("/aplicativos/{aplicativo_id}/dependencias",
            summary="Qué depende de un aplicativo")
def dependencias_aplicativo(
    aplicativo_id: int, db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))
) -> dict:
    aplicativo = db.get(Aplicativo, aplicativo_id)
    if aplicativo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el aplicativo indicado.")
    colgando = svc.dependencias_de(db, "aplicativo", aplicativo_id)
    return {
        "nombre": aplicativo.nombre, "dependencias": colgando, "eliminable": not colgando,
        "motivo_no_eliminable": (
            "Tiene " + ", ".join(colgando) + ". Desactívalo en lugar de borrarlo."
        ) if colgando else None,
    }


@router.delete("/aplicativos/{aplicativo_id}", summary="Eliminar un aplicativo")
def eliminar_aplicativo(
    aplicativo_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    aplicativo = db.get(Aplicativo, aplicativo_id)
    if aplicativo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el aplicativo indicado.")
    nombre = aplicativo.nombre
    svc.eliminar_catalogo(db, aplicativo, "aplicativo")
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="aplicativo", entidad_id=aplicativo_id,
        descripcion=f"Se eliminó el aplicativo «{nombre}», que no tenía accesos declarados.",
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"mensaje": f"Se eliminó el aplicativo «{nombre}»."}




@router.post("/aplicativos", status_code=201, summary="Registrar un aplicativo")
def crear_aplicativo(
    datos: AplicativoEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    aplicativo = svc.crear_aplicativo(db, **datos.model_dump())
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="aplicativo", entidad_id=aplicativo.id,
        descripcion=f"Se registró el aplicativo «{aplicativo.nombre}»"
                    + (" (crítico)." if aplicativo.critico else "."),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"id": aplicativo.id, "nombre": aplicativo.nombre}


@router.post("/perfiles", status_code=201, summary="Registrar un perfil de acceso")
def crear_perfil(
    datos: PerfilEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """
    Añade un nivel de acceso al catálogo.

    El catálogo es editable porque cada aplicativo nombra sus perfiles a su manera y una lista
    cerrada en el código no serviría. Se puede crear al vuelo mientras se llena la matriz.
    """
    perfil = svc.crear_perfil(
        db, datos.nombre, datos.privilegiado, datos.descripcion, datos.orden
    )
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="perfil_acceso", entidad_id=perfil.id,
        descripcion=f"Se añadió el perfil de acceso «{perfil.nombre}»"
                    + (" marcado como privilegiado." if perfil.privilegiado else "."),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"id": perfil.id, "nombre": perfil.nombre, "privilegiado": perfil.privilegiado}


# ═════════════════════════════════════════════════════════════════════════════
# La matriz
# ═════════════════════════════════════════════════════════════════════════════


@router.patch("/perfiles/{perfil_id}", summary="Modificar un perfil de acceso")
def editar_perfil(
    perfil_id: int, datos: PerfilCambio, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """
    Cambia un perfil del catálogo.

    Renombrarlo es lo habitual: el nombre viene del aplicativo, y los aplicativos renombran sus
    perfiles. El identificador no cambia, así que la matriz, los permisos temporales y el mapeo de
    pantallas siguen apuntando al mismo perfil.
    """
    perfil = db.get(PerfilAcceso, perfil_id)
    if perfil is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el perfil indicado.")
    antes = perfil.nombre
    era_privilegiado = perfil.privilegiado
    svc.editar_perfil(db, perfil, datos.model_dump(exclude_unset=True))
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="perfil_acceso", entidad_id=perfil.id,
        descripcion=(
            f"Se modificó el perfil de acceso «{antes}»"
            + (f", que ahora se llama «{perfil.nombre}»." if antes != perfil.nombre else ".")
            + (" Pasó a estar marcado como privilegiado."
               if perfil.privilegiado and not era_privilegiado else "")
            + (" Dejó de estar marcado como privilegiado."
               if era_privilegiado and not perfil.privilegiado else "")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"id": perfil.id, "nombre": perfil.nombre, "privilegiado": perfil.privilegiado}


@router.get("/perfiles/{perfil_id}/dependencias", summary="Qué usa un perfil")
def dependencias_perfil(
    perfil_id: int, db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))
) -> dict:
    perfil = db.get(PerfilAcceso, perfil_id)
    if perfil is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el perfil indicado.")
    colgando = svc.dependencias_de_perfil(db, perfil_id)
    return {
        "nombre": perfil.nombre, "dependencias": colgando, "eliminable": not colgando,
        "motivo_no_eliminable": (
            "Lo usan " + ", ".join(colgando) + ". Reasigna esas celdas o permisos a otro perfil "
            "antes de borrarlo."
        ) if colgando else None,
    }


@router.delete("/perfiles/{perfil_id}", summary="Eliminar un perfil sin usar")
def eliminar_perfil(
    perfil_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    perfil = db.get(PerfilAcceso, perfil_id)
    if perfil is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el perfil indicado.")
    nombre = perfil.nombre
    svc.eliminar_perfil(db, perfil)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="perfil_acceso", entidad_id=perfil_id,
        descripcion=f"Se eliminó el perfil de acceso «{nombre}», que no estaba en uso.",
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"mensaje": f"Se eliminó el perfil «{nombre}»."}


# ── Pantallas de un aplicativo y qué concede cada perfil ─────────────────────


@router.get("/aplicativos/{aplicativo_id}/mapeo",
            summary="Perfiles × pantallas de un aplicativo")
def mapeo(
    aplicativo_id: int, db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))
) -> dict:
    """
    Qué pantallas del aplicativo concede cada perfil, y con qué nivel.

    Es el nivel de detalle que falta para poder juzgar la matriz. Saber que el Cajero tiene perfil
    «Usuario» en el core no permite decidir si el acceso es adecuado: hay que saber qué permite ese
    perfil. Sin esto, aprobar una matriz es aprobar nombres cuyo contenido nadie documentó.

    Se listan solo los perfiles que se usan en ESE aplicativo, más los que ya tienen alguna
    pantalla mapeada: mostrar el catálogo completo llenaría la rejilla de perfiles que no aplican.
    """
    return svc.mapeo_de_aplicativo(db, aplicativo_id)


@router.post("/aplicativos/{aplicativo_id}/pantallas", status_code=201,
             summary="Registrar una pantalla del aplicativo")
def crear_pantalla(
    aplicativo_id: int, datos: PantallaEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    pantalla = svc.crear_pantalla(db, aplicativo_id, **datos.model_dump())
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="pantalla_aplicativo",
        entidad_id=pantalla.id,
        descripcion=(
            f"Se registró la pantalla «{pantalla.nombre}» del aplicativo "
            f"«{pantalla.aplicativo.nombre}»"
            + (" marcada como sensible." if pantalla.sensible else ".")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"id": pantalla.id, "nombre": pantalla.nombre, "sensible": pantalla.sensible}


@router.patch("/pantallas/{pantalla_id}", summary="Modificar una pantalla")
def editar_pantalla(
    pantalla_id: int, datos: PantallaCambio, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    pantalla = db.get(PantallaAplicativo, pantalla_id)
    if pantalla is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la pantalla indicada.")
    antes = pantalla.nombre
    svc.editar_pantalla(db, pantalla, datos.model_dump(exclude_unset=True))
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="pantalla_aplicativo",
        entidad_id=pantalla.id,
        descripcion=(
            f"Se modificó la pantalla «{antes}» de «{pantalla.aplicativo.nombre}»"
            + (f", que ahora se llama «{pantalla.nombre}»." if antes != pantalla.nombre else ".")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"id": pantalla.id, "nombre": pantalla.nombre, "activa": pantalla.activa}


@router.delete("/pantallas/{pantalla_id}", summary="Eliminar una pantalla")
def eliminar_pantalla(
    pantalla_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """
    Borra la pantalla y las asignaciones de perfil que la referenciaban.

    Acá sí se borra en cascada, al contrario que con los cargos: una asignación sobre una pantalla
    que ya no existe no documenta nada.
    """
    pantalla = db.get(PantallaAplicativo, pantalla_id)
    if pantalla is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la pantalla indicada.")
    nombre, aplicativo = pantalla.nombre, pantalla.aplicativo.nombre
    retiradas = svc.eliminar_pantalla(db, pantalla)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="pantalla_aplicativo",
        descripcion=(
            f"Se eliminó la pantalla «{nombre}» de «{aplicativo}»"
            + (f" y las {retiradas} asignación(es) de perfil que la referenciaban."
               if retiradas else ".")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"mensaje": f"Se eliminó la pantalla «{nombre}».", "asignaciones_retiradas": retiradas}


@router.put("/mapeo", summary="Fijar el nivel de un perfil sobre una pantalla")
def asignar_pantalla(
    datos: AsignacionPantalla, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """Con nivel vacío se retira el acceso: en la pantalla es el mismo gesto."""
    pantalla = db.get(PantallaAplicativo, datos.pantalla_id)
    perfil = db.get(PerfilAcceso, datos.perfil_id)
    fila = svc.asignar_pantalla(
        db, datos.perfil_id, datos.pantalla_id, datos.nivel, datos.observacion)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="perfil_pantalla",
        entidad_id=fila.id if fila else None,
        descripcion=(
            f"Mapeo de accesos: el perfil «{perfil.nombre if perfil else '?'}» en la pantalla "
            f"«{pantalla.nombre if pantalla else '?'}» de "
            f"«{pantalla.aplicativo.nombre if pantalla else '?'}» "
            + (f"queda con nivel {fila.nivel}." if fila else "queda sin acceso.")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {
        "perfil": perfil.nombre if perfil else None,
        "pantalla": pantalla.nombre if pantalla else None,
        "nivel": fila.nivel if fila else None,
    }


@router.post("/matriz/sincronizar-sgr", summary="Rellenar la columna del propio SGR")
def sincronizar_sgr(
    request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """
    Pone al día la columna del SGR con los perfiles realmente asignados.

    Es un dato que el sistema ya tiene: qué cuentas existen, qué cargo tiene cada una y qué
    perfil se le dio. Copiarlo a mano a la matriz garantiza que se desactualice, y ese desfase
    es justo lo que una revisión de accesos busca encontrar.
    """
    resultado = svc.sincronizar_sgr(db)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="acceso_matriz",
        descripcion=(
            f"Se sincronizó la columna «{resultado['aplicativo']}» de la matriz: "
            f"{resultado['cargos_con_acceso']} cargo(s) con acceso, "
            f"{resultado['cargos_sin_cuentas']} sin cuentas."
        ),
        ruta=str(request.url.path),
    )
    return {
        **resultado,
        "mensaje": (
            f"{resultado['cargos_con_acceso']} cargo(s) con perfil en el SGR. "
            + (f"Se crearon los perfiles: {', '.join(resultado['perfiles_creados'])}. "
               if resultado["perfiles_creados"] else "")
            + "Esta columna la mantiene el sistema: no hace falta editarla a mano."
        ),
    }


@router.get("/matriz", summary="La matriz completa")
def ver_matriz(
    db: DbSession,
    _: Usuario = Depends(requiere("acceso:ver")),
    incluir_inactivos: bool = Query(False),
) -> dict:
    """
    Cargos como filas, aplicativos como columnas, y el perfil en cada cruce.

    Se devuelve la rejilla armada y no una lista de celdas: con cuarenta cargos y treinta
    aplicativos, rearmarla en el navegador serían mil doscientas búsquedas por redibujado.

    El resumen incluye la **cobertura**, que es la cifra que conviene mirar primero: una matriz a
    medio llenar da una falsa sensación de control, porque lo que no aparece no significa «sin
    acceso» sino «no se revisó».
    """
    svc.sembrar_perfiles(db)
    db.commit()
    return svc.matriz(db, incluir_inactivos)


@router.put("/matriz", summary="Fijar el acceso de un cargo en un aplicativo")
def asignar_celda(
    datos: CeldaEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """Fija el perfil de una celda. Si ya había uno, lo reemplaza."""
    anterior = db.execute(
        __import__("sqlalchemy").select(AccesoMatriz).where(
            AccesoMatriz.cargo_id == datos.cargo_id,
            AccesoMatriz.aplicativo_id == datos.aplicativo_id,
        )
    ).scalar_one_or_none()
    perfil_anterior = anterior.perfil.nombre if anterior else None

    celda = svc.asignar(
        db, datos.cargo_id, datos.aplicativo_id, datos.perfil_id,
        datos.observacion, datos.aprobado_por, datos.fecha_aprobacion,
    )
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="acceso_matriz", entidad_id=celda.id,
        descripcion=(
            f"Matriz de accesos: «{celda.cargo.nombre}» en «{celda.aplicativo.nombre}» "
            + (f"pasó de «{perfil_anterior}» a «{celda.perfil.nombre}»."
               if perfil_anterior else f"queda con perfil «{celda.perfil.nombre}».")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {
        "cargo": celda.cargo.nombre,
        "aplicativo": celda.aplicativo.nombre,
        "perfil": celda.perfil.nombre,
        "privilegiado": celda.perfil.privilegiado,
    }


@router.delete("/matriz/{cargo_id}/{aplicativo_id}", summary="Quitar un acceso de la matriz")
def quitar_celda(
    cargo_id: int, aplicativo_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """
    Borra la celda: el cargo queda sin acceso declarado a ese aplicativo.

    Es distinto de asignar el perfil «Sin acceso». Borrar significa que nadie se pronunció;
    «Sin acceso» significa que alguien decidió que no debe tenerlo. En una revisión, la primera
    es un hueco y la segunda una decisión.
    """
    cargo = db.get(Cargo, cargo_id)
    aplicativo = db.get(Aplicativo, aplicativo_id)
    if not svc.quitar(db, cargo_id, aplicativo_id):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Esa combinación no tiene ningún acceso declarado."
        )
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="acceso_matriz",
        descripcion=(
            f"Matriz de accesos: se retiró el acceso de "
            f"«{cargo.nombre if cargo else cargo_id}» a "
            f"«{aplicativo.nombre if aplicativo else aplicativo_id}». Queda sin declarar, que "
            "no es lo mismo que declarar «Sin acceso»."
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    return {"mensaje": "Acceso retirado de la matriz."}


# ═════════════════════════════════════════════════════════════════════════════
# Permisos temporales
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/permisos", summary="Permisos temporales")
def listar_permisos(
    db: DbSession,
    _: Usuario = Depends(requiere("acceso:ver")),
    estado: str | None = Query(None, description="Vigente, Revocado o Vencido"),
    aplicativo_id: int | None = None,
    persona: str | None = None,
    por_vencer_en: int | None = Query(None, description="Vigentes que vencen en N días"),
) -> Any:
    """
    Los permisos, con la indicación de si tienen sustento adjunto.

    El sustento —normalmente el correo que autoriza el acceso— se adjunta con el módulo de
    evidencias que ya existe. Acá solo se informa si hay o no, porque es la columna que se mira
    al revisar: un permiso sin respaldo dice qué se decidió pero no prueba que se autorizara.
    """
    filas = svc.listar_permisos(db, estado, aplicativo_id, persona, por_vencer_en)
    respaldados = svc.con_sustento(db, "permiso_temporal", [p.id for p in filas])
    salida = []
    for permiso in filas:
        datos = PermisoSalida.model_validate(permiso).model_dump()
        datos["tiene_sustento"] = permiso.id in respaldados
        salida.append(datos)
    return salida


@router.get("/ejecutores", summary="Áreas y personas que pueden ejecutar un retiro")
def ejecutores(db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))) -> dict:
    """
    Las áreas y las cuentas que pueden figurar como ejecutoras del retiro.

    El aviso de vencimiento va a quien **retira** el acceso, no a quien lo aprobó: retirar un
    acceso lo hace mesa de ayuda, infraestructura o el área que administra el aplicativo. Se
    informa quién no tiene correo, porque sin él el recordatorio no sale.
    """
    return svc.ejecutores_posibles(db)


@router.put("/permisos/{permiso_id}/ejecutor", summary="Designar quién retira el acceso")
def designar_ejecutor(
    permiso_id: int, datos: EjecutorEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> dict:
    """Designa el área o la persona a quien avisar cuando el plazo esté por terminar."""
    permiso = db.get(PermisoTemporal, permiso_id)
    if permiso is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el permiso indicado.")

    ejecutor = svc.fijar_ejecutor(
        db, "permiso_temporal", permiso_id, datos.tipo,
        datos.area_id, datos.usuario_id, datos.observacion,
    )
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="permiso_temporal", entidad_id=permiso_id,
        descripcion=(
            f"El retiro del acceso temporal de {permiso.persona} queda a cargo de "
            f"«{ejecutor.nombre}»"
            + (f", con aviso a {ejecutor.correo}." if ejecutor.correo
               else ". No tiene correo registrado, así que el recordatorio no saldrá por correo.")
            if ejecutor
            else f"Se retiró la designación de quién ejecuta el retiro del acceso de "
                 f"{permiso.persona}."
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    db.commit()

    if ejecutor is None:
        return {"designado": False,
                "mensaje": "Se retiró la designación. El aviso irá al responsable del aplicativo."}
    return {
        "designado": True,
        "tipo": ejecutor.tipo,
        "nombre": ejecutor.nombre,
        "correo": ejecutor.correo,
        "mensaje": f"El retiro queda a cargo de «{ejecutor.nombre}».",
        "aviso": (
            "No tiene correo registrado, así que el recordatorio no saldrá por correo. Sí "
            "aparecerá en la bandeja de avisos del sistema."
        ) if not ejecutor.correo else None,
    }


@router.get("/permisos/resumen", summary="Estado de los permisos temporales")
def resumen_permisos(db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))) -> dict:
    return svc.resumen_permisos(db)


@router.get("/permisos/excepciones", summary="Permisos que exceden lo que prevé la matriz")
def excepciones(db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))) -> dict:
    """
    Permisos vigentes o vencidos que conceden algo que la matriz no prevé para el cargo.

    Es la pregunta que hace útiles a los dos instrumentos juntos: no basta saber que hay
    permisos temporales, hay que saber cuáles dan más de lo ordinario, porque esos son los que
    importa revisar y retirar a tiempo.
    """
    filas = svc.excepciones(db)
    return {
        "excepciones": filas,
        "total": len(filas),
        "privilegiadas": sum(1 for x in filas if x["privilegiado"]),
        "vencidas_sin_revocar": sum(1 for x in filas if x["estado"] == "Vencido"),
    }


@router.post("/permisos", response_model=PermisoSalida, status_code=201,
             summary="Conceder un permiso temporal")
def crear_permiso(
    datos: PermisoEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> Any:
    """
    Registra un acceso concedido por un plazo.

    El sistema avisará antes del vencimiento y cuando venza sin revocarse, con el mismo motor de
    reglas que los planes y los indicadores.
    """
    cuerpo = datos.model_dump()
    ejecutor_tipo = cuerpo.pop("ejecutor_tipo", None)
    ejecutor_area = cuerpo.pop("ejecutor_area_id", None)
    ejecutor_usuario = cuerpo.pop("ejecutor_usuario_id", None)

    permiso = svc.crear_permiso(db, cuerpo)
    if ejecutor_tipo:
        svc.fijar_ejecutor(
            db, "permiso_temporal", permiso.id, ejecutor_tipo,
            ejecutor_area, ejecutor_usuario,
        )
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="permiso_temporal", entidad_id=permiso.id,
        descripcion=(
            f"Permiso temporal para {permiso.persona} en «{permiso.aplicativo.nombre}» con "
            f"perfil «{permiso.perfil.nombre}», del {permiso.fecha_inicio:%d/%m/%Y} al "
            f"{permiso.fecha_fin:%d/%m/%Y}. Aprobado por {permiso.aprobado_por}. "
            f"Motivo: {permiso.motivo}"
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    db.refresh(permiso)
    return permiso


@router.post("/permisos/{permiso_id}/revocar", response_model=PermisoSalida,
             summary="Registrar que el acceso se retiró")
def revocar_permiso(
    permiso_id: int, datos: RevocacionEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("acceso:administrar")),
) -> Any:
    """
    Anota que el acceso se retiró del aplicativo.

    El acceso se quita en el sistema correspondiente; esto lo documenta. Por eso conviene la
    constancia: sin decir quién lo hizo y con qué respaldo, la anotación no prueba nada.
    """
    permiso = db.get(PermisoTemporal, permiso_id)
    if permiso is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el permiso indicado.")

    dias_de_exceso = (date.today() - permiso.fecha_fin).days
    svc.revocar_permiso(db, permiso, autor.usuario, datos.constancia)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="permiso_temporal", entidad_id=permiso.id,
        descripcion=(
            f"Se registró la revocación del permiso temporal de {permiso.persona} en "
            f"«{permiso.aplicativo.nombre}». "
            + (f"El plazo había vencido {dias_de_exceso} día(s) antes. "
               if dias_de_exceso > 0 else "")
            + (f"Constancia: {datos.constancia}" if datos.constancia
               else "Sin constancia registrada.")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    db.refresh(permiso)
    return permiso


@router.get("/reporte.xlsx", summary="Reporte de accesos en Excel")
def reporte(
    request: Request, db: DbSession, autor: Usuario = Depends(requiere("acceso:ver"))
) -> Response:
    """
    Libro con tres hojas: la matriz, los permisos temporales y las excepciones.

    Es un libro propio y no una hoja del consolidado: el destinatario de este reporte es quien
    revisa accesos, y no le sirve recibirlo dentro de veinte hojas sobre riesgos operacionales.
    """
    from app.modules.accesos import reporte as generador

    contenido = generador.generar(db)
    auditoria.registrar(
        db, usuario=autor, accion="exportar", entidad="matriz_accesos",
        descripcion="Se exportó el reporte de la matriz de accesos y los permisos temporales.",
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    nombre = f"accesos_{date.today():%Y%m%d}.xlsx"
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


# Se declara al FINAL a propósito. FastAPI resuelve las rutas en orden de declaración, y con
# esta antes que «/permisos/resumen» la palabra «resumen» encajaría como el identificador del
# permiso: la consulta del resumen devolvería un error de validación en lugar de sus cifras.
@router.get("/permisos/{permiso_id}", summary="Detalle de un permiso temporal")
def ver_permiso(
    permiso_id: int, db: DbSession, _: Usuario = Depends(requiere("acceso:ver"))
) -> dict:
    """
    Todo lo de un permiso, con los nombres resueltos y su contraste con la matriz.

    La tabla no puede mostrar quince campos, así que el detalle va acá: quién lo solicitó, quién
    lo aprobó, quién registró el retiro y con qué constancia. Son las preguntas que se hacen al
    revisar un acceso, y estaban en la base sin forma de consultarlas.
    """
    permiso = db.get(PermisoTemporal, permiso_id)
    if permiso is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el permiso indicado.")

    previsto = None
    if permiso.cargo_id:
        celda = db.execute(
            __import__("sqlalchemy").select(AccesoMatriz).where(
                AccesoMatriz.cargo_id == permiso.cargo_id,
                AccesoMatriz.aplicativo_id == permiso.aplicativo_id,
            )
        ).scalar_one_or_none()
        previsto = celda.perfil.nombre if celda else None

    dias_exceso = None
    if permiso.estado == "Vencido":
        dias_exceso = (date.today() - permiso.fecha_fin).days
    elif permiso.estado == "Revocado" and permiso.revocado_en:
        dias_exceso = max(0, (permiso.revocado_en - permiso.fecha_fin).days)

    return {
        "id": permiso.id,
        "persona": permiso.persona,
        "cargo": permiso.cargo.nombre if permiso.cargo else None,
        "aplicativo": permiso.aplicativo.nombre,
        "aplicativo_critico": permiso.aplicativo.critico,
        "responsable_aplicativo": permiso.aplicativo.responsable,
        "perfil": permiso.perfil.nombre,
        "privilegiado": permiso.perfil.privilegiado,
        "motivo": permiso.motivo,
        "solicitado_por": permiso.solicitado_por,
        "aprobado_por": permiso.aprobado_por,
        "fecha_inicio": permiso.fecha_inicio,
        "fecha_fin": permiso.fecha_fin,
        "estado": permiso.estado,
        "dias_restantes": permiso.dias_restantes,
        "dias_de_exceso": dias_exceso,
        "revocado_en": permiso.revocado_en,
        "revocado_por": permiso.revocado_por,
        "constancia_revocacion": permiso.constancia_revocacion,
        "registrado_en": permiso.creado_en,
        "perfil_previsto_en_matriz": previsto,
        "excede_la_matriz": bool(previsto is None or previsto != permiso.perfil.nombre),
        "tiene_sustento": permiso.id in svc.con_sustento(
            db, "permiso_temporal", [permiso.id]),
    }
