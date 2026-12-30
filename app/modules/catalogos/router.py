"""Rutas de catálogos institucionales, parámetros del sistema y metodología."""
from __future__ import annotations

import json

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core import metodologia
from app.core.deps import DbSession, requiere
from app.domain.models import (
    NIVELES_PROCESO, NIVEL_PROCESO_ALTO, NIVEL_PROCESO_BAJO,
    ActivoInformacion, Area, Configuracion, Proceso, Riesgo, Subproceso, Usuario,
)
from app.modules.auditoria import service as auditoria
from app.modules.catalogos import service as svc
from app.modules.riesgos import service as riesgos_service

router = APIRouter(prefix="/api/catalogos", tags=["Catálogos"])
areas_router = APIRouter(prefix="/api/areas", tags=["Catálogos · Áreas"])
procesos_router = APIRouter(prefix="/api/procesos", tags=["Catálogos · Procesos"])
activos_router = APIRouter(prefix="/api/activos", tags=["Catálogos · Activos de información"])


# ═════════════════════════════════════════════════════════════════════════════
# Esquemas
# ═════════════════════════════════════════════════════════════════════════════


# El largo lo manda el modelo. Escribirlo a mano acá es cómo el esquema y la base
# acaban discrepando: si el esquema admite menos, la API rechaza un dato que la base
# aceptaría; si admite más, guarda y luego revienta al devolverlo.
LARGO_NOMBRE = Area.__table__.c.nombre.type.length

class AreaEntrada(BaseModel):
    codigo: str = Field(min_length=1, max_length=20)
    nombre: str = Field(min_length=3, max_length=LARGO_NOMBRE)
    responsable: str | None = Field(default=None, max_length=160)
    correo_responsable: str | None = Field(default=None, max_length=160)
    linea_defensa: int = Field(default=1, ge=1, le=3)


class AreaSalida(AreaEntrada):
    model_config = ConfigDict(from_attributes=True)
    id: int
    activo: bool = True

    @field_validator("linea_defensa", mode="before")
    @classmethod
    def tolerar_texto(cls, valor):
        """
        Una fila con la línea de defensa escrita como texto NO tumba la pantalla.

        Al ESCRIBIR se sigue exigiendo un número: `AreaEntrada` no admite otra cosa. Esta
        tolerancia es sólo de SALIDA, y existe porque una única fila mal guardada —por una
        importación, por un guion de carga, por alguien editando la base— devolvía un 500 que
        dejaba sin funcionar toda pantalla que listara áreas: riesgos, procesos, catálogos.

        Una fila mala debe ensuciar esa fila, no derribar el sistema. El arranque además la
        normaliza en la base, así que esto es la red por debajo, no el arreglo.
        """
        if isinstance(valor, str):
            crudo = valor.strip()
            if crudo.isdigit():
                return int(crudo)
            from app.core.migraciones import NUMEROS_ESCRITOS

            return NUMEROS_ESCRITOS.get(crudo.lower(), 1)
        return valor


# Se toma del modelo para que el esquema y la base no puedan discrepar.
LARGO_NOMBRE = Proceso.__table__.c.nombre.type.length


class ProcesoEntrada(BaseModel):
    codigo: str = Field(min_length=1, max_length=20)
    # El largo lo manda el modelo: si el esquema se queda corto, la API acepta el dato al
    # crearlo y luego revienta al DEVOLVERLO, con la fila ya guardada y el listado caído.
    nombre: str = Field(min_length=3, max_length=LARGO_NOMBRE)
    descripcion: str | None = None
    tipo: str = Field(default="Operativo", max_length=30)
    # El responsable admite dos formas y las dos conviven: vincularlo a una cuenta del sistema
    # —lo preferible, porque el nombre y el correo se mantienen solos— o escribirlo a mano,
    # para quien todavía no tiene cuenta.
    responsable: str | None = Field(default=None, max_length=160)
    correo_responsable: str | None = Field(default=None, max_length=160)
    responsable_id: int | None = None
    area_id: int | None = None


class SubprocesoEntrada(BaseModel):
    codigo: str = Field(min_length=1, max_length=24)
    nombre: str = Field(min_length=3, max_length=LARGO_NOMBRE)
    descripcion: str | None = None
    criticidad: str = Field(default="Bajo", max_length=10)
    responsable: str | None = Field(default=None, max_length=160)
    correo_responsable: str | None = Field(default=None, max_length=160)
    responsable_id: int | None = None


class SubprocesoSalida(SubprocesoEntrada):
    model_config = ConfigDict(from_attributes=True)
    id: int
    activo: bool = True
    # Lo que la pantalla necesita mostrar sin tener que resolver la herencia por su cuenta.
    responsable_nombre: str | None = None
    responsable_correo: str | None = None
    responsable_propio: bool = False


class ProcesoSalida(ProcesoEntrada):
    model_config = ConfigDict(from_attributes=True)
    id: int
    activo: bool = True
    # Derivada del subproceso de mayor criticidad. Es de lectura: no se puede fijar en el
    # proceso, y por eso no está en `ProcesoEntrada`.
    criticidad: str = "Bajo"
    critico: bool = False
    responsable_nombre: str | None = None
    responsable_correo: str | None = None
    subprocesos: list[SubprocesoSalida] = []


