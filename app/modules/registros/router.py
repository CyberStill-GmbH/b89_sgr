"""Rutas de desestimación y eliminación de registros (/api/registros)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict

from app.core.deps import DbSession, requiere
from app.domain.models import Usuario
from app.modules.auditoria import service as auditoria
from app.modules.registros import service as svc

router = APIRouter(prefix="/api/registros", tags=["Desestimación y eliminación"])


class ConstanciaSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entidad: str
    entidad_id: int
    codigo: str | None
    resumen: str | None
    motivo: str
    aprobado_por: str
    fecha_aprobacion: date
    acta: str | None
    desestimado_por: str | None


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _autorizar(usuario: Usuario, entidad: str) -> None:
    """Comprueba el permiso de desestimación del módulo al que pertenece el registro."""
    permiso = svc.definicion(entidad)["permiso"]
    if not usuario.puede(permiso):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Tu perfil no tiene el permiso necesario para desestimar en este módulo "
            f"({permiso}).",
        )


@router.get("/catalogo", summary="Qué se puede desestimar y con qué reglas")
def catalogo(usuario: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    """
    Los dos caminos para retirar un registro, y quién puede tomar cada uno.

    Se expone para que la interfaz no reimplemente las reglas y para que quede claro, desde la
    propia API, que son operaciones distintas y no dos nombres de lo mismo.
    """
    return {
        "desestimar": {
            "que_hace": "Aparta el registro de la gestión activa y lo deja en el histórico, "
                        "marcado como inactivo, con su sustento y la aprobación del Comité.",
            "cuando": "Cuando la decisión es de gestión: el riesgo ya no es pertinente, el "
                      "control se retira, el plan se descarta.",
            "exige": ["Motivo escrito de al menos 20 caracteres",
                      "Quién lo aprobó, normalmente el Comité de Riesgos",
                      "Fecha de la aprobación, que no puede ser futura",
                      "Referencia del acta (opcional, pero recomendable)"],
            "reversible": True,
            "entidades": [
                {
                    "clave": clave,
                    "nombre": definicion["nombre"],
                    "permiso": definicion["permiso"],
                    "puedo": usuario.puede(definicion["permiso"]),
                }
                for clave, definicion in svc.ENTIDADES.items()
            ],
        },
        "eliminar": {
            "que_hace": "Borra el registro de la base y libera su código para volver a "
                        "usarse.",
            "cuando": "Solo para corregir un error de tecleo: el registro se creó por "
                      "equivocación y el correlativo quedó consumido.",
            "exige": ["Permiso de administración",
                      "Que nada dependa del registro"],
            "reversible": False,
            "permiso": "registro:eliminar",
            "puedo": usuario.puede("registro:eliminar"),
        },
    }


@router.get("", response_model=list[ConstanciaSalida], summary="Registros desestimados")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
    entidad: str | None = Query(None, description="riesgo, control, plan, evento o kri"),
) -> Any:
    """
    Todo lo que se apartó de la gestión, con su sustento.

    Es la razón por la que las constancias viven en una tabla propia: responder «qué se
    desestimó este año y con qué respaldo» de una sola consulta, sin recorrer cinco módulos.
    """
    return svc.listar(db, entidad)


@router.get("/{entidad}/{registro_id}/dependencias", summary="Qué depende de un registro")
def ver_dependencias(
    entidad: str,
    registro_id: int,
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
) -> dict:
    """
    Qué cuelga del registro, para saber por adelantado si se puede eliminar.

    La interfaz lo consulta antes de ofrecer el botón: es mejor explicar que no se puede y por
    qué, que dejar intentarlo y devolver un rechazo.
    """
    objeto = svc.obtener(db, entidad, registro_id)
    colgando = svc.dependencias(db, entidad, objeto)
    return {
        "entidad": entidad,
        "codigo": getattr(objeto, "codigo", None),
        "vigente": svc.esta_vigente(entidad, objeto),
        "dependencias": colgando,
        "eliminable": not colgando,
        "motivo_no_eliminable": (
            "Tiene " + ", ".join(colgando) + ". Lo que corresponde es desestimarlo con "
            "sustento, para que el histórico se conserve."
        ) if colgando else None,
    }


@router.post("/{entidad}/{registro_id}/desestimar", response_model=ConstanciaSalida,
             status_code=201, summary="Desestimar un registro")
def desestimar(
    entidad: str,
    registro_id: int,
    datos: svc.DesestimacionEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:ver")),
) -> Any:
    """
    Aparta el registro de la gestión, dejándolo en el histórico con su sustento.

    El permiso se comprueba según el módulo del registro, no con uno global: quien gestiona
    riesgos puede desestimar riesgos, controles y planes, y no por eso los indicadores.
    """
    _autorizar(autor, entidad)
    objeto = svc.obtener(db, entidad, registro_id)
    constancia = svc.desestimar(db, entidad, objeto, datos, autor)

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad=entidad, entidad_id=registro_id,
        descripcion=(
            f"Se desestimó el {svc.ENTIDADES[entidad]['nombre']} {constancia.codigo}. "
            f"Aprobado por {datos.aprobado_por} el "
            f"{datos.fecha_aprobacion:%d/%m/%Y}"
            + (f", según {datos.acta}" if datos.acta else "")
            + f". Motivo: {datos.motivo}"
        ),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(constancia)
    return constancia


@router.post("/{entidad}/{registro_id}/reactivar", summary="Devolver a la gestión")
def reactivar(
    entidad: str,
    registro_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:ver")),
) -> dict:
    """
    Devuelve a la gestión un registro desestimado, conservando la constancia anterior.

    Una decisión del Comité puede revertirse, y un error al desestimar no debería obligar a
    crear el registro otra vez con otro código.
    """
    _autorizar(autor, entidad)
    objeto = svc.obtener(db, entidad, registro_id)
    svc.reactivar(db, entidad, objeto)

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad=entidad, entidad_id=registro_id,
        descripcion=(
            f"Se devolvió a la gestión el {svc.ENTIDADES[entidad]['nombre']} "
            f"{getattr(objeto, 'codigo', registro_id)}, que estaba desestimado. La constancia "
            "de la desestimación se conserva en el histórico."
        ),
        ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": f"El {svc.ENTIDADES[entidad]['nombre']} volvió a la gestión activa.",
        "codigo": getattr(objeto, "codigo", None),
    }


@router.delete("/{entidad}/{registro_id}", summary="Eliminar un registro creado por error")
def eliminar(
    entidad: str,
    registro_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("registro:eliminar")),
) -> dict:
    """
    Borra el registro y libera su código. Reservado a administración.

    El borrado es físico para que el correlativo vuelva a estar disponible: con una baja lógica
    el código seguiría ocupado, que es justo lo que se quiere evitar al corregir un tecleo.

    La fila desaparece, pero el asiento de auditoría vive en otra tabla y conserva una
    fotografía de lo eliminado: qué código era, qué decía y cuándo se había creado.
    """
    objeto = svc.obtener(db, entidad, registro_id)
    retrato = svc.eliminar(db, entidad, objeto)

    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad=entidad, entidad_id=registro_id,
        descripcion=(
            f"Se eliminó definitivamente el {svc.ENTIDADES[entidad]['nombre']} "
            f"{retrato['codigo']} — {retrato['resumen']}. Se había creado el "
            f"{retrato['creado_en'] or 'sin fecha'}. El código {retrato['codigo']} queda "
            "disponible para volver a usarse."
        ),
        antes=retrato, ruta=str(request.url.path), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": f"Se eliminó {retrato['codigo']}. Su código vuelve a estar disponible.",
        "codigo_liberado": retrato["codigo"],
        "eliminado": retrato,
    }
