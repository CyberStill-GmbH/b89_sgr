"""Rutas de responsables de gestión (/api/asignaciones y /api/mis-pendientes)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.core.deps import DbSession, UsuarioActual, requiere
from app.domain.models import Usuario
from app.modules.asignaciones import service as svc
from app.modules.auditoria import service as auditoria

router = APIRouter(tags=["Responsables de gestión"])


class AsignacionEntrada(BaseModel):
    usuario_id: int | None = Field(
        default=None,
        description="Cuenta que queda como responsable. Con null se retira el vínculo y el "
                    "campo de texto queda como estaba: es lo que corresponde cuando el "
                    "responsable pasa a ser alguien sin cuenta.",
    )
    observacion: str | None = None


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/api/asignaciones/asignables", summary="Cuentas que pueden ser responsables")
def asignables(db: DbSession, _: UsuarioActual) -> dict:
    """
    Las cuentas activas, para elegir responsable.

    No exige permiso especial: cualquiera que pueda registrar un plan necesita saber a quién se lo
    puede asignar. Se informa quién no tiene correo, porque sin él el recordatorio no sale aunque
    la asignación exista.
    """
    usuarios = svc.asignables(db)
    return {
        "usuarios": usuarios,
        "sin_correo": [u["nombre"] for u in usuarios if u["sin_correo"]],
        "nota": (
            "Si el responsable no tiene cuenta en el sistema, deja el nombre en texto libre: la "
            "gestión queda documentada igual, pero esa persona no podrá verla acá ni recibir el "
            "recordatorio."
        ),
    }


@router.get("/api/mis-pendientes", summary="Lo que tengo asignado")
def mis_pendientes(db: DbSession, usuario: UsuarioActual) -> dict:
    """
    Todo lo que esta persona tiene asignado, con lo que vence primero arriba.

    Es la razón de ser del vínculo con la cuenta. Sin esta vista, atar la gestión a un usuario no
    cambia nada para quien la tiene que atender: seguiría enterándose por correo, si el correo
    llegó.
    """
    return svc.mis_pendientes(db, usuario)


@router.get("/api/mi-equipo/pendientes", summary="Lo que tiene a su cargo mi equipo")
def pendientes_del_equipo(
    db: DbSession, usuario: UsuarioActual, profundo: bool = False
) -> dict:
    """
    Recuento de lo asignado a cada persona que reporta a quien consulta.

    NO exige permiso de administración: el derecho a verlo nace de ser el jefe directo, que es
    la misma relación con la que el sistema ya le escribe cuando su equipo se atrasa. Pedir
    además un permiso de administrador dejaría a los jefes de línea recibiendo avisos de gente
    que no pueden mirar en pantalla, que es la peor combinación posible.

    Quien no tiene a nadie a cargo recibe una lista vacía, no un error: no es un fallo, es que
    no es jefe de nadie.
    """
    return svc.pendientes_del_equipo(db, usuario, profundo=profundo)


@router.get("/api/asignaciones/huecos",
            summary="Gestiones cuyo responsable no tiene cuenta vinculada")
def huecos(db: DbSession, _: Usuario = Depends(requiere("reporte:ver"))) -> dict:
    """
    No es una lista de errores: hay responsables que legítimamente no tienen cuenta.

    Es la lista de gestiones que **nadie puede atender desde el sistema**, y saber cuántas son dice
    si el seguimiento funciona de verdad o solo está documentado.

    Cuando el nombre escrito a mano coincide con una cuenta, se ofrece en `cuenta_sugerida`: es la
    forma de vincular lo que ya está registrado sin volver a teclearlo. Si coincide con más de una
    persona no se sugiere nada, porque adivinar entre dos es peor que no adivinar.
    """
    return svc.huecos(db)


@router.put("/api/asignaciones/{entidad}/{entidad_id}", summary="Fijar el responsable")
def asignar(
    entidad: str, entidad_id: int, datos: AsignacionEntrada, request: Request, db: DbSession,
    autor: UsuarioActual,
) -> dict:
    """
    Vincula la gestión a una cuenta y sincroniza el nombre y el correo del registro.

    La sincronización importa: si se guardara solo el vínculo, el campo de texto seguiría
    mostrando lo que alguien escribió antes y habría dos versiones de la verdad. Escribiéndolos
    desde un único sitio no pueden divergir, y el correo del aviso sale del registro del usuario.
    """
    gestion = svc.GESTIONES.get(entidad)
    if gestion is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"«{entidad}» no es una gestión con responsable. Son: {', '.join(svc.GESTIONES)}.",
        )

    # Reasignar el responsable de una entidad exige el permiso de edición de ESA entidad
    # (CWE-285): sincroniza su `responsable` y su `correo_responsable`, que es una escritura
    # sobre el registro. Un único `plan:editar` ya no alcanza para tocar controles/riesgos/kri.
    permiso = svc.PERMISO_POR_GESTION.get(entidad, "plan:editar")
    if not autor.puede(permiso):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Tu perfil no tiene el permiso necesario para esta acción ({permiso}).",
        )

    asignacion = svc.asignar(
        db, entidad, entidad_id, datos.usuario_id, autor.usuario, datos.observacion)
    registro = db.get(gestion["modelo"], entidad_id)

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad=entidad, entidad_id=entidad_id,
        descripcion=(
            f"{gestion['etiqueta']} «{gestion['titulo'](registro)}»: "
            + (f"queda a cargo de {asignacion.usuario.nombre} ({asignacion.usuario.usuario}), "
               "que podrá verlo en sus pendientes y recibir los recordatorios en "
               + (asignacion.usuario.correo or "—su cuenta no tiene correo registrado—") + "."
               if asignacion
               else "se retiró el vínculo con una cuenta del sistema; el responsable queda solo "
                    "como texto.")
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    db.commit()

    if asignacion is None:
        return {
            "vinculado": False,
            "mensaje": "Se retiró el vínculo. El responsable queda solo como texto, así que no "
                       "podrá ver la gestión en el sistema.",
        }
    return {
        "vinculado": True,
        "usuario": asignacion.usuario.usuario,
        "nombre": asignacion.usuario.nombre,
        "correo": asignacion.usuario.correo,
        "mensaje": f"{asignacion.usuario.nombre} queda a cargo y lo verá en sus pendientes.",
        "aviso": (
            "Esa cuenta no tiene correo registrado, así que no recibirá los recordatorios por "
            "correo. Sí verá la gestión al entrar al sistema."
        ) if not asignacion.usuario.correo else None,
    }


class SupervisorEntrada(BaseModel):
    supervisor_id: int | None = Field(
        default=None,
        description="Cuenta del jefe directo. Con null se retira la relación.",
    )
    observacion: str | None = None


@router.get("/api/supervision", summary="Línea de reporte de los usuarios")
def supervision(db: DbSession, _: Usuario = Depends(requiere("usuario:ver"))) -> dict:
    """
    Quién reporta a quién, y quién no tiene jefe registrado.

    Hace falta para escalar: un recordatorio que se repite sin llegar a nadie más no consigue
    nada, y pasado cierto plazo lo que mueve una gestión atrasada es que su jefe se entere. Sin
    esta relación el sistema no sabe a quién escalar.
    """
    from sqlalchemy import select

    from app.domain.models import Usuario as _U

    usuarios = list(db.execute(
        select(_U).where(_U.activo == True).order_by(_U.nombre)
    ).scalars().all())
    filas = []
    for u in usuarios:
        jefe = svc.supervisor_de(db, u.id)
        filas.append({
            "usuario_id": u.id, "usuario": u.usuario, "nombre": u.nombre,
            "correo": u.correo,
            "jefe_id": jefe.id if jefe else None,
            "jefe": jefe.nombre if jefe else None,
            "jefe_sin_correo": bool(jefe and not jefe.correo),
        })
    sin_jefe = [f["nombre"] for f in filas if not f["jefe_id"]]
    return {
        "usuarios": filas,
        "resumen": {
            "total": len(filas),
            "con_jefe": len(filas) - len(sin_jefe),
            "sin_jefe": len(sin_jefe),
        },
        "sin_jefe": sin_jefe,
        "escalamiento_dias": svc.dias_de_escalamiento(db),
        "nota": (
            "Los días de escalamiento se ajustan en Administración → Parámetros → grupo "
            "«acceso», en «escalamiento_dias». Admite varios separados por coma —«2,5,10»— para "
            "insistir escalando; con «0» se desactiva."
        ),
    }


@router.put("/api/supervision/{usuario_id}", summary="Designar el jefe directo")
def designar_jefe(
    usuario_id: int, datos: SupervisorEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    """
    Designa el jefe directo de un usuario.

    Se rechaza que alguien sea su propio jefe y que se formen ciclos: con «A reporta a B» y «B
    reporta a A», escalar un atraso entraría en un bucle y el aviso no saldría de esas dos
    personas.
    """
    relacion = svc.fijar_supervisor(
        db, usuario_id, datos.supervisor_id, datos.observacion)
    persona = db.get(Usuario, usuario_id)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="usuario", entidad_id=usuario_id,
        descripcion=(
            f"El jefe directo de «{persona.nombre}» queda como «{relacion.supervisor.nombre}»: "
            "recibirá copia de los avisos que escalen por atraso."
            if relacion
            else f"Se retiró el jefe directo de «{persona.nombre}». Sus atrasos ya no escalarán."
        ),
        ruta=str(request.url.path), origen_ip=_ip(request),
    )
    db.commit()

    if relacion is None:
        return {"designado": False,
                "mensaje": "Se retiró la relación. Los atrasos de esa persona no escalarán."}
    return {
        "designado": True,
        "jefe": relacion.supervisor.nombre,
        "correo": relacion.supervisor.correo,
        "mensaje": f"«{persona.nombre}» reporta a «{relacion.supervisor.nombre}».",
        "aviso": (
            "Ese jefe no tiene correo registrado, así que el escalamiento no podrá salir por "
            "correo."
        ) if not relacion.supervisor.correo else None,
    }
