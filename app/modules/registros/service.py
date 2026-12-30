"""
Desestimar y eliminar registros.

Son dos operaciones distintas y conviene no confundirlas, porque una es de gestión y la otra
de corrección.

**Desestimar** aparta un elemento de la gestión activa dejándolo en el registro. Exige un
sustento escrito y la aprobación del Comité, y queda anotado en su propia tabla. El elemento
sigue existiendo, marcado como inactivo, y aparece en el histórico y en la auditoría. Es lo que
se usa cuando un riesgo deja de ser pertinente, un control se retira, o un plan se descarta:
decisiones de gestión, que alguien tiene que poder explicar después.

**Eliminar** borra el registro de la base y libera su código para volver a usarse. Existe para
un solo caso: el error de tecleo. Se registró un riesgo dos veces, o se creó con el tipo
equivocado, y el correlativo quedó consumido. No es una decisión de gestión y por eso no pide
aprobación del Comité, pero está reservada a administración y solo se admite si nada depende
del registro.

Tres garantías del borrado definitivo:

*Nunca borra algo con dependencias.* Un riesgo con controles, un control con planes o un
indicador con mediciones no se elimina: eso ya no es un error de tecleo, es información.

*El código vuelve a estar disponible.* Es el motivo por el que el borrado es físico y no
lógico: si la fila se conservara inactiva, el correlativo seguiría ocupado y el siguiente
registro saltaría al número siguiente.

*Queda constancia.* La pista de auditoría vive en otra tabla, así que sobrevive al borrado con
una fotografía completa de lo que se eliminó. La fila desaparece; el rastro de que existió y de
quién la quitó, no.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.models import (
    Control, Desestimacion, EventoRiesgo, Kri, MedicionKri, PlanAccion, Riesgo, Usuario,
)


class DesestimacionEntrada(BaseModel):
    """Sustento y aprobación que exige apartar un elemento de la gestión."""

    motivo: str = Field(
        min_length=20, max_length=2000,
        description="Por qué se aparta de la gestión. Se pide un texto con contenido: «ya no "
                    "aplica» no permite reconstruir la decisión seis meses después.",
    )
    aprobado_por: str = Field(
        min_length=3, max_length=160,
        description="Quién lo aprobó. Normalmente el Comité de Riesgos.",
    )
    fecha_aprobacion: date = Field(description="Fecha de la aprobación")
    acta: str | None = Field(
        default=None, max_length=160,
        description="Referencia del acta de la sesión, para poder rastrear la aprobación",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Descripción de cada entidad desestimable
# ─────────────────────────────────────────────────────────────────────────────

ENTIDADES: dict[str, dict] = {
    "riesgo": {
        "modelo": Riesgo, "nombre": "riesgo", "permiso": "riesgo:desestimar",
        "resumen": lambda x: x.nombre,
    },
    "control": {
        "modelo": Control, "nombre": "control", "permiso": "control:desestimar",
        "resumen": lambda x: x.nombre,
    },
    "plan": {
        "modelo": PlanAccion, "nombre": "plan de acción", "permiso": "plan:desestimar",
        "resumen": lambda x: x.accion,
    },
    "evento": {
        "modelo": EventoRiesgo, "nombre": "evento de pérdida",
        "permiso": "evento:desestimar", "resumen": lambda x: x.titulo,
    },
    "kri": {
        "modelo": Kri, "nombre": "indicador", "permiso": "kri:desestimar",
        "resumen": lambda x: x.nombre,
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Cómo se marca el retiro en cada modelo
#
# Los cinco modelos no lo expresan igual, y la diferencia no es un descuido: un plan y un
# evento tienen un ciclo de vida con estados, donde «cancelado» o «descartado» dice más que
# una marca de inactivo; un riesgo, un control y un indicador se dan de baja sin más.
#
# Esa irregularidad se concentra en esta tabla en lugar de repartirse en condiciones por todo
# el módulo. Añadir un sexto tipo de registro es agregar una fila acá.
# ─────────────────────────────────────────────────────────────────────────────

RETIRO: dict[str, dict] = {
    "riesgo": {"campo": "activo"},
    "control": {"campo": "activo", "estado_retirado": "Obsoleto",
                "estado_vigente": "Vigente"},
    "kri": {"campo": "activo"},
    "plan": {"campo": "estado", "retirado": "Cancelado", "vigente": "Pendiente",
             "terminales": ("Cerrado", "Cancelado"), "guarda_motivo": "conclusion"},
    "evento": {"campo": "estado", "retirado": "Descartado", "vigente": "Registrado",
               "terminales": ("Descartado",)},
}


def esta_vigente(entidad: str, objeto) -> bool:
    """Si el registro sigue en la gestión activa."""
    regla = RETIRO[entidad]
    if regla["campo"] == "estado":
        return objeto.estado not in regla["terminales"]
    return bool(objeto.activo)


def _apartar(entidad: str, objeto, motivo: str) -> None:
    regla = RETIRO[entidad]
    if regla["campo"] == "estado":
        objeto.estado = regla["retirado"]
        if regla.get("guarda_motivo"):
            setattr(objeto, regla["guarda_motivo"], f"Desestimado: {motivo}")
        return
    objeto.activo = False
    if regla.get("estado_retirado"):
        objeto.estado = regla["estado_retirado"]


def _devolver(entidad: str, objeto) -> None:
    regla = RETIRO[entidad]
    if regla["campo"] == "estado":
        objeto.estado = regla["vigente"]
        if regla.get("guarda_motivo"):
            setattr(objeto, regla["guarda_motivo"], None)
        return
    objeto.activo = True
    if regla.get("estado_vigente") and objeto.estado == regla.get("estado_retirado"):
        objeto.estado = regla["estado_vigente"]


def definicion(entidad: str) -> dict:
    if entidad not in ENTIDADES:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {
                "error": f"«{entidad}» no es un tipo de registro desestimable.",
                "detalles": [f"Tipos admitidos: {', '.join(sorted(ENTIDADES))}."],
            },
        )
    return ENTIDADES[entidad]


def obtener(db: Session, entidad: str, registro_id: int):
    modelo = definicion(entidad)["modelo"]
    objeto = db.get(modelo, registro_id)
    if objeto is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No existe el {definicion(entidad)['nombre']} indicado.",
        )
    return objeto


# ─────────────────────────────────────────────────────────────────────────────
# Dependencias
# ─────────────────────────────────────────────────────────────────────────────


def dependencias(db: Session, entidad: str, objeto) -> list[str]:
    """
    Qué cuelga de este registro. Si hay algo, no es un error de tecleo.

    Se devuelve una descripción legible y no un conteo: quien intenta eliminar necesita saber
    qué le impide hacerlo para poder resolverlo, no solo que no puede.
    """
    encontradas: list[str] = []

    if entidad == "riesgo":
        controles = db.execute(
            select(func.count(Control.id)).where(Control.riesgo_id == objeto.id)
        ).scalar_one()
        planes = db.execute(
            select(func.count(PlanAccion.id)).where(PlanAccion.riesgo_id == objeto.id)
        ).scalar_one()
        eventos = db.execute(
            select(func.count(EventoRiesgo.id)).where(EventoRiesgo.riesgo_id == objeto.id)
        ).scalar_one()
        indicadores = db.execute(
            select(func.count(Kri.id)).where(Kri.riesgo_id == objeto.id)
        ).scalar_one()
        for cantidad, singular, plural in (
            (controles, "control", "controles"),
            (planes, "plan de acción", "planes de acción"),
            (eventos, "evento de pérdida", "eventos de pérdida"),
            (indicadores, "indicador", "indicadores"),
        ):
            if cantidad:
                encontradas.append(f"{cantidad} {singular if cantidad == 1 else plural}")

    elif entidad == "control":
        planes = db.execute(
            select(func.count(PlanAccion.id)).where(PlanAccion.control_id == objeto.id)
        ).scalar_one()
        if planes:
            encontradas.append(
                f"{planes} plan{'es' if planes > 1 else ''} de acción que corrige"
                f"{'n' if planes > 1 else ''} su debilidad"
            )
        if objeto.solidez is not None:
            encontradas.append("una evaluación de sus nueve variables")

    elif entidad == "plan":
        avances = len(objeto.avances or [])
        if avances:
            encontradas.append(f"{avances} reporte(s) de avance")

    elif entidad == "kri":
        mediciones = db.execute(
            select(func.count(MedicionKri.id)).where(MedicionKri.kri_id == objeto.id)
        ).scalar_one()
        if mediciones:
            encontradas.append(f"{mediciones} medición(es) registrada(s)")

    elif entidad == "evento":
        if objeto.perdida_bruta:
            encontradas.append("una pérdida registrada, que alimenta el reporte regulatorio")

    return encontradas


# ─────────────────────────────────────────────────────────────────────────────
# Desestimar
# ─────────────────────────────────────────────────────────────────────────────


def esta_desestimado(db: Session, entidad: str, registro_id: int) -> Desestimacion | None:
    return db.execute(
        select(Desestimacion).where(
            Desestimacion.entidad == entidad, Desestimacion.entidad_id == registro_id
        )
    ).scalars().first()


def desestimar(
    db: Session, entidad: str, objeto, datos: DesestimacionEntrada, autor: Usuario
) -> Desestimacion:
    """
    Aparta el registro de la gestión activa, dejándolo en el histórico con su sustento.

    No se borra nada: el elemento queda inactivo y con su constancia. Es la operación que
    corresponde a una decisión de gestión, y la única que puede hacer un perfil que no sea
    administración.
    """
    definicion(entidad)

    if not esta_vigente(entidad, objeto):
        previa = esta_desestimado(db, entidad, objeto.id)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"El {ENTIDADES[entidad]['nombre']} {objeto.codigo} ya está "
                         "desestimado.",
                "detalles": (
                    [f"Se desestimó el {previa.fecha_aprobacion:%d/%m/%Y}, aprobado por "
                     f"{previa.aprobado_por}."] if previa else
                    ["Ya figuraba como inactivo antes de que existiera este registro."]
                ),
            },
        )

    if datos.fecha_aprobacion > date.today():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "La fecha de aprobación no puede ser futura: el Comité no aprueba por adelantado.",
        )

    _apartar(entidad, objeto, datos.motivo)

    constancia = Desestimacion(
        entidad=entidad,
        entidad_id=objeto.id,
        codigo=getattr(objeto, "codigo", None),
        resumen=str(ENTIDADES[entidad]["resumen"](objeto) or "")[:240],
        motivo=datos.motivo,
        aprobado_por=datos.aprobado_por,
        fecha_aprobacion=datos.fecha_aprobacion,
        acta=datos.acta,
        desestimado_por=autor.usuario,
    )
    db.add(objeto)
    db.add(constancia)
    db.flush()

    # Retirar un control cambia la exposición del riesgo: si el residual no se recalcula, la
    # matriz sigue mostrando una mitigación que ya no está en pie. Es el efecto que más
    # importa de esta operación y no puede quedar pendiente de que alguien lo dispare a mano.
    _propagar_al_riesgo(db, entidad, objeto)

    return constancia


def _propagar_al_riesgo(db: Session, entidad: str, objeto) -> None:
    """
    Recalcula lo que dependa del elemento que acaba de cambiar de estado.

    Un control retirado deja de mitigar, así que el riesgo residual sube. Un plan cancelado
    cambia el estado de tratamiento del riesgo. Sin esta propagación la matriz quedaría
    describiendo una situación que ya no es la real.
    """
    from app.modules.riesgos import service as riesgos_svc

    if entidad == "control" and objeto.riesgo_id:
        riesgos_svc.recalcular_por_control(db, objeto)
    elif entidad == "plan":
        from app.modules.planes import service as planes_svc

        if hasattr(planes_svc, "_actualizar_estado_del_riesgo"):
            planes_svc._actualizar_estado_del_riesgo(db, objeto)


def reactivar(db: Session, entidad: str, objeto) -> None:
    """
    Devuelve a la gestión un registro desestimado.

    Se admite porque una decisión del Comité puede revertirse, y porque un error al desestimar
    no debería obligar a crear el registro de nuevo con otro código. La constancia anterior se
    conserva: el histórico muestra que se apartó y que se retomó.
    """
    if esta_vigente(entidad, objeto):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El {ENTIDADES[entidad]['nombre']} {objeto.codigo} ya está activo.",
        )
    if entidad == "plan" and objeto.estado == "Cerrado":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"El plan {objeto.codigo} está cerrado, no desestimado.",
                "detalles": [
                    "Un plan cerrado se completó: reabrirlo borraría el hecho de que se "
                    "cumplió. Si hace falta volver a intervenir, lo que corresponde es "
                    "registrar un plan nuevo.",
                ],
            },
        )
    _devolver(entidad, objeto)
    db.add(objeto)
    db.flush()
    # Al volver el control a la gestión, su mitigación vuelve a contar
    _propagar_al_riesgo(db, entidad, objeto)


# ─────────────────────────────────────────────────────────────────────────────
# Eliminar
# ─────────────────────────────────────────────────────────────────────────────


def exigir_eliminable(db: Session, entidad: str, objeto) -> None:
    """
    Comprueba que el registro pueda borrarse sin dejar información huérfana.

    Un registro con dependencias no es un error de tecleo: es información que alguien
    construyó encima. En ese caso la operación que corresponde es desestimar.
    """
    colgando = dependencias(db, entidad, objeto)
    if colgando:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"El {ENTIDADES[entidad]['nombre']} {objeto.codigo} no se puede "
                         "eliminar porque hay información que depende de él.",
                "detalles": [
                    "Tiene: " + ", ".join(colgando) + ".",
                    "La eliminación existe para corregir un error de tecleo, cuando el "
                    "registro todavía no tiene nada encima. Si ya lo tiene, lo que "
                    "corresponde es desestimarlo con sustento: así se aparta de la gestión y "
                    "el histórico se conserva.",
                ],
            },
        )


def eliminar(db: Session, entidad: str, objeto) -> dict:
    """
    Borra el registro de la base y libera su código.

    El borrado es físico a propósito. Con una baja lógica el correlativo seguiría ocupado y el
    siguiente registro tomaría el número siguiente, que es justamente lo que se quiere evitar
    al corregir un error de tecleo.
    """
    definicion(entidad)
    exigir_eliminable(db, entidad, objeto)

    retrato = {
        "entidad": entidad,
        "codigo": getattr(objeto, "codigo", None),
        "resumen": str(ENTIDADES[entidad]["resumen"](objeto) or "")[:240],
        "creado_en": objeto.creado_en.isoformat() if objeto.creado_en else None,
    }

    # Si hubiera una constancia de desestimación previa, se retira con el registro: sin la
    # fila a la que apunta, quedaría señalando a un identificador que ya no existe.
    previa = esta_desestimado(db, entidad, objeto.id)
    if previa is not None:
        db.delete(previa)

    db.delete(objeto)
    db.flush()
    return retrato


# ─────────────────────────────────────────────────────────────────────────────
# Consulta
# ─────────────────────────────────────────────────────────────────────────────


def listar(db: Session, entidad: str | None = None) -> list[Desestimacion]:
    consulta = select(Desestimacion).order_by(Desestimacion.fecha_aprobacion.desc())
    if entidad:
        definicion(entidad)
        consulta = consulta.where(Desestimacion.entidad == entidad)
    return list(db.execute(consulta).scalars().all())