class ResponsableSalida(BaseModel):
    """Lo mínimo para poblar el selector de responsable. Nada más."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    nombre: str
    correo: str | None = None
    usuario: str


class ActivoEntrada(BaseModel):
    codigo: str = Field(min_length=1, max_length=24)
    nombre: str = Field(min_length=3, max_length=LARGO_NOMBRE)
    tipo: str = Field(default="Información", max_length=60)
    propietario: str | None = Field(default=None, max_length=160)
    custodio: str | None = Field(default=None, max_length=160)
    clasificacion: str = Field(default="Interno", max_length=40)
    confidencialidad: int = Field(default=3, ge=1, le=5)
    integridad: int = Field(default=3, ge=1, le=5)
    disponibilidad: int = Field(default=3, ge=1, le=5)
    proceso_id: int | None = None
    rto_horas: float | None = Field(default=None, ge=0)
    rpo_horas: float | None = Field(default=None, ge=0)


class ActivoSalida(ActivoEntrada):
    model_config = ConfigDict(from_attributes=True)
    id: int
    activo: bool = True
    criticidad: str = "Media"


class ParametroEntrada(BaseModel):
    valor: str = Field(min_length=1)


# ═════════════════════════════════════════════════════════════════════════════
# Metodología y taxonomías
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/metodologia", summary="Escalas, pesos y fórmulas vigentes")
def ver_metodologia(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    escala_p, escala_i = svc.escalas(db)
    base = metodologia.resumen(escala_p, escala_i)
    # El nombre de la metodología y las escalas los define la entidad: el motor solo
    # describe la mecánica del cálculo, que es la que no cambia entre metodologías.
    base["metodologia"] = svc.leer(db, "metodologia", base["metodologia"])
    base["umbrales_vigentes"] = svc.umbrales(db)
    apetito, tolerancia = svc.apetito_tolerancia(db)
    base["apetito"] = apetito
    base["tolerancia"] = tolerancia
    base["entidad"] = svc.leer(db, "entidad")
    base["score_maximo"] = metodologia.score_maximo(
        svc.modo_escala(db), escala_p, escala_i
    )
    return base


@router.get("/taxonomias", summary="Listas de valores para los formularios")
def taxonomias(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    return {
        # Las categorías salen de la configuración de la entidad, no de la constante: son
        # las de su política de riesgos. Cada una lleva su perfil, que es lo que la pantalla
        # usa para decidir qué campos mostrar.
        "tipos_riesgo": [
            {"codigo": t.codigo, "nombre": t.nombre, "perfil": t.perfil}
            for t in svc.tipos_riesgo(db)
        ],
        "perfiles_tipo": [
            {"clave": c, "descripcion": d} for c, d in metodologia.PERFILES_TIPO
        ],
        "factores_ro": list(metodologia.FACTORES_RO),
        "tipos_evento": list(metodologia.TIPOS_EVENTO),
        "dimensiones_si": list(metodologia.DIMENSIONES_SI),
        "estrategias": list(metodologia.ESTRATEGIAS_TRATAMIENTO),
        "tipos_control": list(metodologia.TIPOS_CONTROL),
        "naturaleza_control": list(metodologia.NATURALEZA_CONTROL),
        "frecuencias": list(metodologia.FRECUENCIAS),
        "escala_probabilidad": [
            {"nivel": n.nivel, "etiqueta": n.etiqueta, "factor": n.factor, "criterio": n.criterio}
            for n in metodologia.ESCALA_PROBABILIDAD
        ],
        "escala_impacto": [
            {"nivel": n.nivel, "etiqueta": n.etiqueta, "factor": n.factor, "criterio": n.criterio}
            for n in metodologia.ESCALA_IMPACTO
        ],
        "escala_calificacion": [
            {"valor": v, "etiqueta": e} for v, e in metodologia.ESCALA_CALIFICACION
        ],
        "variables_diseno": metodologia.ETIQUETAS_DISENO,
        "variables_ejecucion": metodologia.ETIQUETAS_EJECUCION,
        "estados_riesgo": [
            "Identificado", "En evaluación", "Evaluado", "En tratamiento", "Monitoreado", "Cerrado",
        ],
        "estados_plan": ["Pendiente", "En curso", "Ejecutado", "Vencido", "Cerrado", "Cancelado"],
        "prioridades": ["Baja", "Media", "Alta", "Crítica"],
        "severidades": ["Baja", "Media", "Alta", "Crítica"],
        "clasificaciones_activo": ["Público", "Interno", "Confidencial", "Secreto"],
    }


# ═════════════════════════════════════════════════════════════════════════════
# Parámetros del sistema
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/parametros", summary="Parámetros del sistema")
def listar_parametros(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    filas = db.execute(select(Configuracion).order_by(Configuracion.grupo, Configuracion.clave))
    agrupados: dict[str, list[dict]] = {}
    for cfg in filas.scalars().all():
        agrupados.setdefault(cfg.grupo, []).append(
            {"clave": cfg.clave, "valor": cfg.valor, "descripcion": cfg.descripcion}
        )
    return agrupados


# Parámetros cuyo cambio altera la clasificación de toda la matriz
PARAMETROS_DE_CALCULO = frozenset({
    "escala_criticidad", "factor_mitigacion",
    "agregacion_controles", "efecto_por_tipo_control",
    "umbral_moderado", "umbral_alto", "umbral_muy_alto",
    "apetito", "tolerancia",
    "efectividad_fuerte", "efectividad_moderada",
})


def _validar_parametro(clave: str, valor: str) -> None:
    """Rechaza valores que dejarían el motor de cálculo en un estado incoherente."""
    if clave == "agregacion_controles":
        if valor.strip().lower() not in metodologia.MODOS_AGREGACION:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": "El modo de agregación de controles no es válido.",
                    "detalles": [
                        "«capas»: defensa en profundidad, cada control actúa sobre lo que "
                        "dejó pasar el anterior. Recomendado.",
                        "«promedio»: media simple de las solideces, pero "
                        "documentar un control débil empeora el residual.",
                        "«mejor»: solo cuenta el control más sólido.",
                    ],
                },
            )
        return

    if clave == "efecto_por_tipo_control":
        if valor.strip().lower() not in ("true", "false", "1", "0", "si", "sí", "no"):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "El efecto por tipo de control debe ser verdadero o falso.",
            )
        return

    if clave == "escala_criticidad":
        if valor.strip().lower() not in metodologia.MODOS_ESCALA:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": "El modo de escala no es válido.",
                    "detalles": [
                        "Valores admitidos: «factores» (score por producto de los factores "
                        "de la escala) o «normalizada» (producto de los niveles, hasta 25).",
                    ],
                },
            )
        return

    if clave == "factor_mitigacion":
        try:
            numero = float(valor)
        except ValueError:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "El factor de mitigación debe ser un número entre 0 y 1.",
            ) from None
        if not 0 <= numero <= 1:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": f"El factor de mitigación debe estar entre 0 y 1; se recibió {numero}.",
                    "detalles": [
                        "Con 0.5 un control perfecto reduce el riesgo a la mitad.",
                        "Con 1 un control perfecto lleva el residual a cero.",
                    ],
                },
            )
        return

    if clave in ("umbral_moderado", "umbral_alto", "umbral_muy_alto", "apetito", "tolerancia"):
        try:
            float(valor)
        except ValueError:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"El parámetro «{clave}» debe ser un número.",
            ) from None


@router.put("/parametros/{clave}", summary="Actualizar un parámetro")
def actualizar_parametro(
    clave: str,
    datos: ParametroEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    """
    Cambia un parámetro y, si afecta al cálculo, revalora la matriz completa.

    Sin ese recálculo las pantallas quedarían mostrando criticidades obtenidas con
    reglas que ya no rigen, que es peor que no haber cambiado el parámetro.
    """
    fila = db.execute(
        select(Configuracion).where(Configuracion.clave == clave)
    ).scalar_one_or_none()
    if fila is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No existe el parámetro «{clave}».")

    _validar_parametro(clave, datos.valor)

    anterior = fila.valor
    fila.valor = datos.valor
    db.add(fila)
    db.flush()

    recalculo = None
    if clave in PARAMETROS_DE_CALCULO:
        recalculo = riesgos_service.recalcular_matriz(db)

    descripcion = f"Parámetro «{clave}»: «{anterior}» → «{datos.valor}»."
    if recalculo:
        descripcion += (
            f" Se revaloró la matriz: {recalculo['riesgos_con_cambios']} de "
            f"{recalculo['riesgos_revisados']} riesgo(s) cambiaron de clasificación."
        )

    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="configuracion", entidad_id=fila.id,
        descripcion=descripcion,
        antes={"valor": anterior}, despues={"valor": datos.valor},
        ruta=str(request.url.path), confirmar=False,
    )
    db.commit()

    respuesta = {"clave": clave, "valor": fila.valor, "anterior": anterior}
    if recalculo:
        respuesta["recalculo"] = recalculo
    return respuesta


# ═════════════════════════════════════════════════════════════════════════════
# Calibración metodológica
# ═════════════════════════════════════════════════════════════════════════════


class CalibracionEntrada(BaseModel):
    escala_criticidad: str | None = Field(
        default=None, description="«factores» o «normalizada»"
    )
    agregacion_controles: str | None = Field(
        default=None, description="«capas», «promedio» o «mejor»"
    )
    efecto_por_tipo_control: bool | None = Field(
        default=None,
        description="Si los preventivos reducen probabilidad y los detectivos, impacto",
    )
    factor_mitigacion: float | None = Field(default=None, ge=0, le=1)
    aplicar_umbrales_sugeridos: bool = Field(
        default=False,
        description="Ajusta umbrales, apetito y tolerancia al preset del modo elegido",
    )


@router.get("/calibracion", summary="Calibración metodológica vigente")
def ver_calibracion(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    """
    Las dos decisiones que la entidad debe resolver, con su efecto explicado.

    Ambas son parámetros: se cambian aquí y el sistema revalora la matriz. No hay una
    respuesta correcta que el software pueda elegir por el Comité de Riesgos.
    """
    actual = svc.calibracion(db)
    return {
        "vigente": actual,
        "decisiones": [
            {
                "clave": "escala_criticidad",
                "titulo": "Lectura de la escala de criticidad",
                "valor": actual["escala_criticidad"],
                "opciones": [
                    {
                        "valor": metodologia.ESCALA_FACTORES,
                        "titulo": "Por factores de la escala",
                        "score_maximo": metodologia.PRESETS_ESCALA[
                            metodologia.ESCALA_FACTORES]["score_maximo"],
                        "explicacion": (
                            "El score es el producto de los factores (32 × 26 = 832). Es la "
                            "lectura más directa y produce una matriz severa: con el "
                            "umbral muy alto en 80, la fila de probabilidad alta cae en «Muy "
                            "alto» en casi todo su recorrido."
                        ),
                        "umbrales_sugeridos": metodologia.PRESETS_ESCALA[
                            metodologia.ESCALA_FACTORES],
                    },
                    {
                        "valor": metodologia.ESCALA_NORMALIZADA,
                        "titulo": "Normalizada 5×5",
                        "score_maximo": metodologia.PRESETS_ESCALA[
                            metodologia.ESCALA_NORMALIZADA]["score_maximo"],
                        "explicacion": (
                            "El score es el producto de los niveles (5 × 5 = 25), la matriz "
                            "habitual. Los umbrales 10/20/80 pierden sentido con esta escala y "
                            "hay que bajarlos; el preset sugerido usa 4/9/16."
                        ),
                        "umbrales_sugeridos": metodologia.PRESETS_ESCALA[
                            metodologia.ESCALA_NORMALIZADA],
                    },
                ],
            },
            {
                "clave": "agregacion_controles",
                "titulo": "Cómo se combinan varios controles sobre un riesgo",
                "valor": actual["agregacion_controles"],
                "opciones": [
                    {
                        "valor": metodologia.AGREGACION_CAPAS,
                        "titulo": "Defensa en profundidad",
                        "explicacion": (
                            "Cada control actúa sobre el riesgo que dejó pasar el anterior, "
                            "así que sus efectos se componen. Un control débil siempre aporta "
                            "algo y nunca perjudica, y cada control adicional aporta menos que "
                            "el anterior. Es el criterio de NIST y de la familia ISO/IEC 27000, "
                            "que es el marco que invoca la Res. SBS 504-2021."
                        ),
                        "recomendado": True,
                    },
                    {
                        "valor": metodologia.AGREGACION_PROMEDIO,
                        "titulo": "Promedio de las solideces",
                        "explicacion": (
                            "Media simple de las solideces. Tiene una consecuencia perversa: "
                            "documentar honestamente un control débil baja el promedio y "
                            "EMPEORA el riesgo residual, así que premia ocultar controles."
                        ),
                        "recomendado": False,
                    },
                    {
                        "valor": metodologia.AGREGACION_MEJOR,
                        "titulo": "Solo el control más sólido",
                        "explicacion": (
                            "El más conservador: asume que los demás controles no aportan "
                            "aseguramiento independiente. Razonable cuando los controles son "
                            "variantes del mismo mecanismo y no capas distintas."
                        ),
                        "recomendado": False,
                    },
                ],
            },
            {
                "clave": "efecto_por_tipo_control",
                "titulo": "El tipo de control determina sobre qué actúa",
                "valor": actual["efecto_por_tipo_control"],
                "explicacion": (
                    "Con esta regla activa, un control preventivo reduce la PROBABILIDAD "
                    "—evita que el evento ocurra— y uno detectivo o correctivo reduce el "
                    "IMPACTO —no lo evita, limita el daño que alcanza a producir—. Es la "
                    "clasificación de COSO y de la práctica de riesgo operacional. "
                    "Desactivada, todos los controles reducen la probabilidad, que es la "
                    "lectura literal más simple: eso sobreestima la mitigación, porque un arqueo "
                    "de caja no impide el faltante, solo lo descubre."
                ),
                "referencia": (
                    "COSO 2013, Principio 10: seleccionar una combinación de tipos de "
                    "actividades de control."
                ),
            },
            {
                "clave": "factor_mitigacion",
                "titulo": "Alcance máximo de la mitigación por controles",
                "valor": actual["factor_mitigacion"],
                "explicacion": (
                    "Proporción de la probabilidad que un control perfecto puede eliminar. "
                    f"Con el valor vigente ({actual['factor_mitigacion']:g}), un control con "
                    f"solidez 100 % reduce el riesgo en "
                    f"{actual['factor_mitigacion'] * 100:g} %: un inherente de 240 queda en "
                    f"{240 * (1 - actual['factor_mitigacion']):g}. Con 1 el residual llegaría a 0."
                ),
                "referencias": [
                    {"valor": 0.5, "efecto": "Valor de partida: reduce a la mitad"},
                    {"valor": 0.75, "efecto": "Un control perfecto reduce el riesgo a la cuarta parte"},
                    {"valor": 1.0, "efecto": "Un control perfecto anula el riesgo residual"},
                ],
            },
        ],
    }


@router.post("/calibracion/simular", summary="Simular un cambio de calibración")
def simular_calibracion(
    datos: CalibracionEntrada,
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
) -> dict:
    """
    Muestra qué le pasaría a la matriz con otra calibración, sin modificar nada.

    Es la pantalla que permite decidir con cifras en vez de a ciegas: devuelve riesgo
    por riesgo la criticidad actual y la que resultaría, y el conteo de los que
    cambiarían de clasificación o de valoración frente al apetito.
    """
    vigente = svc.calibracion(db)
    modo = (datos.escala_criticidad or vigente["escala_criticidad"]).strip().lower()
    if modo not in metodologia.MODOS_ESCALA:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"El modo «{modo}» no existe. Usa «factores» o «normalizada».",
        )
    mitigacion = (
        vigente["factor_mitigacion"] if datos.factor_mitigacion is None
        else datos.factor_mitigacion
    )
    modo_agr = (datos.agregacion_controles or vigente["agregacion_controles"]).strip().lower()
    if modo_agr not in metodologia.MODOS_AGREGACION:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"El modo de agregación «{modo_agr}» no existe.",
        )
    por_tipo = (
        vigente["efecto_por_tipo_control"] if datos.efecto_por_tipo_control is None
        else datos.efecto_por_tipo_control
    )

    if datos.aplicar_umbrales_sugeridos:
        preset = metodologia.PRESETS_ESCALA[modo]
        umbrales = {
            "moderado": preset["umbral_moderado"],
            "alto": preset["umbral_alto"],
            "muy_alto": preset["umbral_muy_alto"],
        }
        apetito, tolerancia = preset["apetito"], preset["tolerancia"]
    else:
        umbrales = vigente["umbrales"]
        apetito, tolerancia = vigente["apetito"], vigente["tolerancia"]

    riesgos = db.execute(
        select(Riesgo).where(Riesgo.activo == True).order_by(Riesgo.codigo)
    ).scalars().unique().all()

    detalle = []
    cambian_criticidad = 0
    cambian_valoracion = 0
    for riesgo in riesgos:
        agregado = riesgos_service.agregacion_de_controles(riesgo, modo_agr, por_tipo)
        simulado = metodologia.evaluar_riesgo(
            nivel_probabilidad=riesgo.nivel_probabilidad,
            nivel_impacto=riesgo.nivel_impacto,
            solidez_controles=agregado["solidez"],
            impacto_soles=riesgo.impacto_soles,
            umbrales=umbrales,
            apetito=apetito,
            tolerancia=tolerancia,
            modo_escala=modo,
            factor_mitigacion=mitigacion,
            mitigacion_probabilidad=agregado["mitigacion_probabilidad"],
            mitigacion_impacto=agregado["mitigacion_impacto"],
        )
        criticidad_cambia = simulado.criticidad_residual != (
            riesgo.criticidad_residual or "Sin evaluar")
        valoracion_cambia = simulado.valoracion != (riesgo.valoracion or "Sin valorar")
        cambian_criticidad += int(criticidad_cambia)
        cambian_valoracion += int(valoracion_cambia)
        detalle.append({
            "codigo": riesgo.codigo,
            "nombre": riesgo.nombre,
            "score_inherente": {
                "vigente": riesgo.score_inherente, "simulado": simulado.score_inherente},
            "criticidad_inherente": {
                "vigente": riesgo.criticidad_inherente,
                "simulado": simulado.criticidad_inherente},
            "score_residual": {
                "vigente": riesgo.score_residual, "simulado": simulado.score_residual},
            "criticidad_residual": {
                "vigente": riesgo.criticidad_residual or "Sin evaluar",
                "simulado": simulado.criticidad_residual},
            "valoracion": {
                "vigente": riesgo.valoracion or "Sin valorar", "simulado": simulado.valoracion},
            "cambia": criticidad_cambia or valoracion_cambia,
        })

    def contar(clave: str, cual: str) -> dict[str, int]:
        conteo: dict[str, int] = {}
        for fila in detalle:
            nivel = fila[clave][cual]
            conteo[nivel] = conteo.get(nivel, 0) + 1
        return conteo

    return {
        "simulacion": {
            "escala_criticidad": modo,
            "agregacion_controles": modo_agr,
            "efecto_por_tipo_control": por_tipo,
            "factor_mitigacion": mitigacion,
            "umbrales": umbrales,
            "apetito": apetito,
            "tolerancia": tolerancia,
            "score_maximo": metodologia.PRESETS_ESCALA[modo]["score_maximo"],
        },
        "vigente": vigente,
        "riesgos_evaluados": len(detalle),
        "cambian_de_criticidad": cambian_criticidad,
        "cambian_de_valoracion": cambian_valoracion,
        "criticidad_residual": {
            "vigente": contar("criticidad_residual", "vigente"),
            "simulado": contar("criticidad_residual", "simulado"),
        },
        "valoracion": {
            "vigente": contar("valoracion", "vigente"),
            "simulado": contar("valoracion", "simulado"),
        },
        "detalle": detalle,
        "nota": "Esta simulación no modifica nada. Aplícala cuando el Comité lo resuelva.",
    }


@router.post("/calibracion", summary="Aplicar una calibración")
def aplicar_calibracion(
    datos: CalibracionEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    """Guarda la calibración elegida y revalora la matriz completa."""
    if (datos.escala_criticidad is None and datos.factor_mitigacion is None
            and datos.agregacion_controles is None
            and datos.efecto_por_tipo_control is None
            and not datos.aplicar_umbrales_sugeridos):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio de calibración."
        )

    antes = svc.calibracion(db)
    cambios: list[str] = []

    def escribir(clave: str, valor: str) -> None:
        fila = db.execute(
            select(Configuracion).where(Configuracion.clave == clave)
        ).scalar_one_or_none()
        if fila is None:
            return
        if fila.valor != valor:
            cambios.append(f"{clave}: «{fila.valor}» → «{valor}»")
            fila.valor = valor
            db.add(fila)

    modo = antes["escala_criticidad"]
    if datos.escala_criticidad is not None:
        modo = datos.escala_criticidad.strip().lower()
        _validar_parametro("escala_criticidad", modo)
        escribir("escala_criticidad", modo)

    if datos.agregacion_controles is not None:
        modo_agr = datos.agregacion_controles.strip().lower()
        _validar_parametro("agregacion_controles", modo_agr)
        escribir("agregacion_controles", modo_agr)

    if datos.efecto_por_tipo_control is not None:
        escribir("efecto_por_tipo_control", str(datos.efecto_por_tipo_control).lower())

    if datos.factor_mitigacion is not None:
        escribir("factor_mitigacion", str(datos.factor_mitigacion))

    if datos.aplicar_umbrales_sugeridos:
        preset = metodologia.PRESETS_ESCALA[modo]
        for clave in ("umbral_moderado", "umbral_alto", "umbral_muy_alto",
                      "apetito", "tolerancia"):
            escribir(clave, str(preset[clave]))

    db.flush()
    recalculo = riesgos_service.recalcular_matriz(db)

    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="configuracion",
        descripcion=(
            "Calibración metodológica actualizada. "
            + ("; ".join(cambios) if cambios else "Sin cambios de valor.")
            + f" Se revaloró la matriz: {recalculo['riesgos_con_cambios']} de "
              f"{recalculo['riesgos_revisados']} riesgo(s) cambiaron de clasificación."
        ),
        antes=antes, despues=svc.calibracion(db),
        ruta=str(request.url.path), confirmar=False,
    )
    db.commit()

    return {
        "calibracion": svc.calibracion(db),
        "cambios": cambios,
        "recalculo": recalculo,
    }


# ═════════════════════════════════════════════════════════════════════════════
# Utilidades genéricas de CRUD
# ═════════════════════════════════════════════════════════════════════════════


def _crear(db, request, autor, modelo, datos: BaseModel, entidad: str, campo_unico="codigo"):
    valor = getattr(datos, campo_unico)
    existente = db.execute(
        select(modelo).where(getattr(modelo, campo_unico) == valor)
    ).scalar_one_or_none()
    if existente:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Ya existe un registro con el código «{valor}»."
        )
    objeto = modelo(**datos.model_dump())
    db.add(objeto)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No se pudo guardar: revisa que las referencias indicadas existan.",
        ) from exc
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad=entidad, entidad_id=objeto.id,
        descripcion=f"Se creó «{valor}».", despues=auditoria.instantanea(objeto),
        ruta=str(request.url.path), confirmar=False,
    )
    db.commit()
    db.refresh(objeto)
    return objeto


def _editar(db, request, autor, objeto, datos: BaseModel, entidad: str):
    if objeto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el registro indicado.")
    antes = auditoria.instantanea(objeto)
    for campo, valor in datos.model_dump(exclude_unset=True).items():
        setattr(objeto, campo, valor)
    db.add(objeto)
    db.flush()
    auditoria.registrar_cambio(
        db, usuario=autor, entidad=entidad, objeto=objeto, antes=antes,
        origen_ip=None, confirmar=False,
    )
    db.commit()
    db.refresh(objeto)
    return objeto


def _dar_de_baja(db, request, autor, objeto, entidad: str, etiqueta: str):
    if objeto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el registro indicado.")
    objeto.activo = False
    db.add(objeto)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad=entidad, entidad_id=objeto.id,
        descripcion=f"Se dio de baja «{etiqueta}».", ruta=str(request.url.path), confirmar=False,
    )
    db.commit()
    return {"mensaje": f"«{etiqueta}» quedó dado de baja. La información histórica se conserva."}


# ═════════════════════════════════════════════════════════════════════════════
# Áreas
# ═════════════════════════════════════════════════════════════════════════════


@areas_router.get("", response_model=list[AreaSalida], summary="Listar áreas")
def listar_areas(
    db: DbSession, _: Usuario = Depends(requiere("catalogo:ver")), solo_activas: bool = False
) -> Any:
    consulta = select(Area).order_by(Area.codigo)
    if solo_activas:
        consulta = consulta.where(Area.activo == True)
    return db.execute(consulta).scalars().unique().all()


@areas_router.post("", response_model=AreaSalida, status_code=201, summary="Crear área")
def crear_area(
    datos: AreaEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> Any:
    return _crear(db, request, autor, Area, datos, "area")


@areas_router.patch("/{area_id}", response_model=AreaSalida, summary="Editar área")
def editar_area(
    area_id: int, datos: AreaEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> Any:
    return _editar(db, request, autor, db.get(Area, area_id), datos, "area")


# ═════════════════════════════════════════════════════════════════════════════
# Eliminación definitiva de un registro de catálogo
# ═════════════════════════════════════════════════════════════════════════════
#
# Distinta de dar de baja, y a propósito:
#
#   Dar de baja  lo oculta de los listados y conserva su historial. Es lo correcto para algo
#                que la entidad usó y dejó de usar: los riesgos y los eventos de años
#                anteriores siguen apuntando a él, y la SBS puede preguntar por ellos.
#
#   Eliminar     lo borra de la base. Es lo correcto para algo que nunca debió existir: un
#                código mal escrito, una fila duplicada de una importación, una prueba.
#
# Sin la segunda, corregir un error de tipeo obligaba a entrar a la base de datos, que es
# exactamente lo que un sistema con pista de auditoría no debería empujar a nadie a hacer.
#
# Solo la ejerce quien tiene «config:administrar», que de los seis perfiles es únicamente
# Administrador. `catalogo:administrar` lo tiene también Gestor de Riesgos, y borrar de la base
# no es una atribución de la segunda línea de defensa.

# Qué apunta a cada catálogo. Se declara acá, junto a la operación que lo usa, y la prueba de
# contrato comprueba que no falte ninguna clave foránea real: una referencia olvidada acá es un
# registro huérfano en producción.
REFERENCIAS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "area": (
        ("proceso", "area_id", "proceso(s)"),
        ("usuario", "area_id", "cuenta(s) de usuario"),
        ("riesgo", "area_id", "riesgo(s)"),
        ("evento_riesgo", "area_id", "evento(s) de pérdida"),
        ("cargo", "area_id", "cargo(s)"),
        ("ejecutor_retiro", "area_id", "ejecutor(es) de retiro"),
    ),
    "proceso": (
        ("subproceso", "proceso_id", "subproceso(s)"),
        ("activo_informacion", "proceso_id", "activo(s) de información"),
        ("riesgo", "proceso_id", "riesgo(s)"),
        ("evento_riesgo", "proceso_id", "evento(s) de pérdida"),
        ("kri", "proceso_id", "indicador(es)"),
    ),
    "activo_informacion": (
        ("aplicativo", "activo_informacion_id", "aplicativo(s)"),
        ("riesgo_activo", "activo_id", "riesgo(s) que lo afectan"),
    ),
}


def _quien_lo_usa(db: DbSession, tabla: str, registro_id: int) -> list[str]:
    """Qué está apuntando a este registro, en palabras."""
    from sqlalchemy import text as _sql

    usos: list[str] = []
    for hija, columna, etiqueta in REFERENCIAS.get(tabla, ()):
        cuantos = db.execute(
            _sql(f"SELECT COUNT(*) FROM {hija} WHERE {columna} = :id"), {"id": registro_id}
        ).scalar_one()
        if cuantos:
            usos.append(f"{cuantos} {etiqueta}")
    return usos


def _eliminar_definitivo(
    db: DbSession, request: Request, autor: Usuario, objeto, tabla: str, etiqueta: str,
) -> dict:
    """
    Borra el registro, pero solo si nada lo referencia.

    La comprobación no es una formalidad: sin ella, borrar un proceso dejaría riesgos apuntando
    a un identificador que ya no existe, y esos riesgos desaparecerían de los listados o los
    romperían. El mensaje dice QUÉ lo está usando y cuántos, porque «no se puede eliminar» sin
    más obliga a averiguarlo a mano.
    """
    if objeto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el registro indicado.")

    usos = _quien_lo_usa(db, tabla, objeto.id)
    if usos:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"No se puede eliminar «{etiqueta}» porque está en uso.",
                "detalles": [
                    "Lo referencian: " + ", ".join(usos) + ".",
                    "Eliminarlo dejaría esos registros apuntando a algo que ya no existe. "
                    "Si dejó de usarse, dale de baja: se oculta de los listados y conserva su "
                    "historial, que es lo que la SBS puede pedir.",
                ],
            },
        )

    antes = auditoria.instantanea(objeto)
    codigo = getattr(objeto, "codigo", objeto.id)
    db.delete(objeto)
    db.flush()
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad=tabla, entidad_id=None,
        descripcion=(
            f"Se ELIMINÓ definitivamente «{codigo} — {etiqueta}». No tenía ningún registro "
            "que lo referenciara. Esta operación no se puede deshacer."
        ),
        antes=antes, ruta=str(request.url.path), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": f"«{etiqueta}» se eliminó definitivamente.",
        "eliminado": True,
    }


@router.get("/inventario", summary="Cuántos registros tiene cada catálogo")
def inventario(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    """
    Los totales de áreas, procesos, subprocesos y activos, para el tablero.

    Se cuenta en la base con COUNT y no trayendo las listas para medirlas en el navegador: el
    tablero es lo primero que se carga al entrar, y traer cuatro inventarios completos para
    mostrar cuatro números es el tipo de decisión que hace que una pantalla tarde tres segundos
    en aparecer cuando la entidad lleva dos años de datos.

    Solo cuenta los vigentes. Un catálogo dado de baja sigue en la base para sostener el
    historial, pero no es parte del inventario que alguien mira para saber cuánto tiene.
    """
    def cuantos(modelo, *condiciones):
        return db.execute(
            select(func.count(modelo.id)).where(modelo.activo == True, *condiciones)
        ).scalar_one()

    return {
        "areas": cuantos(Area),
        "procesos": cuantos(Proceso),
        "subprocesos": cuantos(Subproceso),
        "activos": cuantos(ActivoInformacion),
        # Cuántos procesos no tienen ningún tramo declarado. Es el hueco que importa: sin
        # subprocesos no hay dónde valorar la criticidad ni a quién atribuir cada tramo.
        "procesos_sin_subprocesos": db.execute(
            select(func.count(Proceso.id)).where(
                Proceso.activo == True,
                ~Proceso.subprocesos.any(Subproceso.activo == True),
            )
        ).scalar_one(),
    }


@areas_router.delete("/{area_id}/definitivo", summary="Eliminar un área definitivamente")
def eliminar_area(
    area_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    area = db.get(Area, area_id)
    return _eliminar_definitivo(
        db, request, autor, area, "area", area.nombre if area else ""
    )


@procesos_router.delete("/{proceso_id}/definitivo", summary="Eliminar un proceso definitivamente")
def eliminar_proceso(
    proceso_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    proceso = db.get(Proceso, proceso_id)
    return _eliminar_definitivo(
        db, request, autor, proceso, "proceso", proceso.nombre if proceso else ""
    )


@activos_router.delete("/{activo_id}/definitivo", summary="Eliminar un activo definitivamente")
def eliminar_activo(
    activo_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    activo = db.get(ActivoInformacion, activo_id)
    return _eliminar_definitivo(
        db, request, autor, activo, "activo_informacion",
        activo.nombre if activo else "",
    )


@areas_router.delete("/{area_id}", summary="Dar de baja un área")
def baja_area(
    area_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> dict:
    area = db.get(Area, area_id)
    return _dar_de_baja(db, request, autor, area, "area", area.nombre if area else "")


# ═════════════════════════════════════════════════════════════════════════════
# Procesos y subprocesos
# ═════════════════════════════════════════════════════════════════════════════


def _validar_criticidad(datos) -> None:
    """Solo los tres niveles declarados. Texto libre acá terminaría en «ALTO», «alta» y «A»."""
    nivel = getattr(datos, "criticidad", None)
    if nivel is not None and nivel not in NIVELES_PROCESO:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"«{nivel}» no es un nivel de criticidad válido.",
                "detalles": ["Los niveles son: " + ", ".join(NIVELES_PROCESO) + "."],
            },
        )


def recalcular_criticidad(db: DbSession, proceso: Proceso) -> str:
    """
    Fija la criticidad del proceso como la MÁS ALTA de sus subprocesos activos.

    Se hace acá, en un solo sitio, y se llama desde las tres operaciones que pueden cambiarla
    —crear, editar y dar de baja un subproceso—. Calcularla al vuelo en cada listado obligaría
    a unir con subprocesos en toda consulta; guardarla deja el filtro por criticidad como una
    comparación indexada sobre una columna.

    Un proceso sin subprocesos activos queda en «Bajo»: no hay nada que valorar todavía.
    """
    niveles = [
        s.criticidad for s in proceso.subprocesos
        if s.activo and s.criticidad in NIVELES_PROCESO
    ]
    proceso.criticidad = (
        max(niveles, key=NIVELES_PROCESO.index) if niveles else NIVEL_PROCESO_BAJO
    )
    db.add(proceso)
    return proceso.criticidad


def _validar_responsable(db: DbSession, datos) -> None:
    """
    Comprueba la cuenta vinculada, si la hay.

    Vincular a una cuenta desactivada es la forma silenciosa de dejar un proceso sin
    responsable: el nombre sigue apareciendo en la pantalla, y el aviso no le llega a nadie
    porque esa persona ya no entra.
    """
    if getattr(datos, "responsable_id", None) is None:
        return
    cuenta = db.get(Usuario, datos.responsable_id)
    if cuenta is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No existe la cuenta indicada como responsable."
        )
    if not cuenta.activo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"La cuenta «{cuenta.usuario}» está desactivada.",
                "detalles": [
                    "Vincularla dejaría el proceso con un responsable que no puede entrar ni "
                    "recibir avisos.",
                    "Elige otra cuenta, o escribe el nombre y el correo a mano.",
                ],
            },
        )
    if not cuenta.correo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"La cuenta «{cuenta.usuario}» no tiene correo registrado.",
                "detalles": [
                    "Sin correo no se le puede avisar nada. Regístraselo en "
                    "Administración → Usuarios, o escribe el correo a mano acá.",
                ],
            },
        )


@procesos_router.get(
    "/responsables", response_model=list[ResponsableSalida],
    summary="Cuentas que pueden figurar como responsable",
)
def listar_responsables(
    db: DbSession, _: Usuario = Depends(requiere("catalogo:ver")),
) -> Any:
    """
    Las cuentas activas con correo, para el selector de responsable.

    Ruta propia y no la de administración de usuarios: quien mantiene el mapa de procesos
    necesita elegir una persona, no ver los perfiles, los bloqueos ni los últimos accesos de
    todo el mundo. Se devuelven cuatro campos y ninguno más.

    Se excluyen las cuentas sin correo a propósito: aparecerían en la lista, alguien las
    elegiría, y el aviso no llegaría a ningún sitio sin que nada fallara.
    """
    return db.execute(
        select(Usuario)
        .where(Usuario.activo == True, Usuario.correo.is_not(None), Usuario.correo != "")
        .order_by(Usuario.nombre)
    ).scalars().unique().all()


@procesos_router.get("", response_model=list[ProcesoSalida], summary="Listar procesos")
def listar_procesos(
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
    area_id: int | None = None,
    solo_criticos: bool = False,
    criticidad: str | None = None,
) -> Any:
    consulta = select(Proceso).order_by(Proceso.codigo)
    if area_id:
        consulta = consulta.where(Proceso.area_id == area_id)
    # `solo_criticos` se conserva por los consumidores que ya lo usan; con tres niveles, «los
    # críticos» son los de nivel Alto.
    if solo_criticos:
        consulta = consulta.where(Proceso.criticidad == NIVEL_PROCESO_ALTO)
    if criticidad:
        if criticidad not in NIVELES_PROCESO:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {"error": f"«{criticidad}» no es un nivel válido.",
                 "detalles": ["Los niveles son: " + ", ".join(NIVELES_PROCESO) + "."]},
            )
        consulta = consulta.where(Proceso.criticidad == criticidad)
    return db.execute(consulta).scalars().unique().all()


@procesos_router.post("", response_model=ProcesoSalida, status_code=201, summary="Crear proceso")
def crear_proceso(
    datos: ProcesoEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> Any:
    _validar_responsable(db, datos)
    return _crear(db, request, autor, Proceso, datos, "proceso")


@procesos_router.patch("/{proceso_id}", response_model=ProcesoSalida, summary="Editar proceso")
def editar_proceso(
    proceso_id: int, datos: ProcesoEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> Any:
    _validar_responsable(db, datos)
    return _editar(db, request, autor, db.get(Proceso, proceso_id), datos, "proceso")


@procesos_router.delete("/{proceso_id}", summary="Dar de baja un proceso")
def baja_proceso(
    proceso_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> dict:
    proceso = db.get(Proceso, proceso_id)
    return _dar_de_baja(db, request, autor, proceso, "proceso", proceso.nombre if proceso else "")


@procesos_router.post(
    "/{proceso_id}/subprocesos", response_model=SubprocesoSalida, status_code=201,
    summary="Agregar subproceso",
)
def crear_subproceso(
    proceso_id: int, datos: SubprocesoEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> Any:
    if db.get(Proceso, proceso_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el proceso indicado.")
    if db.execute(
        select(Subproceso).where(Subproceso.codigo == datos.codigo)
    ).scalar_one_or_none():
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Ya existe un subproceso con el código «{datos.codigo}»."
        )
    _validar_criticidad(datos)
    _validar_responsable(db, datos)
    sub = Subproceso(**datos.model_dump(), proceso_id=proceso_id)
    db.add(sub)
    db.flush()
    nivel_proceso = recalcular_criticidad(db, db.get(Proceso, proceso_id))
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="subproceso", entidad_id=sub.id,
        descripcion=(
            f"Se creó el subproceso «{sub.codigo} — {sub.nombre}», criticidad "
            f"{sub.criticidad}"
            + (f", a cargo de {sub.responsable_nombre}." if sub.responsable_propio
               else ", que hereda el responsable del proceso.")
            + f" El proceso queda en criticidad {nivel_proceso}."
        ),
        ruta=str(request.url.path), confirmar=False,
    )
    db.commit()
    db.refresh(sub)
    return sub


@procesos_router.patch(
    "/{proceso_id}/subprocesos/{subproceso_id}", response_model=SubprocesoSalida,
    summary="Editar subproceso",
)
def editar_subproceso(
    proceso_id: int, subproceso_id: int, datos: SubprocesoEntrada,
    request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> Any:
    """
    Faltaba. Un subproceso solo se podía crear, así que corregir un nombre mal escrito —o
    asignarle responsable— obligaba a borrarlo y volver a crearlo, perdiendo su historial.
    """
    sub = db.get(Subproceso, subproceso_id)
    if sub is None or sub.proceso_id != proceso_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el subproceso indicado.")

    repetido = db.execute(
        select(Subproceso).where(
            Subproceso.codigo == datos.codigo, Subproceso.id != subproceso_id
        )
    ).scalar_one_or_none()
    if repetido is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Ya existe un subproceso con el código «{datos.codigo}»."
        )

    _validar_criticidad(datos)
    _validar_responsable(db, datos)
    antes = auditoria.instantanea(sub)
    for campo, valor in datos.model_dump().items():
        setattr(sub, campo, valor)
    db.add(sub)
    db.flush()
    nivel_proceso = recalcular_criticidad(db, sub.proceso)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="subproceso", entidad_id=sub.id,
        descripcion=(
            f"Se modificó el subproceso «{sub.codigo} — {sub.nombre}». Criticidad: "
            f"{sub.criticidad}. Responsable: "
            + (f"{sub.responsable_nombre}." if sub.responsable_propio
               else "heredado del proceso.")
            + f" El proceso queda en criticidad {nivel_proceso}."
        ),
        antes=antes, despues=auditoria.instantanea(sub),
        ruta=str(request.url.path), confirmar=False,
    )
    db.commit()
    db.refresh(sub)
    return sub


@procesos_router.delete(
    "/{proceso_id}/subprocesos/{subproceso_id}", summary="Dar de baja un subproceso",
)
def baja_subproceso(
    proceso_id: int, subproceso_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> dict:
    """
    Lo desactiva; no lo borra. Un subproceso puede estar citado en riesgos y evaluaciones de
    años anteriores, y borrarlo dejaría esos registros apuntando a nada.
    """
    sub = db.get(Subproceso, subproceso_id)
    if sub is None or sub.proceso_id != proceso_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el subproceso indicado.")
    antes = auditoria.instantanea(sub)
    sub.activo = False
    db.add(sub)
    db.flush()
    # Dar de baja el subproceso más crítico puede bajar el nivel del proceso entero.
    recalcular_criticidad(db, sub.proceso)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="subproceso", entidad_id=sub.id,
        descripcion=f"Se dio de baja el subproceso «{sub.codigo} — {sub.nombre}».",
        antes=antes, despues=auditoria.instantanea(sub),
        ruta=str(request.url.path), confirmar=False,
    )
    db.commit()
    return {"mensaje": f"El subproceso «{sub.nombre}» quedó dado de baja."}


# ═════════════════════════════════════════════════════════════════════════════
# Activos de información
# ═════════════════════════════════════════════════════════════════════════════


@activos_router.get("", response_model=list[ActivoSalida], summary="Listar activos")
def listar_activos(
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
    proceso_id: int | None = None,
) -> Any:
    consulta = select(ActivoInformacion).order_by(ActivoInformacion.codigo)
    if proceso_id:
        consulta = consulta.where(ActivoInformacion.proceso_id == proceso_id)
    return db.execute(consulta).scalars().unique().all()


@activos_router.post("", response_model=ActivoSalida, status_code=201, summary="Registrar activo")
def crear_activo(
    datos: ActivoEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> Any:
    return _crear(db, request, autor, ActivoInformacion, datos, "activo_informacion")


@activos_router.patch("/{activo_id}", response_model=ActivoSalida, summary="Editar activo")
def editar_activo(
    activo_id: int, datos: ActivoEntrada, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> Any:
    return _editar(
        db, request, autor, db.get(ActivoInformacion, activo_id), datos, "activo_informacion"
    )


@activos_router.delete("/{activo_id}", summary="Dar de baja un activo")
def baja_activo(
    activo_id: int, request: Request, db: DbSession,
    autor: Usuario = Depends(requiere("catalogo:administrar")),
) -> dict:
    act = db.get(ActivoInformacion, activo_id)
    return _dar_de_baja(
        db, request, autor, act, "activo_informacion", act.nombre if act else ""
    )


# ═════════════════════════════════════════════════════════════════════════════
# Escalas de valoración
# ═════════════════════════════════════════════════════════════════════════════


class NivelEntrada(BaseModel):
    etiqueta: str = Field(min_length=1, max_length=40)
    factor: float = Field(gt=0)
    criterio: str = Field(default="", max_length=240)


class EscalasEntrada(BaseModel):
    probabilidad: list[NivelEntrada] = Field(min_length=5, max_length=5)
    impacto: list[NivelEntrada] = Field(min_length=5, max_length=5)


@router.get("/escalas", summary="Escalas de valoración vigentes")
def ver_escalas(db: DbSession, _: Usuario = Depends(requiere("catalogo:ver"))) -> dict:
    """
    Las dos escalas de cinco niveles, con los presets de uso frecuente.

    Cada entidad usa su propia progresión de factores. Una puede ser geométrica amplia:
    geométrica —1, 2, 4, 16, 32— y produce un score que llega a 832; una escala lineal de 1 a
    5 produce un score de hasta 25. No es un detalle de presentación: cambia por completo la
    forma de la matriz y el significado de los umbrales.
    """
    escala_p, escala_i = svc.escalas(db)
    modo = svc.modo_escala(db)

    return {
        "niveles": metodologia.NIVELES_ESCALA,
        "probabilidad": [
            {"nivel": n.nivel, "etiqueta": n.etiqueta, "factor": n.factor,
             "criterio": n.criterio} for n in escala_p
        ],
        "impacto": [
            {"nivel": n.nivel, "etiqueta": n.etiqueta, "factor": n.factor,
             "criterio": n.criterio} for n in escala_i
        ],
        "score_maximo": metodologia.score_maximo(modo, escala_p, escala_i),
        "umbrales_vigentes": svc.umbrales(db),
        "presets": [
            {"clave": clave, **valores} for clave, valores in
            metodologia.PRESETS_ESCALAS.items()
        ],
        "reglas": [
            f"Son siempre {metodologia.NIVELES_ESCALA} niveles. La cuadrícula del mapa de "
            "calor, las validaciones de entrada y las plantillas de importación están "
            "construidas sobre cinco, así que cambiar la cantidad no es un parámetro.",
            "Los factores deben crecer con el nivel. Si el nivel 4 tuviera un factor menor "
            "que el 3, subir la probabilidad de un riesgo bajaría su score.",
            "Al cambiar las escalas se revalora toda la matriz, y conviene revisar los "
            "umbrales de criticidad: solo tienen sentido en relación con el score máximo.",
        ],
    }


@router.post("/escalas/simular", summary="Efecto de un cambio de escalas")
def simular_escalas(
    datos: EscalasEntrada,
    db: DbSession,
    _: Usuario = Depends(requiere("catalogo:ver")),
) -> dict:
    """Revalora la matriz con las escalas propuestas, sin guardar nada."""
    contenido = datos.model_dump()
    problemas = (
        metodologia.validar_escala(contenido["probabilidad"], "probabilidad")
        + metodologia.validar_escala(contenido["impacto"], "impacto")
    )
    if problemas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": "Las escalas propuestas no son coherentes.", "detalles": problemas},
        )

    nueva_p, nueva_i = metodologia.escalas_desde(contenido)
    modo = svc.modo_escala(db)
    umbrales = svc.umbrales(db)
    apetito, tolerancia = svc.apetito_tolerancia(db)
    mitigacion = svc.factor_mitigacion(db)
    modo_agr = svc.modo_agregacion(db)
    por_tipo = svc.efecto_por_tipo(db)

    riesgos = db.execute(
        select(Riesgo).where(Riesgo.activo == True).order_by(Riesgo.codigo)
    ).scalars().unique().all()

    detalle, cambian = [], 0
    for riesgo in riesgos:
        agregado = riesgos_service.agregacion_de_controles(riesgo, modo_agr, por_tipo)
        simulado = metodologia.evaluar_riesgo(
            nivel_probabilidad=riesgo.nivel_probabilidad,
            nivel_impacto=riesgo.nivel_impacto,
            solidez_controles=agregado["solidez"],
            impacto_soles=riesgo.impacto_soles,
            umbrales=umbrales, apetito=apetito, tolerancia=tolerancia,
            modo_escala=modo, factor_mitigacion=mitigacion,
            mitigacion_probabilidad=agregado["mitigacion_probabilidad"],
            mitigacion_impacto=agregado["mitigacion_impacto"],
            escala_probabilidad=nueva_p, escala_impacto=nueva_i,
        )
        cambio = simulado.criticidad_inherente != riesgo.criticidad_inherente
        cambian += 1 if cambio else 0
        detalle.append({
            "codigo": riesgo.codigo,
            "nombre": riesgo.nombre,
            "score_inherente": {"actual": riesgo.score_inherente,
                                "simulado": simulado.score_inherente},
            "criticidad_inherente": {"actual": riesgo.criticidad_inherente,
                                     "simulado": simulado.criticidad_inherente},
            "criticidad_residual": {"actual": riesgo.criticidad_residual,
                                    "simulado": simulado.criticidad_residual},
            "cambia": cambio,
        })

    maximo = metodologia.score_maximo(modo, nueva_p, nueva_i)
    return {
        "score_maximo": {"actual": metodologia.score_maximo(modo, *svc.escalas(db)),
                         "simulado": maximo},
        "riesgos_evaluados": len(detalle),
        "riesgos_que_cambian": cambian,
        "detalle": detalle,
        "advertencia": (
            f"Con las escalas propuestas el score máximo pasa a {maximo:g}, y los umbrales "
            f"vigentes son {umbrales['moderado']:g} / {umbrales['alto']:g} / "
            f"{umbrales['muy_alto']:g}. Revísalos: si quedan muy por debajo del máximo, casi "
            "todo se clasificará como muy alto, y si quedan muy por encima, casi nada."
        ),
    }


@router.post("/escalas", summary="Cambiar las escalas de valoración")
def guardar_escalas(
    datos: EscalasEntrada,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    """
    Guarda las escalas y revalora la matriz completa.

    Es el cambio de mayor alcance que admite el sistema: altera el score de todos los riesgos
    a la vez. Queda asentado con los factores anteriores y los nuevos.
    """
    contenido = datos.model_dump()
    problemas = (
        metodologia.validar_escala(contenido["probabilidad"], "probabilidad")
        + metodologia.validar_escala(contenido["impacto"], "impacto")
    )
    if problemas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": "Las escalas no son coherentes.", "detalles": problemas},
        )

    anterior_p, anterior_i = svc.escalas(db)
    antes = {
        "probabilidad": [n.factor for n in anterior_p],
        "impacto": [n.factor for n in anterior_i],
    }

    svc.escribir(db, "escalas_valoracion", json.dumps(contenido, ensure_ascii=False))
    resultado = riesgos_service.recalcular_matriz(db)

    nueva_p, nueva_i = svc.escalas(db)
    despues = {
        "probabilidad": [n.factor for n in nueva_p],
        "impacto": [n.factor for n in nueva_i],
    }
    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="escalas_valoracion",
        descripcion=(
            "Se cambiaron las escalas de valoración. Probabilidad: "
            f"{antes['probabilidad']} → {despues['probabilidad']}. Impacto: "
            f"{antes['impacto']} → {despues['impacto']}. Se revaloraron "
            f"{resultado['riesgos_revisados']} riesgo(s)."
        ),
        antes=antes, despues=despues,
        ruta=str(request.url.path),
        origen_ip=request.client.host if request.client else None,
        confirmar=False,
    )
    db.commit()

    modo = svc.modo_escala(db)
    return {
        "mensaje": f"Escalas actualizadas. Se revaloraron {resultado['riesgos_revisados']} riesgo(s).",
        "score_maximo": metodologia.score_maximo(modo, nueva_p, nueva_i),
        "umbrales_vigentes": svc.umbrales(db),
        "recalculo": resultado,
    }
