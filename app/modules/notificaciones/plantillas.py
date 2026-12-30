"""
El texto de los avisos.

## Por qué existe este módulo

Cada regla de vigilancia traía su mensaje escrito en el código. Funcionaba, pero dejaba a la
entidad sin poder decir las cosas a su manera: el aviso de un plan vencido lo lee una jefatura,
y cómo esté redactado cambia si lo atiende o lo archiva. Tampoco se podía agregar la coletilla
que toda entidad supervisada acaba necesitando —a quién escribir, qué plazo aplica, la
referencia al procedimiento interno—.

## Cómo funciona

Cada regla puede tener un asunto y un cuerpo propios. Vacíos significan «usa el de fábrica».

El texto de fábrica **no se copia a la base al sembrar**. Si se copiara, una mejora en la
redacción no llegaría nunca a las instalaciones existentes: la base ya tendría su copia del
texto viejo y nadie sabría que quedó congelada. Vacío es vacío, y el de fábrica se resuelve en
cada envío.

## Las variables

Van entre llaves y son distintas en cada regla, porque un plan tiene fecha de compromiso y un
indicador tiene umbral. Escribir una que no existe **se rechaza al guardar**, no al enviar: un
error que aparece tres semanas después, en el correo de una jefatura, con `{responsble}` escrito
tal cual, es un error que ya costó.
"""
from __future__ import annotations

import re
from datetime import date

