"""Rutas de indicadores clave de riesgo (/api/kris)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select

from app.core.deps import DbSession, requiere
from app.domain.models import Kri, MedicionKri, Usuario
from app.modules.asignaciones import service as asignaciones
from app.modules.auditoria import service as auditoria
from app.modules.registros import service as registros
from app.modules.kri import service as svc

router = APIRouter(prefix="/api/kris", tags=["Indicadores (KRI)"])


# ═════════════════════════════════════════════════════════════════════════════
# Esquemas
# ═════════════════════════════════════════════════════════════════════════════


# El largo lo manda el modelo. Escribirlo a mano acá es cómo el esquema y la base
# acaban discrepando: si el esquema admite menos, la API rechaza un dato que la base
# aceptaría; si admite más, guarda y luego revienta al devolverlo.
LARGO_NOMBRE = Kri.__table__.c.nombre.type.length

class KriCrear(BaseModel):
    nombre: str = Field(min_length=5, max_length=LARGO_NOMBRE)
    codigo: str | None = Field(default=None, max_length=24)
    tipo: str = Field(default="OPE", description="Código de la categoría de riesgo")
    descripcion: str | None = None
    formula: str | None = Field(default=None, description="Cómo se calcula la métrica")
    fuente_datos: str | None = Field(default=None, max_length=255)
    unidad: str = Field(default="%", max_length=30)

    sentido: str = Field(
        default="ascendente",
        description="«ascendente» si un valor más alto es peor; «descendente» si es al revés",
    )
    umbral_verde: float
    umbral_ambar: float
    umbral_rojo: float

    frecuencia: str = Field(default="Mensual")
    responsable: str | None = Field(default=None, max_length=160)
    correo_responsable: EmailStr | None = None
    riesgo_id: int | None = None
    proceso_id: int | None = None


class KriActualizar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str | None = Field(default=None, min_length=5, max_length=LARGO_NOMBRE)
    # El tipo se puede corregir: elegirlo mal al registrar el indicador no debería obligar a
    # crear otro y perder su historial de mediciones, que es lo que sostiene su tendencia.
    tipo: str | None = None
    descripcion: str | None = None
    formula: str | None = None
    fuente_datos: str | None = None
    unidad: str | None = None
    sentido: str | None = None
    umbral_verde: float | None = None
    umbral_ambar: float | None = None
    umbral_rojo: float | None = None
    frecuencia: str | None = None
    responsable: str | None = None
    correo_responsable: EmailStr | None = None
    riesgo_id: int | None = None
    proceso_id: int | None = None
    activo: bool | None = None


class MedicionEntrada(BaseModel):
    valor: float
    fecha: date | None = Field(default=None, description="Por defecto, hoy")
    periodo: str | None = Field(
        default=None, description="Se deriva de la fecha y la frecuencia si se omite"
    )
    comentario: str | None = None
    registrado_por: str | None = Field(default=None, max_length=160)
    sobrescribir: bool = Field(default=False, description="Corregir una medición ya registrada")


class CorreccionMedicion(BaseModel):
    """Solo el valor y el comentario. El periodo y la fecha no se tocan al corregir."""

    valor: float
    comentario: str | None = None
    motivo: str = Field(
        min_length=10,
        description="Por qué se corrige. Queda en la pista de auditoría, no en la medición.",
    )


class KriSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    nombre: str
    tipo: str
    descripcion: str | None = None
    formula: str | None = None
    fuente_datos: str | None = None
    unidad: str
    sentido: str
    umbral_verde: float
    umbral_ambar: float
    umbral_rojo: float
    frecuencia: str
    responsable: str | None = None
    correo_responsable: str | None = None
    riesgo_id: int | None = None
    proceso_id: int | None = None
    activo: bool

    # Datos derivados de las mediciones
    valor_actual: float | None = None
    periodo_actual: str | None = None
    fecha_medicion: date | None = None
    estado_actual: str = "Sin medición"
    tendencia: str = "Sin tendencia"
    total_mediciones: int = 0
    fecha_proxima_medicion: date | None = None
    medicion_vencida: bool = False
    # Lo calcula el endpoint según quién pregunta: la pantalla lo usa para mostrar u ocultar
    # el botón de registrar medición.
    puedo_medir: bool = False


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _puede_medir(db: DbSession, usuario: Usuario, kri: Kri) -> bool:
    """Si esta persona puede escribir en la serie de este indicador."""
    if not usuario.puede("kri:medir"):
        return False
    return usuario.puede("config:administrar") or asignaciones.es_responsable(
        db, usuario, "kri", kri
    )


def _exigir_ser_el_responsable(
    db: DbSession, usuario: Usuario, kri: Kri, accion: str
) -> None:
    """
    Deja pasar al responsable del indicador y al administrador. A nadie más.

    El permiso `kri:medir` dice que la persona sabe medir indicadores; no dice de cuáles. Esto
    añade la segunda pregunta, que es la que faltaba: ¿de ESTE?
    """
    if _puede_medir(db, usuario, kri):
        return

    quien = kri.responsable or "nadie en concreto"
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        {
            "error": f"No puedes {accion} {kri.codigo}.",
            "detalles": [
                f"Su responsable es {quien}.",
                "Ver los indicadores es de todos; escribir su serie es de quien responde por "
                "ella, o de un administrador.",
                "Si el responsable eres tú, pide que vinculen tu cuenta al indicador en "
                "Administración → Usuarios.",
            ],
        },
    )


# ═════════════════════════════════════════════════════════════════════════════
# Consulta
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=list[KriSalida], summary="Listar indicadores")
def listar(
    db: DbSession,
    _: Usuario = Depends(requiere("kri:ver")),
    tipo: str | None = None,
    riesgo_id: int | None = None,
    estado: str | None = Query(None, description="Verde, Ámbar, Rojo o Sin medición"),
    responsable: str | None = None,
    solo_vencidos: bool = Query(False, description="Con medición atrasada"),
    incluir_inactivos: bool = False,
) -> Any:
    consulta = select(Kri)
    if not incluir_inactivos:
        consulta = consulta.where(Kri.activo == True)
    if tipo:
        consulta = consulta.where(Kri.tipo == tipo.upper())
    if riesgo_id:
        consulta = consulta.where(Kri.riesgo_id == riesgo_id)
    if responsable:
        consulta = consulta.where(Kri.responsable.ilike(f"%{responsable}%"))

    kris = [svc.enriquecer(k) for k in
            db.execute(consulta.order_by(Kri.codigo)).scalars().unique().all()]
    # Cada indicador dice si QUIEN PREGUNTA puede medirlo. Sin esto, la pantalla ofrecería el
    # botón a todo el que tenga «kri:medir» y el servidor lo rechazaría al pulsarlo, que es la
    # peor forma de comunicar un permiso.
    for k in kris:
        k.puedo_medir = _puede_medir(db, _, k)
    if estado:
        kris = [k for k in kris if k.estado_actual == estado]
    if solo_vencidos:
        kris = [k for k in kris if k.medicion_vencida]
    return kris


@router.get("/tablero", summary="Tablero de indicadores")
def tablero(
    db: DbSession,
    _: Usuario = Depends(requiere("kri:ver")),
    tipo: str | None = None,
) -> dict:
    """Semaforización del conjunto, indicadores en alerta, en deterioro y sin medir."""
    return svc.tablero(db, tipo)


# Se declara antes de las rutas con parámetro: FastAPI resuelve en orden de declaración,
# y sin esto «/mapa-calor» encajaría como el identificador de un registro.
# ═════════════════════════════════════════════════════════════════════════════
# Mapa de calor de indicadores
# ═════════════════════════════════════════════════════════════════════════════


ORDEN_SEMAFORO = ("Verde", "Ámbar", "Rojo", "Sin medición")
ORDEN_TENDENCIA = ("Mejora", "Estable", "Deteriora", "Sin tendencia")


@router.get("/mapa-calor", summary="Mapa de calor de indicadores")
def mapa_calor(
    db: DbSession,
    _: Usuario = Depends(requiere("kri:ver")),
    tipo: str | None = None,
) -> dict:
    """
    Cruza el semáforo vigente de cada indicador con su tendencia.

    El semáforo dice dónde está el indicador; la tendencia, hacia dónde va. Cruzarlos
    separa dos situaciones que un tablero de semáforos confunde: un indicador en verde que
    se deteriora es la alerta temprana que justifica todo el módulo, y uno en rojo que
    mejora ya está bajo tratamiento y no necesita una decisión nueva.
    """
    consulta = select(Kri).where(Kri.activo == True)
    if tipo:
        consulta = consulta.where(Kri.tipo == tipo.upper())
    kris = [svc.enriquecer(k) for k in db.execute(consulta.order_by(Kri.codigo)).scalars().unique().all()]

    celdas: dict[str, dict] = {}
    for kri in kris:
        fila = ORDEN_SEMAFORO.index(kri.estado_actual) + 1 \
            if kri.estado_actual in ORDEN_SEMAFORO else len(ORDEN_SEMAFORO)
        columna = ORDEN_TENDENCIA.index(kri.tendencia) + 1 \
            if kri.tendencia in ORDEN_TENDENCIA else len(ORDEN_TENDENCIA)
        clave = f"{fila}-{columna}"
        celda = celdas.setdefault(clave, {
            "semaforo": fila, "tendencia": columna, "indicadores": [],
        })
        celda["indicadores"].append({
            "id": kri.id,
            "codigo": kri.codigo,
            "nombre": kri.nombre,
            "valor_actual": kri.valor_actual,
            "unidad": kri.unidad,
            "estado": kri.estado_actual,
            "tendencia": kri.tendencia,
            "riesgo_id": kri.riesgo_id,
            "medicion_vencida": kri.medicion_vencida,
        })

    return {
        "semaforos": [
            {"nivel": indice, "etiqueta": etiqueta}
            for indice, etiqueta in enumerate(ORDEN_SEMAFORO, start=1)
        ],
        "tendencias": [
            {"nivel": indice, "etiqueta": etiqueta}
            for indice, etiqueta in enumerate(ORDEN_TENDENCIA, start=1)
        ],
        "eje_x": "Tendencia",
        "eje_y": "Semáforo vigente",
        "celdas": list(celdas.values()),
        "total_ubicados": len(kris),
        "lectura": (
            "La celda de «Verde» con «Deteriora» es la más valiosa del mapa: son los "
            "indicadores que todavía no alertan pero van en camino, que es exactamente lo que "
            "un sistema de alerta temprana debe hacer visible antes de que ocurra la pérdida."
        ),
    }


@router.get("/{kri_id}", response_model=KriSalida, summary="Consultar un indicador")
def obtener(kri_id: int, db: DbSession, quien: Usuario = Depends(requiere("kri:ver"))) -> Any:
    kri = svc.enriquecer(svc.obtener(db, kri_id))
    kri.puedo_medir = _puede_medir(db, quien, kri)
    return kri


@router.get("/{kri_id}/serie", summary="Serie histórica de un indicador")
def serie(
    kri_id: int,
    db: DbSession,
    _: Usuario = Depends(requiere("kri:ver")),
    limite: int = Query(24, ge=1, le=120),
) -> dict:
    """Historial de mediciones en orden cronológico, con los umbrales para graficar."""
    kri = svc.obtener(db, kri_id)
    return {
        "codigo": kri.codigo,
        "nombre": kri.nombre,
        "unidad": kri.unidad,
        "sentido": kri.sentido,
        "umbrales": {
            "verde": kri.umbral_verde,
            "ambar": kri.umbral_ambar,
            "rojo": kri.umbral_rojo,
        },
        "estado_actual": svc.estado_actual(kri),
        "tendencia": svc.tendencia(kri),
        "mediciones": svc.serie(kri, limite),
    }


# ═════════════════════════════════════════════════════════════════════════════
# Alta, modificación y medición
# ═════════════════════════════════════════════════════════════════════════════


@router.post("", response_model=KriSalida, status_code=201, summary="Definir un indicador")
def crear(
    datos: KriCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("kri:crear")),
) -> Any:
    kri = svc.crear(db, datos.model_dump(exclude_none=True))
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="kri", entidad_id=kri.id,
        descripcion=(
            f"Se definió el indicador {kri.codigo} — {kri.nombre}. "
            f"Umbrales {kri.umbral_verde:g}/{kri.umbral_ambar:g}/{kri.umbral_rojo:g} "
            f"{kri.unidad}, sentido {kri.sentido}, frecuencia {kri.frecuencia}."
        ),
        despues=auditoria.instantanea(kri), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(kri)
    return svc.enriquecer(kri)


@router.patch("/{kri_id}", response_model=KriSalida, summary="Modificar un indicador")
def actualizar(
    kri_id: int,
    datos: KriActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("kri:editar")),
) -> Any:
    kri = svc.obtener(db, kri_id)
    antes = auditoria.instantanea(kri)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")
    svc.actualizar(db, kri, cambios)
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="kri", objeto=kri, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(kri)
    return svc.enriquecer(kri)


@router.patch(
    "/{kri_id}/medicion/{medicion_id}", summary="Corregir el valor de una medición",
)
def corregir(
    kri_id: int,
    medicion_id: int,
    datos: CorreccionMedicion,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    """
    Corrige un valor mal registrado.

    **Solo el Administrador.** `kri:medir` lo tienen también el Gestor de Riesgos y el
    Responsable de Proceso, que es lo correcto para registrar; cambiar una medición ya asentada
    es otra cosa. Una serie histórica que cualquiera puede reescribir no sirve para sustentar
    nada ante una revisión, y es justo lo que un KRI tiene que sostener.

    Se exige un motivo. No se guarda en la medición —ahí solo va el comentario del periodo—
    sino en la pista de auditoría, que nadie puede editar después.
    """
    kri = svc.obtener(db, kri_id)
    medicion = db.get(MedicionKri, medicion_id)
    if medicion is None or medicion.kri_id != kri.id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No existe esa medición en el indicador {kri.codigo}.",
        )

    valor_anterior = medicion.valor
    comentario_anterior = medicion.comentario

    medicion, estado_antes, estado_despues = svc.corregir_medicion(
        db, kri, medicion,
        valor=datos.valor,
        comentario=datos.comentario,
        corregido_por=autor.nombre,
    )

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="kri", entidad_id=kri.id,
        descripcion=(
            f"Se corrigió la medición del periodo {medicion.periodo} de {kri.codigo}: "
            f"{valor_anterior:g} → {medicion.valor:g} {kri.unidad} "
            f"({estado_antes} → {estado_despues}). Motivo: {datos.motivo}"
        ),
        antes={"valor": valor_anterior, "estado": estado_antes,
               "comentario": comentario_anterior},
        despues={"valor": medicion.valor, "estado": estado_despues,
                 "comentario": medicion.comentario},
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(medicion)

    return {
        "medicion": {
            "id": medicion.id, "periodo": medicion.periodo,
            "fecha": medicion.fecha, "valor": medicion.valor,
            "estado": medicion.estado, "comentario": medicion.comentario,
            "registrado_por": medicion.registrado_por,
        },
        "mensaje": (
            f"La medición del periodo {medicion.periodo} pasó de {valor_anterior:g} a "
            f"{medicion.valor:g} {kri.unidad}."
            + (f" El semáforo cambió de {estado_antes} a {estado_despues}."
               if estado_antes != estado_despues else "")
        ),
    }


@router.post("/{kri_id}/medicion", summary="Registrar una medición")
def medir(
    kri_id: int,
    datos: MedicionEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("kri:medir")),
) -> dict:
    """
    Registra el valor del periodo y devuelve el semáforo resultante.

    Si el indicador entra en rojo, la respuesta lo señala y se genera una notificación,
    porque un umbral rojo debe desencadenar acción y no solo quedar registrado.

    **Solo mide quien responde por el indicador**, o un administrador. Ver los indicadores es de
    todos —un KRI que no se puede consultar no sirve para vigilar nada—, pero escribir su serie
    es otra cosa: quien conoce el dato es quien lo produce, y una serie que cualquiera con
    permiso genérico puede alimentar deja de ser atribuible cuando alguien pregunta de dónde
    salió un número.
    """
    kri = svc.obtener(db, kri_id)
    _exigir_ser_el_responsable(db, autor, kri, "registrar mediciones de")
    medicion, semaforo, entro_en_rojo = svc.registrar_medicion(
        db,
        kri,
        valor=datos.valor,
        fecha=datos.fecha,
        comentario=datos.comentario,
        registrado_por=datos.registrado_por or autor.nombre,
        periodo=datos.periodo,
        sobrescribir=datos.sobrescribir,
    )

    if entro_en_rojo:
        from app.modules.notificaciones import service as notificaciones

        notificaciones.emitir(
            db,
            titulo=f"{kri.codigo} en umbral rojo",
            mensaje=(
                f"El indicador «{kri.nombre}» midió {medicion.valor:g} {kri.unidad} en el "
                f"periodo {medicion.periodo}, superando el umbral rojo "
                f"({kri.umbral_rojo:g} {kri.unidad}). Requiere un plan de acción."
            ),
            criticidad="Crítica",
            entidad="kri",
            entidad_id=kri.id,
            correo=kri.correo_responsable,
            regla_codigo="kri_en_rojo",
        )

    auditoria.registrar(
        db, usuario=autor, accion="medir", entidad="kri", entidad_id=kri.id,
        descripcion=(
            f"Medición de {kri.codigo}, periodo {medicion.periodo}: "
            f"{medicion.valor:g} {kri.unidad} → {semaforo}."
        ),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(kri)

    return {
        "medicion": {
            "periodo": medicion.periodo,
            "fecha": medicion.fecha,
            "valor": medicion.valor,
            "estado": semaforo,
        },
        "indicador": {
            "codigo": kri.codigo,
            "nombre": kri.nombre,
            "unidad": kri.unidad,
            # El estado vigente corresponde a la medición más reciente, que no siempre es
            # la que se acaba de cargar: una medición retroactiva no cambia el estado actual.
            "estado_actual": svc.estado_actual(kri),
            "tendencia": svc.tendencia(kri),
            "proxima_medicion": svc.proxima_medicion(kri),
        },
        "entro_en_rojo": entro_en_rojo,
        "accion_requerida": (
            "Registra un plan de acción para este indicador." if entro_en_rojo else None
        ),
    }


@router.delete("/{kri_id}", summary="Eliminar un indicador creado por error")
def eliminar_registro(
    kri_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("registro:eliminar")),
) -> dict:
    """
    Borra el indicador y libera su código. Reservado a administración.

    Delega en el servicio compartido de registros, para que exista **una** forma de retirar
    algo y no dos con comportamientos distintos. Antes esta ruta hacía una baja lógica sin
    pedir sustento, lo que dejaba el código ocupado y la decisión sin explicación.

    Para apartar un indicador de la gestión conservando su historia, la operación es
    `POST /api/registros/kri/{id}/desestimar`, que exige motivo y aprobación.
    """
    objeto = registros.obtener(db, "kri", kri_id)
    retrato = registros.eliminar(db, "kri", objeto)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="kri", entidad_id=kri_id,
        descripcion=(
            f"Se eliminó definitivamente el indicador {retrato['codigo']} — "
            f"{retrato['resumen']}. El código queda disponible para volver a usarse."
        ),
        antes=retrato, origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": f"Se eliminó {retrato['codigo']}. Su código vuelve a estar disponible.",
        "codigo_liberado": retrato["codigo"],
    }
