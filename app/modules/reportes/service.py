"""
Reportes y exportación.

Genera los libros de Excel que la entidad necesita presentar: la matriz de riesgos, el
inventario de controles, los planes de tratamiento, la base de eventos y los indicadores,
además de un consolidado con portada y resumen.

Dos criterios que conviene no perder:

*El resumen se construye con fórmulas, no con cifras calculadas en Python.* Si alguien
filtra o corrige una fila de la matriz, los conteos del resumen se actualizan solos. Un
resumen con números pegados miente en cuanto alguien toca el libro.

*Cada libro declara con qué calibración se generó.* La misma matriz produce criticidades
distintas según la escala y el factor de mitigación vigentes, así que un reporte sin esa
constancia no es reproducible ni defendible ante una revisión.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import fechas, metodologia
from app.core.exportacion import asegurar_texto, neutralizar_csv
from app.domain.models import (
    ActivoInformacion, Area, Control, EventoRiesgo, Kri, PlanAccion, Proceso, Proyecto, Riesgo, Seguimiento, Tarea,
)
from app.modules.catalogos import service as cfg
from app.modules.kri import service as kri_svc

# ─────────────────────────────────────────────────────────────────────────────
# Apariencia
# ─────────────────────────────────────────────────────────────────────────────

TIPOGRAFIA = "Arial"

TINTA = "14161A"
BRONCE = "A8832E"
GRIS_SUAVE = "F7F7F8"

RELLENO_CRITICIDAD = {
    "Bajo": "E8F2EC",
    "Moderado": "FBF1DC",
    "Alto": "FBEAE7",
    "Muy alto": "F6E2DF",
}

_borde = Side(style="thin", color="DCD9D3")
BORDE = Border(left=_borde, right=_borde, top=_borde, bottom=_borde)

MONEDA = '#,##0.00'
PORCENTAJE = '0.0%'
DECIMAL = '#,##0.00'
ENTERO = '#,##0'
FECHA = 'DD/MM/YYYY'


def _titulo_hoja(hoja: Worksheet, texto: str, subtitulo: str, columnas: int) -> int:
    """Escribe el membrete de la hoja y devuelve la fila donde va la cabecera."""
    hoja["A1"] = texto
    hoja["A1"].font = Font(name=TIPOGRAFIA, size=14, bold=True, color=TINTA)
    hoja["A2"] = subtitulo
    hoja["A2"].font = Font(name=TIPOGRAFIA, size=9, color="4A5058")
    hoja.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(2, columnas))
    hoja.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(2, columnas))
    return 4


def _cabecera(hoja: Worksheet, fila: int, columnas: list[dict]) -> None:
    for indice, columna in enumerate(columnas, start=1):
        celda = hoja.cell(row=fila, column=indice, value=columna["titulo"])
        celda.font = Font(name=TIPOGRAFIA, size=9, bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor=TINTA)
        celda.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        celda.border = BORDE
        hoja.column_dimensions[get_column_letter(indice)].width = columna.get("ancho", 18)
    hoja.row_dimensions[fila].height = 28
    hoja.freeze_panes = hoja.cell(row=fila + 1, column=1)


def _escribir_filas(
    hoja: Worksheet, primera_fila: int, columnas: list[dict], registros: list
) -> int:
    """Vuelca los registros y devuelve la última fila escrita."""
    fila = primera_fila
    for registro in registros:
        for indice, columna in enumerate(columnas, start=1):
            valor = columna["valor"](registro)
            celda = hoja.cell(row=fila, column=indice, value=valor)
            # Dato de usuario: si empieza por = + - @ se fuerza a texto para que Excel no lo
            # ejecute como fórmula (CWE-1236). Las fórmulas PROPIAS del resumen se escriben en
            # otra función y no pasan por aquí, así que siguen calculándose.
            asegurar_texto(celda)
            celda.font = Font(name=TIPOGRAFIA, size=9)
            celda.border = BORDE
            celda.alignment = Alignment(
                horizontal=columna.get("alineacion", "left"),
                vertical="top",
                wrap_text=columna.get("ajustar", False),
            )
            if columna.get("formato"):
                celda.number_format = columna["formato"]
            tono = columna.get("tono")
            if tono:
                nivel = tono(registro)
                if nivel in RELLENO_CRITICIDAD:
                    celda.fill = PatternFill("solid", fgColor=RELLENO_CRITICIDAD[nivel])
        fila += 1
    return fila - 1


def _hoja_de_datos(
    libro: Workbook, nombre: str, titulo: str, subtitulo: str,
    columnas: list[dict], registros: list,
) -> tuple[Worksheet, int, int]:
    """Crea una hoja tabular completa. Devuelve la hoja y el rango de datos."""
    hoja = libro.create_sheet(nombre)
    cabecera = _titulo_hoja(hoja, titulo, subtitulo, len(columnas))
    _cabecera(hoja, cabecera, columnas)
    ultima = _escribir_filas(hoja, cabecera + 1, columnas, registros)

    if registros:
        hoja.auto_filter.ref = (
            f"A{cabecera}:{get_column_letter(len(columnas))}{ultima}"
        )
    else:
        hoja.cell(row=cabecera + 1, column=1,
                  value="No hay registros que cumplan el criterio del reporte.")
        hoja.cell(row=cabecera + 1, column=1).font = Font(
            name=TIPOGRAFIA, size=9, italic=True, color="8D949C")
        ultima = cabecera
    return hoja, cabecera + 1, ultima


def _pie_de_calibracion(hoja: Worksheet, fila: int, calibracion: dict, columnas: int) -> None:
    """
    Deja constancia de la calibración con la que se generó el reporte.

    Es lo que permite explicar, meses después, por qué un riesgo figuraba como «Alto» en
    un reporte y como «Moderado» en otro: no cambió el riesgo, cambió la escala.
    """
    fila += 2
    modo = calibracion["escala_criticidad"]
    texto = (
        f"Generado el {fechas.ahora_local():%d/%m/%Y %H:%M} · "
        f"Escala de criticidad: {modo} (score máximo {calibracion['score_maximo']:g}) · "
        f"Umbrales Moderado>{calibracion['umbrales']['moderado']:g}, "
        f"Alto>{calibracion['umbrales']['alto']:g}, "
        f"Muy alto>{calibracion['umbrales']['muy_alto']:g} · "
        f"Factor de mitigación: {calibracion['factor_mitigacion']:g} · "
        f"Apetito {calibracion['apetito']:g} / tolerancia {calibracion['tolerancia']:g}"
    )
    celda = hoja.cell(row=fila, column=1, value=texto)
    celda.font = Font(name=TIPOGRAFIA, size=8, italic=True, color="8D949C")
    celda.alignment = Alignment(wrap_text=True, vertical="top")
    hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=max(2, columnas))
    hoja.row_dimensions[fila].height = 30


def _preparar(libro: Workbook) -> None:
    """Quita la hoja vacía inicial y pide a Excel recalcular al abrir."""
    if "Sheet" in libro.sheetnames:
        del libro["Sheet"]
    # openpyxl escribe las fórmulas sin valor almacenado; sin esto, Excel las mostraría
    # vacías hasta que alguien fuerce el recálculo.
    libro.calculation.fullCalcOnLoad = True


def _guardar(libro: Workbook) -> bytes:
    flujo = io.BytesIO()
    libro.save(flujo)
    flujo.seek(0)
    return flujo.read()


def _pct(valor: float | None) -> float | None:
    """Convierte 0–100 a fracción, que es como Excel espera un porcentaje."""
    return None if valor is None else round(valor / 100, 6)


# ─────────────────────────────────────────────────────────────────────────────
# Definición de las columnas de cada reporte
# ─────────────────────────────────────────────────────────────────────────────


def columnas_matriz() -> list[dict]:
    return [
        {"titulo": "Código", "ancho": 13, "valor": lambda r: r.codigo},
        {"titulo": "Tipo", "ancho": 7, "alineacion": "center", "valor": lambda r: r.tipo},
        {"titulo": "Riesgo", "ancho": 46, "ajustar": True, "valor": lambda r: r.nombre},
        {"titulo": "Causa", "ancho": 36, "ajustar": True, "valor": lambda r: r.causa},
        {"titulo": "Consecuencia", "ancho": 36, "ajustar": True, "valor": lambda r: r.consecuencia},
        {"titulo": "Factor de riesgo", "ancho": 20, "valor": lambda r: r.factor_ro},
        {"titulo": "Categoría de evento", "ancho": 30, "ajustar": True,
         "valor": lambda r: r.tipo_evento},
        {"titulo": "Dimensión", "ancho": 16, "valor": lambda r: r.dimension_si},
        {"titulo": "Proceso", "ancho": 26, "valor": lambda r: r.proceso.nombre if r.proceso else None},
        # El tramo concreto. Sin esta columna, un reporte de cuarenta riesgos del mismo proceso
        # no permite ver dónde se concentran, que es media lectura de la matriz.
        {"titulo": "Subproceso", "ancho": 26,
         "valor": lambda r: r.subproceso.nombre if r.subproceso else None},
        {"titulo": "Área", "ancho": 22, "valor": lambda r: r.area.nombre if r.area else None},
        {"titulo": "Responsable", "ancho": 24, "valor": lambda r: r.responsable},
        {"titulo": "Nivel P", "ancho": 8, "alineacion": "center", "formato": ENTERO,
         "valor": lambda r: r.nivel_probabilidad},
        {"titulo": "Nivel I", "ancho": 8, "alineacion": "center", "formato": ENTERO,
         "valor": lambda r: r.nivel_impacto},
        {"titulo": "Probabilidad", "ancho": 14,
         "valor": lambda r: metodologia.etiqueta_probabilidad(r.nivel_probabilidad)},
        {"titulo": "Impacto", "ancho": 14,
         "valor": lambda r: metodologia.etiqueta_impacto(r.nivel_impacto)},
        {"titulo": "Score inherente", "ancho": 14, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda r: r.score_inherente},
        {"titulo": "Criticidad inherente", "ancho": 18, "alineacion": "center",
         "valor": lambda r: r.criticidad_inherente,
         "tono": lambda r: r.criticidad_inherente},
        {"titulo": "Impacto S/", "ancho": 15, "alineacion": "right", "formato": MONEDA,
         "valor": lambda r: r.impacto_soles},
        # La memoria de cálculo viaja al lado de la cifra. Es lo primero que se pregunta en una
        # revisión —«¿de dónde sale este monto?»— y sin ella el reporte no la puede responder.
        {"titulo": "Cómo se calculó el impacto", "ancho": 50, "ajustar": True,
         "valor": lambda r: r.sustento_impacto},
        {"titulo": "Exposición inherente S/", "ancho": 20, "alineacion": "right",
         "formato": MONEDA, "valor": lambda r: r.exposicion_inherente},
        {"titulo": "Controles", "ancho": 10, "alineacion": "center", "formato": ENTERO,
         "valor": lambda r: len(r.controles)},
        {"titulo": "Solidez", "ancho": 10, "alineacion": "right", "formato": PORCENTAJE,
         "valor": lambda r: _pct(r.solidez_controles)},
        {"titulo": "Efectividad", "ancho": 13, "alineacion": "center",
         "valor": lambda r: r.efectividad},
        {"titulo": "Score residual", "ancho": 14, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda r: r.score_residual},
        {"titulo": "Criticidad residual", "ancho": 18, "alineacion": "center",
         "valor": lambda r: r.criticidad_residual,
         "tono": lambda r: r.criticidad_residual},
        {"titulo": "Exposición residual S/", "ancho": 20, "alineacion": "right",
         "formato": MONEDA, "valor": lambda r: r.exposicion_residual},
        {"titulo": "Valoración", "ancho": 18, "alineacion": "center",
         "valor": lambda r: r.valoracion},
        {"titulo": "Estrategia", "ancho": 14, "valor": lambda r: r.estrategia},
        {"titulo": "Estado", "ancho": 14, "valor": lambda r: r.estado},
        {"titulo": "Última evaluación", "ancho": 15, "alineacion": "center", "formato": FECHA,
         "valor": lambda r: r.fecha_ultima_evaluacion},
        {"titulo": "Próxima evaluación", "ancho": 15, "alineacion": "center", "formato": FECHA,
         "valor": lambda r: r.fecha_proxima_evaluacion},
        {"titulo": "Aprobado por", "ancho": 22, "valor": lambda r: r.aprobado_por},
        {"titulo": "Fecha de aprobación", "ancho": 15, "alineacion": "center", "formato": FECHA,
         "valor": lambda r: r.fecha_aprobacion},
    ]


def columnas_controles() -> list[dict]:
    return [
        {"titulo": "Código", "ancho": 15, "valor": lambda c: c.codigo},
        {"titulo": "Riesgo", "ancho": 13, "valor": lambda c: c.riesgo.codigo if c.riesgo else None},
        {"titulo": "Control", "ancho": 46, "ajustar": True, "valor": lambda c: c.nombre},
        {"titulo": "Descripción", "ancho": 40, "ajustar": True, "valor": lambda c: c.descripcion},
        {"titulo": "Tipo", "ancho": 13, "valor": lambda c: c.tipo},
        {"titulo": "Naturaleza", "ancho": 15, "valor": lambda c: c.naturaleza},
        {"titulo": "Frecuencia", "ancho": 13, "valor": lambda c: c.frecuencia},
        {"titulo": "Responsable", "ancho": 24, "valor": lambda c: c.responsable},
        {"titulo": "Evidencia esperada", "ancho": 34, "ajustar": True,
         "valor": lambda c: c.evidencia_esperada},
        # Las seis variables de diseño
        {"titulo": "Según su diseño", "ancho": 12, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.d_segun_diseno},
        {"titulo": "Oportunidad", "ancho": 12, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.d_oportunidad},
        {"titulo": "Periodicidad", "ancho": 12, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.d_periodicidad},
        {"titulo": "Asignación", "ancho": 12, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.d_asignacion},
        {"titulo": "Documentación", "ancho": 12, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.d_documentacion},
        {"titulo": "Constancia", "ancho": 12, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.d_constancia},
        {"titulo": "Nivel de diseño", "ancho": 14, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda c: c.nivel_diseno},
        # Las tres de ejecución
        {"titulo": "Materialización", "ancho": 13, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.e_materializacion},
        {"titulo": "Diseño y cobertura", "ancho": 14, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.e_diseno_cobertura},
        {"titulo": "Evidencia", "ancho": 12, "alineacion": "right", "formato": ENTERO,
         "valor": lambda c: c.e_evidencia},
        {"titulo": "Nivel de ejecución", "ancho": 14, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda c: c.nivel_ejecucion},
        {"titulo": "Solidez", "ancho": 11, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda c: c.solidez},
        {"titulo": "Efectividad", "ancho": 13, "alineacion": "center",
         "valor": lambda c: c.efectividad},
        {"titulo": "Evaluado por", "ancho": 22, "valor": lambda c: c.evaluado_por},
        {"titulo": "Última evaluación", "ancho": 15, "alineacion": "center", "formato": FECHA,
         "valor": lambda c: c.fecha_ultima_evaluacion},
        {"titulo": "Próxima evaluación", "ancho": 15, "alineacion": "center", "formato": FECHA,
         "valor": lambda c: c.fecha_proxima_evaluacion},
        {"titulo": "Vigente", "ancho": 9, "alineacion": "center",
         "valor": lambda c: "Sí" if c.activo else "No"},
    ]


def columnas_planes() -> list[dict]:
    return [
        {"titulo": "Código", "ancho": 12, "valor": lambda p: p.codigo},
        {"titulo": "Riesgo", "ancho": 13, "valor": lambda p: p.riesgo.codigo if p.riesgo else None},
        {"titulo": "Control que corrige", "ancho": 15,
         "valor": lambda p: p.control.codigo if p.control else "Crea un control nuevo"},
        {"titulo": "Acción", "ancho": 52, "ajustar": True, "valor": lambda p: p.accion},
        {"titulo": "Origen", "ancho": 24, "valor": lambda p: p.origen},
        {"titulo": "Prioridad", "ancho": 11, "alineacion": "center", "valor": lambda p: p.prioridad},
        {"titulo": "Responsable", "ancho": 24, "valor": lambda p: p.responsable},
        {"titulo": "Inicio", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda p: p.fecha_inicio},
        {"titulo": "Compromiso", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda p: p.fecha_compromiso},
        {"titulo": "Reprogramaciones", "ancho": 13, "alineacion": "center", "formato": ENTERO,
         "valor": lambda p: p.replanteos},
        {"titulo": "Compromiso original", "ancho": 14, "alineacion": "center", "formato": FECHA,
         # Se reconstruye desde la bitácora: es la fecha que tenía antes de la primera
         # reprogramación. Sin esto no se puede ver cuánto se corrió el compromiso.
         "valor": lambda p: next(
             (a.fecha_compromiso_anterior for a in sorted(p.avances, key=lambda x: x.id)
              if a.fecha_compromiso_anterior), p.fecha_compromiso)},
        {"titulo": "Avance", "ancho": 10, "alineacion": "right", "formato": PORCENTAJE,
         "valor": lambda p: _pct(p.avance)},
        {"titulo": "Estado", "ancho": 13, "alineacion": "center", "valor": lambda p: p.estado},
        {"titulo": "Cierre real", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda p: p.fecha_cierre_real},
        {"titulo": "Validado por", "ancho": 22, "valor": lambda p: p.validado_por},
        {"titulo": "Fecha de validación", "ancho": 14, "alineacion": "center", "formato": FECHA,
         "valor": lambda p: p.fecha_validacion},
        {"titulo": "Conclusión", "ancho": 44, "ajustar": True, "valor": lambda p: p.conclusion},
    ]


def columnas_eventos() -> list[dict]:
    return [
        {"titulo": "Código", "ancho": 12, "valor": lambda e: e.codigo},
        {"titulo": "Riesgo", "ancho": 13, "valor": lambda e: e.riesgo.codigo if e.riesgo else None},
        {"titulo": "Evento", "ancho": 48, "ajustar": True, "valor": lambda e: e.titulo},
        {"titulo": "Descripción", "ancho": 40, "ajustar": True, "valor": lambda e: e.descripcion},
        {"titulo": "Tipo", "ancho": 7, "alineacion": "center", "valor": lambda e: e.tipo},
        {"titulo": "Factor de riesgo", "ancho": 20, "valor": lambda e: e.factor_ro},
        {"titulo": "Categoría de evento", "ancho": 32, "ajustar": True,
         "valor": lambda e: e.tipo_evento},
        {"titulo": "Ocurrencia", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda e: e.fecha_ocurrencia},
        {"titulo": "Descubrimiento", "ancho": 13, "alineacion": "center", "formato": FECHA,
         "valor": lambda e: e.fecha_descubrimiento},
        {"titulo": "Contabilización", "ancho": 13, "alineacion": "center", "formato": FECHA,
         "valor": lambda e: e.fecha_contabilizacion},
        {"titulo": "Pérdida bruta S/", "ancho": 15, "alineacion": "right", "formato": MONEDA,
         "valor": lambda e: e.perdida_bruta},
        {"titulo": "Recuperación S/", "ancho": 15, "alineacion": "right", "formato": MONEDA,
         "valor": lambda e: e.recuperacion},
        {"titulo": "Pérdida neta S/", "ancho": 15, "alineacion": "right", "formato": MONEDA,
         "valor": lambda e: e.perdida_neta},
        {"titulo": "Pérdida evitada S/", "ancho": 16, "alineacion": "right", "formato": MONEDA,
         "valor": lambda e: e.perdida_potencial},
        {"titulo": "Severidad", "ancho": 12, "alineacion": "center", "valor": lambda e: e.severidad},
        {"titulo": "Causa raíz", "ancho": 44, "ajustar": True, "valor": lambda e: e.causa_raiz},
        {"titulo": "Lección aprendida", "ancho": 40, "ajustar": True,
         "valor": lambda e: e.leccion_aprendida},
        {"titulo": "Reportado a la SBS", "ancho": 14, "alineacion": "center",
         "valor": lambda e: "Sí" if e.reportado_sbs else "No"},
        {"titulo": "Estado", "ancho": 13, "alineacion": "center", "valor": lambda e: e.estado},
        {"titulo": "Cierre", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda e: e.fecha_cierre},
    ]


def columnas_indicadores() -> list[dict]:
    return [
        {"titulo": "Código", "ancho": 11, "valor": lambda k: k.codigo},
        {"titulo": "Riesgo", "ancho": 13, "valor": lambda k: k.riesgo.codigo if k.riesgo else None},
        {"titulo": "Indicador", "ancho": 46, "ajustar": True, "valor": lambda k: k.nombre},
        {"titulo": "Fórmula", "ancho": 36, "ajustar": True, "valor": lambda k: k.formula},
        {"titulo": "Fuente de datos", "ancho": 26, "valor": lambda k: k.fuente_datos},
        {"titulo": "Tipo", "ancho": 7, "alineacion": "center", "valor": lambda k: k.tipo},
        {"titulo": "Unidad", "ancho": 11, "valor": lambda k: k.unidad},
        {"titulo": "Sentido", "ancho": 13, "valor": lambda k: k.sentido},
        {"titulo": "Umbral verde", "ancho": 12, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda k: k.umbral_verde},
        {"titulo": "Umbral ámbar", "ancho": 12, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda k: k.umbral_ambar},
        {"titulo": "Umbral rojo", "ancho": 12, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda k: k.umbral_rojo},
        {"titulo": "Frecuencia", "ancho": 13, "valor": lambda k: k.frecuencia},
        {"titulo": "Valor vigente", "ancho": 13, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda k: (kri_svc.ultima_medicion(k).valor
                             if kri_svc.ultima_medicion(k) else None)},
        {"titulo": "Periodo", "ancho": 11, "alineacion": "center",
         "valor": lambda k: (kri_svc.ultima_medicion(k).periodo
                             if kri_svc.ultima_medicion(k) else None)},
        {"titulo": "Semáforo", "ancho": 12, "alineacion": "center",
         "valor": lambda k: kri_svc.estado_actual(k)},
        {"titulo": "Tendencia", "ancho": 13, "alineacion": "center",
         "valor": lambda k: kri_svc.tendencia(k)},
        {"titulo": "Mediciones", "ancho": 11, "alineacion": "center", "formato": ENTERO,
         "valor": lambda k: len(k.mediciones)},
        {"titulo": "Próxima medición", "ancho": 14, "alineacion": "center", "formato": FECHA,
         "valor": lambda k: kri_svc.proxima_medicion(k)},
        {"titulo": "Responsable", "ancho": 24, "valor": lambda k: k.responsable},
        {"titulo": "Vigente", "ancho": 9, "alineacion": "center",
         "valor": lambda k: "Sí" if k.activo else "No"},
    ]


def columnas_mediciones() -> list[dict]:
    return [
        {"titulo": "Indicador", "ancho": 11, "valor": lambda m: m[0]},
        {"titulo": "Nombre", "ancho": 42, "ajustar": True, "valor": lambda m: m[1]},
        {"titulo": "Periodo", "ancho": 11, "alineacion": "center", "valor": lambda m: m[2].periodo},
        {"titulo": "Fecha", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda m: m[2].fecha},
        {"titulo": "Valor", "ancho": 12, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda m: m[2].valor},
        {"titulo": "Unidad", "ancho": 11, "valor": lambda m: m[3]},
        {"titulo": "Semáforo", "ancho": 12, "alineacion": "center", "valor": lambda m: m[2].estado},
        {"titulo": "Comentario", "ancho": 46, "ajustar": True, "valor": lambda m: m[2].comentario},
        {"titulo": "Registrado por", "ancho": 22, "valor": lambda m: m[2].registrado_por},
    ]


def columnas_apetito() -> list[dict]:
    return [
        {"titulo": "Ejercicio", "ancho": 11, "alineacion": "center", "formato": ENTERO,
         "valor": lambda d: d.anio},
        {"titulo": "Base de cálculo", "ancho": 34, "valor": lambda d: d.base_calculo},
        {"titulo": "Monto base S/", "ancho": 18, "alineacion": "right", "formato": MONEDA,
         "valor": lambda d: d.monto_base},
        {"titulo": "Apetito %", "ancho": 11, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda d: d.apetito_pct},
        {"titulo": "Apetito S/", "ancho": 16, "alineacion": "right", "formato": MONEDA,
         "valor": lambda d: d.apetito_soles},
        {"titulo": "Tolerancia %", "ancho": 12, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda d: d.tolerancia_pct},
        {"titulo": "Tolerancia S/", "ancho": 16, "alineacion": "right", "formato": MONEDA,
         "valor": lambda d: d.tolerancia_soles},
        {"titulo": "Aprobado por", "ancho": 24, "valor": lambda d: d.aprobado_por},
        {"titulo": "Fecha de aprobación", "ancho": 15, "alineacion": "center", "formato": FECHA,
         "valor": lambda d: d.fecha_aprobacion},
        {"titulo": "Acta", "ancho": 20, "valor": lambda d: d.acta},
        {"titulo": "Observaciones", "ancho": 44, "ajustar": True,
         "valor": lambda d: d.observaciones},
    ]


def columnas_seguimiento() -> list[dict]:
    return [
        {"titulo": "Riesgo", "ancho": 13, "valor": lambda s: s.riesgo.codigo if s.riesgo else None},
        {"titulo": "Fecha", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda s: s.fecha},
        {"titulo": "Tipo de revisión", "ancho": 22, "valor": lambda s: s.tipo},
        {"titulo": "Hallazgo", "ancho": 50, "ajustar": True, "valor": lambda s: s.hallazgo},
        {"titulo": "Conclusión", "ancho": 44, "ajustar": True, "valor": lambda s: s.conclusion},
        {"titulo": "Score anterior", "ancho": 13, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda s: s.score_anterior},
        {"titulo": "Score nuevo", "ancho": 13, "alineacion": "right", "formato": DECIMAL,
         "valor": lambda s: s.score_nuevo},
        {"titulo": "Requiere acción", "ancho": 13, "alineacion": "center",
         "valor": lambda s: "Sí" if s.requiere_accion else "No"},
        {"titulo": "Registrado por", "ancho": 22, "valor": lambda s: s.registrado_por},
        {"titulo": "Próxima revisión", "ancho": 14, "alineacion": "center", "formato": FECHA,
         "valor": lambda s: s.proxima_revision},
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Consultas
# ─────────────────────────────────────────────────────────────────────────────


def _riesgos(db: Session, incluir_cerrados: bool = False) -> list[Riesgo]:
    consulta = select(Riesgo).where(Riesgo.activo == True)
    if not incluir_cerrados:
        consulta = consulta.where(Riesgo.estado != "Cerrado")
    return list(db.execute(consulta.order_by(Riesgo.codigo)).scalars().unique().all())


def _controles(db: Session) -> list[Control]:
    return list(db.execute(
        select(Control).order_by(Control.codigo)
    ).scalars().unique().all())


def _planes(db: Session) -> list[PlanAccion]:
    return list(db.execute(
        select(PlanAccion).order_by(PlanAccion.codigo)
    ).scalars().unique().all())


def _eventos(db: Session) -> list[EventoRiesgo]:
    return list(db.execute(
        select(EventoRiesgo).order_by(EventoRiesgo.codigo)
    ).scalars().unique().all())


def _indicadores(db: Session) -> list[Kri]:
    return list(db.execute(select(Kri).order_by(Kri.codigo)).scalars().unique().all())


def _mediciones(db: Session) -> list[tuple]:
    filas = []
    for kri in _indicadores(db):
        for medicion in sorted(kri.mediciones, key=lambda m: (m.fecha, m.id)):
            filas.append((kri.codigo, kri.nombre, medicion, kri.unidad))
    return filas


def _declaraciones_apetito(db: Session) -> list:
    from app.modules.apetito import service as apetito_svc

    return apetito_svc.historia(db)


def _seguimientos(db: Session) -> list[Seguimiento]:
    return list(db.execute(
        select(Seguimiento).order_by(Seguimiento.fecha.desc(), Seguimiento.id.desc())
    ).scalars().unique().all())


# ─────────────────────────────────────────────────────────────────────────────
# Reportes individuales
# ─────────────────────────────────────────────────────────────────────────────

# ═════════════════════════════════════════════════════════════════════════════
# Catálogos: áreas, procesos con sus subprocesos, activos de información
# ═════════════════════════════════════════════════════════════════════════════


def columnas_areas() -> list[dict]:
    return [
        {"titulo": "Código", "ancho": 12, "valor": lambda a: a.codigo},
        {"titulo": "Área", "ancho": 40, "ajustar": True, "valor": lambda a: a.nombre},
        {"titulo": "Responsable", "ancho": 28, "valor": lambda a: a.responsable},
        {"titulo": "Procesos", "ancho": 10, "alineacion": "center",
         "valor": lambda a: len([p for p in a.procesos if p.activo])},
        {"titulo": "Estado", "ancho": 12, "alineacion": "center",
         "valor": lambda a: "Activa" if a.activo else "Dada de baja"},
    ]


def columnas_procesos() -> list[dict]:
    """
    Una fila por SUBPROCESO, con los datos de su proceso repetidos a la izquierda.

    Es lo que hace que el reporte sirva para trabajar: en una hoja de cálculo se filtra por
    responsable, se ordena por criticidad y se cuenta por área. Un reporte con una fila por
    proceso y los subprocesos amontonados en una celda se ve bien y no se puede usar.

    Un proceso sin subprocesos aparece igual, con las columnas del tramo vacías: si no
    apareciera, el inventario estaría incompleto justo donde falta trabajo por hacer.
    """
    return [
        {"titulo": "Proceso", "ancho": 12, "valor": lambda f: f["proceso"].codigo},
        {"titulo": "Nombre del proceso", "ancho": 38, "ajustar": True,
         "valor": lambda f: f["proceso"].nombre},
        {"titulo": "Tipo", "ancho": 13, "valor": lambda f: f["proceso"].tipo},
        {"titulo": "Área", "ancho": 24,
         "valor": lambda f: f["proceso"].area.nombre if f["proceso"].area else None},
        {"titulo": "Responsable del proceso", "ancho": 26,
         "valor": lambda f: f["proceso"].responsable_nombre},
        {"titulo": "Correo", "ancho": 28,
         "valor": lambda f: f["proceso"].responsable_correo},
        {"titulo": "Criticidad del proceso", "ancho": 16, "alineacion": "center",
         "valor": lambda f: f["proceso"].criticidad},
        {"titulo": "Subproceso", "ancho": 14,
         "valor": lambda f: f["sub"].codigo if f["sub"] else None},
        {"titulo": "Nombre del subproceso", "ancho": 40, "ajustar": True,
         "valor": lambda f: f["sub"].nombre if f["sub"] else None},
        {"titulo": "Criticidad", "ancho": 12, "alineacion": "center",
         "valor": lambda f: f["sub"].criticidad if f["sub"] else None},
        {"titulo": "Responsable del subproceso", "ancho": 28,
         "valor": lambda f: f["sub"].responsable_nombre if f["sub"] else None},
        {"titulo": "Correo del subproceso", "ancho": 28,
         "valor": lambda f: f["sub"].responsable_correo if f["sub"] else None},
        {"titulo": "Responsable propio", "ancho": 16, "alineacion": "center",
         "valor": lambda f: ("Sí" if f["sub"].responsable_propio else "Hereda del proceso")
                            if f["sub"] else None},
    ]


def columnas_activos() -> list[dict]:
    return [
        {"titulo": "Código", "ancho": 12, "valor": lambda a: a.codigo},
        {"titulo": "Activo de información", "ancho": 40, "ajustar": True,
         "valor": lambda a: a.nombre},
        {"titulo": "Tipo", "ancho": 18, "valor": lambda a: a.tipo},
        {"titulo": "Proceso", "ancho": 30,
         "valor": lambda a: a.proceso.nombre if a.proceso else None},
        {"titulo": "Propietario", "ancho": 26, "valor": lambda a: a.propietario},
        {"titulo": "Custodio", "ancho": 26, "valor": lambda a: a.custodio},
        {"titulo": "Confidencialidad", "ancho": 16, "alineacion": "center",
         "valor": lambda a: a.confidencialidad},
        {"titulo": "Integridad", "ancho": 12, "alineacion": "center",
         "valor": lambda a: a.integridad},
        {"titulo": "Disponibilidad", "ancho": 14, "alineacion": "center",
         "valor": lambda a: a.disponibilidad},
        # La criticidad del activo es el MÁXIMO de sus tres dimensiones, no su promedio: un
        # activo intachable en dos y catastrófico en la tercera es un activo catastrófico.
        {"titulo": "Criticidad", "ancho": 14, "alineacion": "center",
         "valor": lambda a: a.criticidad},
        {"titulo": "Clasificación", "ancho": 16, "alineacion": "center",
         "valor": lambda a: a.clasificacion},
        {"titulo": "RTO (horas)", "ancho": 12, "alineacion": "right",
         "valor": lambda a: a.rto_horas},
        {"titulo": "RPO (horas)", "ancho": 12, "alineacion": "right",
         "valor": lambda a: a.rpo_horas},
        {"titulo": "Estado", "ancho": 12, "alineacion": "center",
         "valor": lambda a: "Activo" if a.activo else "Dado de baja"},
    ]


def _areas(db: Session) -> list:

    return list(db.execute(select(Area).order_by(Area.codigo)).scalars().unique().all())


def _procesos_con_subprocesos(db: Session) -> list[dict]:
    """Aplana el árbol a filas: una por subproceso, y una suelta por proceso sin tramos."""

    filas: list[dict] = []
    procesos = db.execute(select(Proceso).order_by(Proceso.codigo)).scalars().unique().all()
    for proceso in procesos:
        vivos = sorted(
            (s for s in proceso.subprocesos if s.activo), key=lambda s: s.codigo
        )
        if vivos:
            filas.extend({"proceso": proceso, "sub": s} for s in vivos)
        else:
            filas.append({"proceso": proceso, "sub": None})
    return filas


def _activos(db: Session) -> list:

    return list(db.execute(
        select(ActivoInformacion).order_by(ActivoInformacion.codigo)
    ).scalars().unique().all())


def columnas_proyectos() -> list[dict]:
    return [
        {"titulo": "Código", "ancho": 12, "valor": lambda y: y.codigo},
        {"titulo": "Proyecto", "ancho": 46, "ajustar": True, "valor": lambda y: y.nombre},
        {"titulo": "Objetivo", "ancho": 46, "ajustar": True, "valor": lambda y: y.objetivo},
        {"titulo": "Estado", "ancho": 14, "alineacion": "center", "valor": lambda y: y.estado},
        {"titulo": "Prioridad", "ancho": 11, "alineacion": "center",
         "valor": lambda y: y.prioridad},
        {"titulo": "Responsable", "ancho": 24, "valor": lambda y: y.responsable_nombre},
        {"titulo": "Patrocinador", "ancho": 24, "valor": lambda y: y.patrocinador_nombre},
        {"titulo": "Inicio", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda y: y.fecha_inicio},
        {"titulo": "Fin previsto", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda y: y.fecha_fin_prevista},
        {"titulo": "Cierre real", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda y: y.fecha_cierre_real},
        # Las dos cifras, nunca una sola. El avance general incluye las tareas internas; el de
        # compromisos, sólo los planes. Un proyecto al 80 % general con sus compromisos al 20 %
        # es lo que el Comité tiene que poder ver, y promediarlos lo escondería.
        {"titulo": "Avance general", "ancho": 12, "alineacion": "right",
         "formato": PORCENTAJE, "valor": lambda y: _pct(y.avance)},
        {"titulo": "Avance de compromisos", "ancho": 14, "alineacion": "right",
         "formato": PORCENTAJE, "valor": lambda y: _pct(y.avance_compromisos or 0)},
        {"titulo": "Planes en cartera", "ancho": 11, "alineacion": "center",
         "formato": ENTERO, "valor": lambda y: len(y.planes)},
        {"titulo": "Planes vencidos", "ancho": 11, "alineacion": "center",
         "formato": ENTERO, "valor": lambda y: y.planes_vencidos},
        {"titulo": "Tareas hechas", "ancho": 12, "alineacion": "center",
         "valor": lambda y: "%d de %d" % y.tareas_hechas},
        {"titulo": "Riesgos que trata", "ancho": 26,
         "valor": lambda y: ", ".join(r.codigo for r in y.riesgos) or None},
        {"titulo": "Presupuesto", "ancho": 14, "alineacion": "right", "formato": MONEDA,
         "valor": lambda y: y.presupuesto if y.tiene_presupuesto else None},
        {"titulo": "Reaperturas", "ancho": 10, "alineacion": "center", "formato": ENTERO,
         "valor": lambda y: y.reaperturas},
        {"titulo": "Motivo de cierre o cancelación", "ancho": 46, "ajustar": True,
         "valor": lambda y: y.conclusion},
    ]


def columnas_tareas() -> list[dict]:
    return [
        {"titulo": "Pertenece a", "ancho": 14,
         "valor": lambda t: t.plan.codigo if t.plan else (
             t.proyecto.codigo if t.proyecto else None)},
        {"titulo": "Tipo de padre", "ancho": 14, "alineacion": "center",
         "valor": lambda t: "Plan de acción" if t.plan else "Proyecto"},
        {"titulo": "Proyecto", "ancho": 14,
         # La tarea de un plan pertenece al proyecto a través de él: sin esta columna no se
         # puede agrupar la ejecución de una iniciativa en una tabla dinámica.
         "valor": lambda t: (
             t.plan.proyecto.codigo if t.plan and t.plan.proyecto
             else (t.proyecto.codigo if t.proyecto else None))},
        {"titulo": "Tarea", "ancho": 52, "ajustar": True, "valor": lambda t: t.titulo},
        {"titulo": "Detalle", "ancho": 40, "ajustar": True, "valor": lambda t: t.descripcion},
        {"titulo": "Responsable", "ancho": 24, "valor": lambda t: t.responsable_nombre},
        {"titulo": "Fecha límite", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda t: t.fecha_limite},
        {"titulo": "Estado", "ancho": 12, "alineacion": "center", "valor": lambda t: t.estado},
        {"titulo": "Hecha el", "ancho": 12, "alineacion": "center", "formato": FECHA,
         "valor": lambda t: t.fecha_hecha},
        {"titulo": "Vencida", "ancho": 9, "alineacion": "center",
         "valor": lambda t: "Sí" if t.vencida else "No"},
        {"titulo": "Exige evidencia", "ancho": 12, "alineacion": "center",
         "valor": lambda t: "Sí" if t.requiere_evidencia else "No"},
    ]


def _proyectos(db: Session) -> list:
    return list(db.execute(select(Proyecto).order_by(Proyecto.codigo)).scalars().unique().all())


def _tareas(db: Session) -> list:
    return list(db.execute(select(Tarea).order_by(Tarea.id)).scalars().unique().all())


REPORTES: dict[str, dict] = {
    "areas": {
        "titulo": "Áreas de la entidad",
        "hoja": "Áreas",
        "subtitulo": "Estructura organizacional, con su responsable y cuántos procesos tiene",
        "columnas": columnas_areas,
        "datos": _areas,
    },
    "procesos": {
        "titulo": "Procesos y subprocesos",
        "hoja": "Procesos",
        "subtitulo": "Mapa de procesos con sus tramos, criticidad y responsables",
        "columnas": columnas_procesos,
        "datos": _procesos_con_subprocesos,
    },
    "activos": {
        "titulo": "Inventario de activos de información",
        "hoja": "Activos",
        "subtitulo": "Activos con su clasificación de confidencialidad, integridad y "
                     "disponibilidad",
        "columnas": columnas_activos,
        "datos": _activos,
    },
    "matriz": {
        "titulo": "Matriz de riesgos",
        "hoja": "Matriz",
        "subtitulo": "Riesgos vigentes con su valoración inherente, controles y residual",
        "columnas": columnas_matriz,
        "datos": _riesgos,
    },
    "controles": {
        "titulo": "Inventario de controles",
        "hoja": "Controles",
        "subtitulo": "Evaluación de diseño y ejecución, variable por variable",
        "columnas": columnas_controles,
        "datos": _controles,
    },
    "planes": {
        "titulo": "Planes de acción",
        "hoja": "Planes",
        "subtitulo": "Tratamiento comprometido, avance y cierre",
        "columnas": columnas_planes,
        "datos": _planes,
    },
    "proyectos": {
        "titulo": "Cartera de proyectos",
        "hoja": "Proyectos",
        "subtitulo": "Iniciativas con su avance, su cartera de planes y los riesgos que tratan",
        "columnas": columnas_proyectos,
        "datos": _proyectos,
    },
    "tareas": {
        "titulo": "Tareas de planes y proyectos",
        "hoja": "Tareas",
        "subtitulo": "Unidades de ejecución, con su responsable, su plazo y si exigen respaldo",
        "columnas": columnas_tareas,
        "datos": _tareas,
    },
    "eventos": {
        "titulo": "Base de eventos de pérdida",
        "hoja": "Eventos",
        "subtitulo": "Eventos materializados, pérdida neta y causa raíz",
        "columnas": columnas_eventos,
        "datos": _eventos,
    },
    "indicadores": {
        "titulo": "Indicadores clave de riesgo",
        "hoja": "Indicadores",
        "subtitulo": "Umbrales, semáforo vigente y tendencia",
        "columnas": columnas_indicadores,
        "datos": _indicadores,
    },
    "mediciones": {
        "titulo": "Mediciones de indicadores",
        "hoja": "Mediciones",
        "subtitulo": "Serie histórica completa, periodo por periodo",
        "columnas": columnas_mediciones,
        "datos": _mediciones,
    },
    "apetito": {
        "titulo": "Apetito de pérdida por ejercicio",
        "hoja": "Apetito",
        "subtitulo": "Declaraciones aprobadas por el Comité, con su base y sus límites",
        "columnas": columnas_apetito,
        "datos": _declaraciones_apetito,
    },
    "seguimiento": {
        "titulo": "Revisiones de seguimiento",
        "hoja": "Seguimiento",
        "subtitulo": "Constancia del monitoreo periódico de cada riesgo",
        "columnas": columnas_seguimiento,
        "datos": _seguimientos,
    },
}


def generar_excel(db: Session, nombre: str) -> bytes:
    """Genera el libro de un reporte individual."""
    definicion = REPORTES[nombre]
    calibracion = cfg.calibracion(db)
    entidad = cfg.leer(db, "entidad", "la entidad")

    libro = Workbook()
    _preparar(libro)
    columnas = definicion["columnas"]()
    registros = definicion["datos"](db)

    hoja, _, ultima = _hoja_de_datos(
        libro, definicion["hoja"], definicion["titulo"],
        f"{entidad} · {definicion['subtitulo']}", columnas, registros,
    )
    _pie_de_calibracion(hoja, ultima, calibracion, len(columnas))
    return _guardar(libro)


def generar_csv(db: Session, nombre: str) -> str:
    """Misma información en texto separado por comas, para cargar en otra herramienta."""
    definicion = REPORTES[nombre]
    columnas = definicion["columnas"]()
    registros = definicion["datos"](db)

    salida = io.StringIO()
    escritor = csv.writer(salida, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    escritor.writerow([c["titulo"] for c in columnas])
    for registro in registros:
        fila = []
        for columna in columnas:
            valor = columna["valor"](registro)
            if isinstance(valor, (date, datetime)):
                valor = valor.strftime("%d/%m/%Y")
            elif columna.get("formato") == PORCENTAJE and valor is not None:
                valor = round(valor * 100, 2)
            fila.append("" if valor is None else neutralizar_csv(valor))
        escritor.writerow(fila)
    return salida.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# Consolidado
# ─────────────────────────────────────────────────────────────────────────────


def _hoja_portada(libro: Workbook, db: Session, calibracion: dict, conteos: dict) -> None:
    from app.modules.apetito import service as apetito_svc

    apetito = apetito_svc.consumo(db)
    hoja = libro.create_sheet("Portada")
    hoja.column_dimensions["A"].width = 34
    hoja.column_dimensions["B"].width = 62

    hoja["A1"] = cfg.leer(db, "entidad", "la entidad")
    hoja["A1"].font = Font(name=TIPOGRAFIA, size=20, bold=True, color=TINTA)
    hoja["A2"] = "Sistema de Gestión de Riesgos — reporte consolidado"
    hoja["A2"].font = Font(name=TIPOGRAFIA, size=12, color=BRONCE)
    hoja["A3"] = cfg.leer(db, "metodologia", metodologia.resumen()["metodologia"])
    hoja["A3"].font = Font(name=TIPOGRAFIA, size=9, color="4A5058")
    for celda in ("A1", "A2", "A3"):
        hoja.merge_cells(f"{celda}:B{celda[1:]}")

    filas = [
        ("Fecha de emisión", f"{fechas.ahora_local():%d/%m/%Y %H:%M}"),
        ("", ""),
        ("CONTENIDO DEL LIBRO", ""),
        ("Resumen", "Cifras del perfil de riesgo, calculadas con fórmulas sobre la hoja Matriz"),
        ("Matriz", f"{conteos['riesgos']} riesgo(s) vigentes con su valoración completa"),
        ("Controles", f"{conteos['controles']} control(es) con las nueve variables de evaluación"),
        ("Planes", f"{conteos['planes']} plan(es) de tratamiento"),
        ("Eventos", f"{conteos['eventos']} evento(s) de pérdida registrados"),
        ("Indicadores", f"{conteos['indicadores']} indicador(es) con su semáforo vigente"),
        ("Mediciones", f"{conteos['mediciones']} medición(es) de la serie histórica"),
        ("Seguimiento", f"{conteos['seguimientos']} revisión(es) de monitoreo"),
        ("Apetito", f"{conteos['apetito']} ejercicio(s) con apetito de pérdida declarado"),
        ("Metodologia", "Escalas, pesos, umbrales y fórmulas aplicadas"),
        ("", ""),
        ("CALIBRACIÓN VIGENTE", ""),
        ("Escala de criticidad", f"{calibracion['escala_criticidad']} "
                                 f"(score máximo {calibracion['score_maximo']:g})"),
        ("Umbral Moderado", f"score > {calibracion['umbrales']['moderado']:g}"),
        ("Umbral Alto", f"score > {calibracion['umbrales']['alto']:g}"),
        ("Umbral Muy alto", f"score > {calibracion['umbrales']['muy_alto']:g}"),
        ("Factor de mitigación", f"{calibracion['factor_mitigacion']:g} — un control con solidez "
                                 f"100 % reduce la probabilidad en "
                                 f"{calibracion['factor_mitigacion'] * 100:g} %"),
        ("Apetito por score", f"score {calibracion['apetito']:g} — clasifica cada riesgo"),
        ("Tolerancia por score", f"score {calibracion['tolerancia']:g}"),
        ("", ""),
        ("APETITO DE PÉRDIDA DEL EJERCICIO", ""),
        *(
            [
                ("Ejercicio", str(apetito["anio"])),
                ("Base de cálculo", f"{apetito['base_calculo']}: "
                                    f"S/ {apetito['monto_base']:,.2f}"),
                ("Apetito", f"{apetito['apetito_pct']:g} % = "
                            f"S/ {apetito['apetito_soles']:,.2f}"),
                ("Tolerancia", f"{apetito['tolerancia_pct']:g} % = "
                               f"S/ {apetito['tolerancia_soles']:,.2f}"),
                ("Pérdida acumulada", f"S/ {apetito['perdida_acumulada']:,.2f} "
                                      f"({apetito['consumo_del_apetito_pct']:g} % del apetito)"),
                ("Situación", f"{apetito['estado']}. {apetito['lectura']}"),
                ("Aprobado por", f"{apetito['aprobado_por'] or 'sin registrar'}"
                                 + (f" · acta {apetito['acta']}" if apetito.get("acta") else "")),
            ]
            if apetito.get("declarado")
            else [("Situación", apetito.get("advertencia", "Sin declarar."))]
        ),
        ("", ""),
        ("ADVERTENCIA", "Las cifras del Resumen son fórmulas sobre la hoja Matriz: si se "
                        "modifica o filtra una fila, se recalculan. La calibración indicada "
                        "arriba es la que estaba vigente al emitir el reporte; cambiarla altera "
                        "la criticidad de toda la matriz."),
    ]

    fila = 5
    for etiqueta, valor in filas:
        celda_etiqueta = hoja.cell(row=fila, column=1, value=etiqueta)
        celda_valor = hoja.cell(row=fila, column=2, value=valor)
        es_seccion = etiqueta.isupper() and etiqueta and not valor
        celda_etiqueta.font = Font(
            name=TIPOGRAFIA, size=9,
            bold=bool(es_seccion or etiqueta == "ADVERTENCIA"),
            color=BRONCE if es_seccion else TINTA,
        )
        celda_valor.font = Font(name=TIPOGRAFIA, size=9, color="4A5058")
        celda_valor.alignment = Alignment(wrap_text=True, vertical="top")
        if etiqueta == "ADVERTENCIA":
            hoja.row_dimensions[fila].height = 46
        fila += 1


def _hoja_resumen(libro: Workbook, db: Session, primera: int, ultima: int,
                  calibracion: dict) -> None:
    """
    Resumen construido con fórmulas sobre la hoja Matriz.

    Se usan COUNTIF y SUMIF y no cifras calculadas en Python, para que el libro siga
    diciendo la verdad si alguien corrige una fila de la matriz. Las columnas citadas son
    las de `columnas_matriz()`: Q criticidad inherente, X criticidad residual, Z valoración,
    S exposición inherente, Y exposición residual, B tipo, V efectividad.
    """
    hoja = libro.create_sheet("Resumen", 1)
    hoja.column_dimensions["A"].width = 32
    hoja.column_dimensions["B"].width = 16
    hoja.column_dimensions["C"].width = 20
    hoja.column_dimensions["D"].width = 52

    hoja["A1"] = "Resumen del perfil de riesgo"
    hoja["A1"].font = Font(name=TIPOGRAFIA, size=14, bold=True, color=TINTA)
    hoja["A2"] = ("Todas las cifras son fórmulas sobre la hoja Matriz: se recalculan si "
                  "cambia una fila.")
    hoja["A2"].font = Font(name=TIPOGRAFIA, size=9, italic=True, color="4A5058")
    hoja.merge_cells("A1:D1")
    hoja.merge_cells("A2:D2")

    def rango(col: str) -> str:
        return f"Matriz!${col}${primera}:${col}${ultima}"

    bloques: list[tuple[str, list[tuple[str, str, str]]]] = [
        ("CRITICIDAD INHERENTE", [
            (nivel, f'=COUNTIF({rango("Q")},"{nivel}")', "Riesgos en ese nivel antes de controles")
            for nivel in ("Bajo", "Moderado", "Alto", "Muy alto")
        ]),
        ("CRITICIDAD RESIDUAL", [
            (nivel, f'=COUNTIF({rango("X")},"{nivel}")', "Riesgos en ese nivel después de controles")
            for nivel in ("Bajo", "Moderado", "Alto", "Muy alto")
        ] + [("Sin evaluar", f'=COUNTIF({rango("X")},"Sin evaluar")',
              "Sin controles evaluados: no se puede calcular el residual")]),
        ("VALORACIÓN FRENTE AL APETITO", [
            ("Aceptable", f'=COUNTIF({rango("Z")},"Aceptable")',
             f'Score residual hasta el apetito ({calibracion["apetito"]:g})'),
            ("Sujeto a monitoreo", f'=COUNTIF({rango("Z")},"Sujeto a monitoreo")',
             "Entre el apetito y la tolerancia"),
            ("Inaceptable", f'=COUNTIF({rango("Z")},"Inaceptable")',
             f'Por encima de la tolerancia ({calibracion["tolerancia"]:g}): exige tratamiento'),
        ]),
        # Una fila por categoría de la política de la entidad, no la terna fija de antes:
        # si el Directorio aprueba una categoría nueva, aparece en el resumen sin tocar código.
        ("POR CATEGORÍA DE RIESGO", [
            (f"{t.nombre} ({t.codigo})", f'=COUNTIF({rango("B")},"{t.codigo}")', "")
            for t in cfg.tipos_riesgo(db)
        ]),
        ("EFECTIVIDAD DE LOS CONTROLES", [
            ("Fuerte", f'=COUNTIF({rango("V")},"Fuerte")', "Solidez del conjunto por encima de 95 %"),
            ("Moderado", f'=COUNTIF({rango("V")},"Moderado")', "Solidez por encima de 50 %"),
            ("Débil", f'=COUNTIF({rango("V")},"Débil")', "Solidez hasta 50 %"),
            ("Sin evaluar", f'=COUNTIF({rango("V")},"Sin evaluar")', ""),
        ]),
        ("EXPOSICIÓN ECONÓMICA", [
            ("Total de riesgos", f'=COUNTA({rango("A")})', ""),
            ("Exposición inherente S/", f'=SUM({rango("S")})',
             "Suma de impacto estimado por factor de probabilidad"),
            ("Exposición residual S/", f'=SUM({rango("Y")})',
             "La misma exposición después del efecto de los controles"),
            ("Reducción lograda S/", "=B{fila_menos_1}-B{fila}",
             "Diferencia entre la exposición inherente y la residual"),
        ]),
    ]

    fila = 4
    for titulo, lineas in bloques:
        celda = hoja.cell(row=fila, column=1, value=titulo)
        celda.font = Font(name=TIPOGRAFIA, size=9, bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor=TINTA)
        hoja.cell(row=fila, column=2).fill = PatternFill("solid", fgColor=TINTA)
        hoja.cell(row=fila, column=3).fill = PatternFill("solid", fgColor=TINTA)
        hoja.cell(row=fila, column=4).fill = PatternFill("solid", fgColor=TINTA)
        fila += 1

        for etiqueta, formula, nota in lineas:
            hoja.cell(row=fila, column=1, value=etiqueta).font = Font(name=TIPOGRAFIA, size=9)
            # La reducción lograda se refiere a las dos filas anteriores del propio resumen
            if "{fila" in formula:
                formula = formula.format(fila=fila - 1, fila_menos_1=fila - 2)
            celda_valor = hoja.cell(row=fila, column=2, value=formula)
            celda_valor.font = Font(name=TIPOGRAFIA, size=9, bold=True)
            celda_valor.alignment = Alignment(horizontal="right")
            celda_valor.number_format = (
                MONEDA if "S/" in etiqueta else ENTERO
            )
            if nota:
                nota_celda = hoja.cell(row=fila, column=4, value=nota)
                nota_celda.font = Font(name=TIPOGRAFIA, size=8, color="8D949C")
                nota_celda.alignment = Alignment(wrap_text=True, vertical="top")
            fila += 1
        fila += 1

    hoja.cell(row=fila, column=1, value=(
        f"Calibración aplicada: escala {calibracion['escala_criticidad']}, "
        f"factor de mitigación {calibracion['factor_mitigacion']:g}, "
        f"umbrales {calibracion['umbrales']['moderado']:g}/"
        f"{calibracion['umbrales']['alto']:g}/{calibracion['umbrales']['muy_alto']:g}."
    )).font = Font(name=TIPOGRAFIA, size=8, italic=True, color="8D949C")
    hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=4)


def _hoja_metodologia(libro: Workbook, db: Session, calibracion: dict) -> None:
    hoja = libro.create_sheet("Metodologia")
    resumen = metodologia.resumen()
    for letra, ancho in (("A", 26), ("B", 16), ("C", 12), ("D", 56)):
        hoja.column_dimensions[letra].width = ancho

    hoja["A1"] = "Metodología aplicada"
    hoja["A1"].font = Font(name=TIPOGRAFIA, size=14, bold=True, color=TINTA)
    hoja["A2"] = resumen["metodologia"]
    hoja["A2"].font = Font(name=TIPOGRAFIA, size=9, color="4A5058")

    fila = 4

    def seccion(titulo: str) -> None:
        nonlocal fila
        for columna in range(1, 5):
            celda = hoja.cell(row=fila, column=columna,
                              value=titulo if columna == 1 else None)
            celda.fill = PatternFill("solid", fgColor=TINTA)
            celda.font = Font(name=TIPOGRAFIA, size=9, bold=True, color="FFFFFF")
        fila += 1

    def linea(*valores) -> None:
        nonlocal fila
        for columna, valor in enumerate(valores, start=1):
            celda = hoja.cell(row=fila, column=columna, value=valor)
            celda.font = Font(name=TIPOGRAFIA, size=9)
            celda.alignment = Alignment(wrap_text=columna == 4, vertical="top")
        fila += 1

    seccion("ESCALA DE PROBABILIDAD")
    linea("Nivel", "Etiqueta", "Factor", "Criterio")
    for nivel in resumen["escala_probabilidad"]:
        linea(nivel["nivel"], nivel["etiqueta"], nivel["factor"], nivel["criterio"])
    fila += 1

    seccion("ESCALA DE IMPACTO")
    linea("Nivel", "Etiqueta", "Factor", "Criterio")
    for nivel in resumen["escala_impacto"]:
        linea(nivel["nivel"], nivel["etiqueta"], nivel["factor"], nivel["criterio"])
    fila += 1

    seccion("PESOS DE EVALUACIÓN DEL CONTROL")
    linea("Bloque", "Variable", "Peso", "")
    for variable, peso in metodologia.PESOS_DISENO.items():
        linea("Diseño", variable.replace("_", " "), f"{peso * 100:g} %", "")
    for variable, peso in metodologia.PESOS_EJECUCION.items():
        linea("Ejecución", variable.replace("_", " "), f"{peso * 100:g} %", "")
    fila += 1

    seccion("FÓRMULAS")
    for clave, formula in resumen["formulas"].items():
        linea(clave.replace("_", " "), "", "", formula)
    fila += 1

    seccion("CALIBRACIÓN VIGENTE")
    linea("Escala de criticidad", calibracion["escala_criticidad"], "",
          "Determina si el score usa los factores del la escala configurada o los niveles 1 a 5.")
    linea("Score máximo posible", calibracion["score_maximo"], "", "")
    linea("Umbral Moderado", calibracion["umbrales"]["moderado"], "", "Score por encima → Moderado")
    linea("Umbral Alto", calibracion["umbrales"]["alto"], "", "Score por encima → Alto")
    linea("Umbral Muy alto", calibracion["umbrales"]["muy_alto"], "", "Score por encima → Muy alto")
    linea("Factor de mitigación", calibracion["factor_mitigacion"], "",
          "Proporción de la probabilidad que un control perfecto puede eliminar.")
    linea("Apetito", calibracion["apetito"], "", "Hasta este score el riesgo se asume.")
    linea("Tolerancia", calibracion["tolerancia"], "",
          "Por encima de este score el riesgo es inaceptable.")
    fila += 1

    from app.modules.apetito import service as apetito_svc

    apetito = apetito_svc.consumo(db)
    seccion("APETITO DE PÉRDIDA DEL EJERCICIO")
    if apetito.get("declarado"):
        linea("Ejercicio", apetito["anio"], "",
              "El apetito de pérdida se aprueba por año, porque su base cambia cada ejercicio.")
        linea("Base de cálculo", apetito["base_calculo"], "", "")
        linea("Monto base S/", apetito["monto_base"], "", "")
        linea("Apetito", f"{apetito['apetito_pct']:g} %", apetito["apetito_soles"],
              "Pérdida acumulada que la entidad asume sin decisión del Comité.")
        linea("Tolerancia", f"{apetito['tolerancia_pct']:g} %", apetito["tolerancia_soles"],
              "Límite máximo aprobado para el ejercicio.")
        linea("Pérdida acumulada S/", apetito["perdida_acumulada"], "",
              f"Equivale al {apetito['consumo_del_apetito_pct']:g} % del apetito.")
        linea("Situación", apetito["estado"], "", apetito["lectura"])
    else:
        linea("Situación", "Sin declarar", "", apetito.get("advertencia", ""))


def generar_consolidado(db: Session) -> bytes:
    """Libro completo: portada, resumen con fórmulas, todas las hojas y la metodología."""
    calibracion = cfg.calibracion(db)
    entidad = cfg.leer(db, "entidad", "la entidad")

    datos = {
        "riesgos": _riesgos(db),
        "controles": _controles(db),
        "planes": _planes(db),
        "eventos": _eventos(db),
        "indicadores": _indicadores(db),
        "mediciones": _mediciones(db),
        "seguimientos": _seguimientos(db),
        "apetito": _declaraciones_apetito(db),
    }
    conteos = {clave: len(valor) for clave, valor in datos.items()}

    libro = Workbook()
    _preparar(libro)
    _hoja_portada(libro, db, calibracion, conteos)

    columnas_de_matriz = columnas_matriz()
    hoja_matriz, primera, ultima = _hoja_de_datos(
        libro, "Matriz", "Matriz de riesgos",
        f"{entidad} · Riesgos vigentes con su valoración completa",
        columnas_de_matriz, datos["riesgos"],
    )
    _pie_de_calibracion(hoja_matriz, ultima, calibracion, len(columnas_de_matriz))

    for nombre, clave in (
        ("controles", "controles"), ("planes", "planes"), ("eventos", "eventos"),
        ("indicadores", "indicadores"), ("mediciones", "mediciones"),
        ("seguimiento", "seguimientos"), ("apetito", "apetito"),
    ):
        definicion = REPORTES[nombre]
        _hoja_de_datos(
            libro, definicion["hoja"], definicion["titulo"],
            f"{entidad} · {definicion['subtitulo']}",
            definicion["columnas"](), datos[clave],
        )

    _hoja_metodologia(libro, db, calibracion)
    # El resumen se arma al final porque necesita el rango real de la hoja Matriz
    _hoja_resumen(libro, db, primera, max(primera, ultima), calibracion)

    libro.active = 0
    return _guardar(libro)


# ─────────────────────────────────────────────────────────────────────────────
# Informe para el Comité
# ─────────────────────────────────────────────────────────────────────────────


def informe_comite(db: Session) -> dict:
    """
    Cifras y señales de atención para la sesión del Comité de Riesgos.

    No es un volcado de tablas: reúne lo que obliga a decidir —riesgos inaceptables,
    planes vencidos, indicadores en rojo, eventos sin causa raíz— y la calibración con la
    que se obtuvieron esas conclusiones.
    """
    from app.modules.apetito import service as apetito_svc

    tablero_kri = kri_svc.tablero(db)
    calibracion = cfg.calibracion(db)
    apetito = apetito_svc.consumo(db)

    riesgos = _riesgos(db)

    def repartir(atributo: str, vacio: str) -> dict[str, int]:
        conteo: dict[str, int] = {}
        for riesgo in riesgos:
            clave = getattr(riesgo, atributo) or vacio
            conteo[clave] = conteo.get(clave, 0) + 1
        return conteo
    inaceptables = [r for r in riesgos if r.valoracion == "Inaceptable"]
    sin_controles = [r for r in riesgos if r.solidez_controles is None]
    sin_aprobar = [r for r in riesgos if r.fecha_aprobacion is None]

    planes = _planes(db)
    hoy = date.today()
    vencidos = [
        p for p in planes
        if p.fecha_cierre_real is None and p.fecha_compromiso < hoy
        and p.estado not in ("Cerrado", "Cancelado")
    ]
    reprogramados = [p for p in planes if p.replanteos > 0]

    eventos = _eventos(db)
    sin_causa = [e for e in eventos if not e.causa_raiz and e.estado != "Cerrado"]
    perdida_neta = round(sum(e.perdida_neta or 0 for e in eventos), 2)
    perdida_evitada = round(sum(e.perdida_potencial or 0 for e in eventos), 2)

    return {
        "entidad": cfg.leer(db, "entidad", "la entidad"),
        "emitido": fechas.ahora_local(),
        "calibracion": calibracion,
        "perfil": {
            "riesgos": len(riesgos),
            "por_tipo": repartir("tipo", "Sin tipo"),
            "por_criticidad_inherente": repartir("criticidad_inherente", "Sin evaluar"),
            "por_criticidad_residual": repartir("criticidad_residual", "Sin evaluar"),
            "por_valoracion": repartir("valoracion", "Sin valorar"),
            "exposicion": {
                "inherente": round(
                    sum(r.exposicion_inherente or 0 for r in riesgos), 2),
                "residual": round(
                    sum(r.exposicion_residual or 0 for r in riesgos), 2),
            },
        },
        "requieren_decision": {
            "riesgos_inaceptables": [
                {
                    "codigo": r.codigo, "nombre": r.nombre,
                    "score_residual": r.score_residual,
                    "criticidad_residual": r.criticidad_residual,
                    "exposicion_residual": r.exposicion_residual,
                    "responsable": r.responsable,
                    "estrategia": r.estrategia,
                }
                for r in inaceptables
            ],
            "riesgos_sin_controles_evaluados": [
                {"codigo": r.codigo, "nombre": r.nombre,
                 "criticidad_inherente": r.criticidad_inherente}
                for r in sin_controles
            ],
            "riesgos_sin_aprobar": len(sin_aprobar),
            "planes_vencidos": [
                {
                    "codigo": p.codigo, "accion": p.accion,
                    "responsable": p.responsable,
                    "fecha_compromiso": p.fecha_compromiso,
                    "dias_de_atraso": (hoy - p.fecha_compromiso).days,
                    "avance": p.avance,
                    "reprogramaciones": p.replanteos,
                }
                for p in vencidos
            ],
            "planes_reprogramados": len(reprogramados),
            "indicadores_en_rojo": tablero_kri["en_alerta"],
            "indicadores_sin_medir": len(tablero_kri["mediciones_vencidas"]),
            "eventos_sin_causa_raiz": [
                {"codigo": e.codigo, "titulo": e.titulo, "perdida_neta": e.perdida_neta}
                for e in sin_causa
            ],
        },
        "perdidas": {
            "eventos": len(eventos),
            "perdida_neta": perdida_neta,
            "perdida_evitada_por_controles": perdida_evitada,
        },
        # Límite del conjunto aprobado por el Comité, distinto del apetito por score
        "apetito_de_perdida": apetito,
    }