# Variables que ofrece cada disparador, con una descripción y un ejemplo.
#
# El ejemplo no es decorativo: es lo que la pantalla usa para mostrar la vista previa, y lo que
# permite ver cómo queda el mensaje sin esperar a que la condición se cumpla de verdad.
VARIABLES: dict[str, dict[str, tuple[str, str]]] = {
    "plan_por_vencer": {
        "codigo": ("Código del plan", "PA-014"),
        "accion": ("Qué se comprometió a hacer", "Reforzar la conciliación diaria de caja"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
        "fecha": ("Fecha de compromiso", "12/08/2026"),
        "dias": ("Días que faltan", "5"),
        "avance": ("Avance acumulado, en %", "65"),
    },
    "plan_vencido": {
        "codigo": ("Código del plan", "PA-009"),
        "accion": ("Qué se comprometió a hacer", "Actualizar el manual de caja"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
        "fecha": ("Fecha en que vencía", "28/07/2026"),
        "dias": ("Días de atraso", "13"),
        "avance": ("Avance acumulado, en %", "40"),
    },
    "proyecto_por_vencer": {
        "codigo": ("Código del proyecto", "PRY-004"),
        "accion": ("Nombre del proyecto", "Despliegue de MFA en consolas críticas"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
        "fecha": ("Fecha de fin prevista", "15/12/2026"),
        "dias": ("Días que faltan", "21"),
        "avance": ("Avance de la cartera, en %", "45"),
    },
    "proyecto_vencido": {
        "codigo": ("Código del proyecto", "PRY-004"),
        "accion": ("Nombre del proyecto", "Despliegue de MFA en consolas críticas"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
        "fecha": ("Fecha en que debía terminar", "15/12/2026"),
        "dias": ("Días de atraso", "18"),
        "avance": ("Avance de la cartera, en %", "45"),
    },
    "proyecto_sin_avance": {
        "codigo": ("Código del proyecto", "PRY-004"),
        "accion": ("Nombre del proyecto", "Despliegue de MFA en consolas críticas"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
        "fecha": ("Último reporte de avance de algún plan", "06/08/2026"),
        "dias": ("Días sin movimiento", "46"),
        "avance": ("Avance de la cartera, en %", "45"),
    },
    "permiso_por_vencer": {
        "persona": ("A quién se le concedió", "Beto Ríos"),
        "perfil": ("Perfil concedido", "Consulta de operaciones"),
        "aplicativo": ("Aplicativo", "Core financiero"),
        "fecha": ("Fecha en que vence", "14/08/2026"),
        "dias": ("Días que faltan", "4"),
        "responsable": ("Quién debe ejecutar el retiro", "Jefatura de TI"),
        "nota": ("Advertencia que el sistema agrega según el caso",
                 " El retiro está a cargo de Jefatura de TI."),
    },
    "permiso_vencido": {
        "persona": ("A quién se le concedió", "Beto Ríos"),
        "perfil": ("Perfil concedido", "Consulta de operaciones"),
        "aplicativo": ("Aplicativo", "Core financiero"),
        "fecha": ("Fecha en que venció", "01/08/2026"),
        "dias": ("Días de atraso", "9"),
        "responsable": ("Quién debe ejecutar el retiro", "Jefatura de TI"),
        "nota": ("Advertencia que el sistema agrega según el caso",
                 " El retiro está a cargo de Jefatura de TI."),
    },
    "kri_en_rojo": {
        "codigo": ("Código del indicador", "KRI-03"),
        "nombre": ("Nombre del indicador", "Descuadres de caja por mes"),
        "valor": ("Última medición", "7"),
        "unidad": ("Unidad de medida", "casos"),
        "periodo": ("Periodo medido", "Julio 2026"),
        "umbral": ("Umbral rojo", "6"),
        "tendencia": ("Tendencia frente a la medición anterior", "al alza"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
    },
    "kri_sin_medir": {
        "codigo": ("Código del indicador", "KRI-05"),
        "nombre": ("Nombre del indicador", "Rotación de personal de ventanilla"),
        "frecuencia": ("Cada cuánto debe medirse", "mensual"),
        "fecha": ("Fecha en que vencía la medición", "31/07/2026"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
    },
    "riesgo_reevaluacion_vencida": {
        "codigo": ("Código del riesgo", "R-007"),
        "nombre": ("Nombre del riesgo", "Error en el registro de operaciones"),
        "situacion": ("«atrasada» o «próxima», según el caso", "atrasada"),
        "fecha": ("Fecha prevista de reevaluación", "31/07/2026"),
        "criticidad": ("Criticidad residual vigente", "Alta"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
    },
    "riesgo_sin_controles": {
        "codigo": ("Código del riesgo", "R-012"),
        "nombre": ("Nombre del riesgo", "Fuga de información de clientes"),
        "criticidad": ("Criticidad inherente", "muy alta"),
        "score": ("Score inherente", "416"),
        "responsable": ("Nombre del responsable", "Jefatura de TI"),
    },
    "control_evaluacion_vencida": {
        "codigo": ("Código del control", "CT-031"),
        "nombre": ("Nombre del control", "Arqueo sorpresivo de caja"),
        "fecha": ("Fecha en que tocaba evaluarlo", "15/07/2026"),
        "solidez": ("Última solidez registrada", "62"),
        "efectividad": ("Efectividad correspondiente", "Moderada"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
    },
    "perdida_sobre_apetito": {
        "ejercicio": ("Ejercicio", "2026"),
        "situacion": ("«sobre el apetito» o «sobre la tolerancia»", "sobre el apetito"),
        "perdida": ("Pérdida acumulada", "S/ 148,300.00"),
        "consumo": ("Consumo del apetito, en %", "124"),
        "apetito": ("Apetito aprobado", "S/ 120,000.00"),
        "lectura": ("Lectura que el sistema agrega",
                    "Corresponde informarlo al Comité de Riesgos."),
    },
    "evento_sin_causa_raiz": {
        "codigo": ("Código del evento", "EV-018"),
        "titulo": ("Título del evento", "Descuadre en la agencia Miraflores"),
        "fecha": ("Fecha de descubrimiento", "03/07/2026"),
        "dias": ("Días abierto sin causa", "38"),
        "perdida": ("Pérdida neta", "S/ 1,200.00"),
        "responsable": ("Nombre del responsable", "Ana Torres"),
    },
}


# Variables que sirven en cualquier regla.
COMUNES: dict[str, tuple[str, str]] = {
    "entidad": ("Nombre de la entidad", "B89 Payments S.A.C."),
    "hoy": ("Fecha de hoy", "10/08/2026"),
    "regla": ("Nombre de la regla que disparó el aviso", "Plan de acción vencido"),
}

_LLAVE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class PlantillaInvalida(Exception):
    """La plantilla usa una variable que esa regla no ofrece."""

    def __init__(self, desconocidas: list[str], admitidas: list[str]) -> None:
        self.desconocidas = desconocidas
        self.admitidas = admitidas
        super().__init__(", ".join(desconocidas))


def variables_de(disparador: str) -> dict[str, tuple[str, str]]:
    """Las variables que admite una regla, propias y comunes."""
    return {**VARIABLES.get(disparador, {}), **COMUNES}


def validar(texto: str | None, disparador: str) -> None:
    """
    Comprueba que toda variable escrita exista. Se llama al GUARDAR, no al enviar.

    Es la diferencia entre que el administrador vea el error mientras redacta, y que aparezca
    tres semanas después en el correo de una jefatura con «{responsble}» escrito tal cual.
    """
    if not texto:
        return
    admitidas = variables_de(disparador)
    desconocidas = [v for v in _LLAVE.findall(texto) if v not in admitidas]
    if desconocidas:
        raise PlantillaInvalida(sorted(set(desconocidas)), sorted(admitidas))


def _entorno(datos: dict, entidad: str, regla: str) -> dict[str, str]:
    base = {
        "entidad": entidad,
        "hoy": date.today().strftime("%d/%m/%Y"),
        "regla": regla,
    }
    base.update({k: ("—" if v is None else str(v)) for k, v in datos.items()})
    return base


def rellenar(texto: str, datos: dict, entidad: str, regla: str) -> str:
    """
    Sustituye las variables. Una que falte se deja en blanco, no rompe el envío.

    Un aviso con un hueco llega y se entiende. Un aviso que no sale porque faltó un dato no
    llega a nadie, y el vencimiento pasa igual. Ante la duda, que salga.
    """
    entorno = _entorno(datos, entidad, regla)
    return _LLAVE.sub(lambda m: entorno.get(m.group(1), ""), texto)


def vista_previa(
    asunto: str | None, cuerpo: str | None, disparador: str, entidad: str, regla: str,
) -> dict[str, str]:
    """Cómo quedaría el aviso, con los ejemplos de cada variable."""
    ejemplos = {k: v[1] for k, v in variables_de(disparador).items()}
    return {
        "asunto": rellenar(asunto or "", ejemplos, entidad, regla),
        "cuerpo": rellenar(cuerpo or "", ejemplos, entidad, regla),
    }
