"""
Importación y plantillas.

Genera las plantillas de Excel, valida los archivos cargados y aplica el alta. La decisión
que gobierna todo el módulo es que **la validación va antes del alta y por separado**: se
revisa el archivo completo, se informa fila por fila lo que está mal, y solo cuando no queda
ningún error se escribe. Un archivo con un error en la fila cuarenta y siete no deja
cuarenta y seis registros cargados y el resto no.

El alta reutiliza los servicios de cada módulo, así que un riesgo importado pasa por la misma
validación metodológica, la misma codificación y el mismo cálculo que uno registrado a mano.
"""
from __future__ import annotations

import io

from fastapi import HTTPException, status
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import fechas
from app.core.config import settings
from app.domain.models import (
    Cargo,
    Aplicativo,
    PerfilAcceso,
    Rol,
    ActivoInformacion, Area, Control, Kri, Proceso, Riesgo,
)
from app.modules.importacion.plantillas import PLANTILLAS, Plantilla, por_orden

TIPOGRAFIA = "Arial"
TINTA = "0B0B0D"
ACENTO = "FF5999"
GRIS = "F7F7F8"
ARENA = "F4F1E8"

_borde = Side(style="thin", color="DBD6CB")
BORDE = Border(left=_borde, right=_borde, top=_borde, bottom=_borde)

FILA_CABECERA = 6      # las cinco primeras filas son el membrete de la hoja
FILA_DATOS = FILA_CABECERA + 1
FILAS_PREPARADAS = 400  # hasta dónde se extienden las listas desplegables


def obtener_plantilla(clave: str) -> Plantilla:
    if clave not in PLANTILLAS:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {
                "error": f"No existe la plantilla «{clave}».",
                "detalles": [f"Plantillas disponibles: {', '.join(sorted(PLANTILLAS))}."],
            },
        )
    return PLANTILLAS[clave]


# ═════════════════════════════════════════════════════════════════════════════
# Generación de la plantilla
# ═════════════════════════════════════════════════════════════════════════════


def _hoja_instrucciones(libro: Workbook, plantilla: Plantilla, entidad: str) -> None:
    hoja = libro.create_sheet("Instrucciones", 0)
    hoja.column_dimensions["A"].width = 30
    hoja.column_dimensions["B"].width = 92

    hoja["A1"] = entidad
    hoja["A1"].font = Font(name=TIPOGRAFIA, size=18, bold=True, color=TINTA)
    hoja["A2"] = f"Plantilla de importación · {plantilla.nombre}"
    hoja["A3"] = plantilla.descripcion
    hoja["A2"].font = Font(name=TIPOGRAFIA, size=12, bold=True, color=TINTA)
    hoja["A3"].font = Font(name=TIPOGRAFIA, size=10, color="63636C")
    for celda in ("A1", "A2", "A3"):
        hoja.merge_cells(f"{celda}:B{celda[1:]}")

    fila = 5

    def seccion(titulo: str) -> None:
        nonlocal fila
        for col in ("A", "B"):
            celda = hoja[f"{col}{fila}"]
            celda.value = titulo if col == "A" else None
            celda.fill = PatternFill("solid", fgColor=TINTA)
            celda.font = Font(name=TIPOGRAFIA, size=9, bold=True, color="FFFFFF")
        fila += 1

    def linea(izquierda: str, derecha: str = "", negrita: bool = False) -> None:
        nonlocal fila
        a, b = hoja[f"A{fila}"], hoja[f"B{fila}"]
        a.value, b.value = izquierda, derecha
        a.font = Font(name=TIPOGRAFIA, size=9, bold=negrita)
        b.font = Font(name=TIPOGRAFIA, size=9, color="63636C")
        b.alignment = Alignment(wrap_text=True, vertical="top")
        fila += 1

    seccion("CÓMO USAR ESTA PLANTILLA")
    linea("1", f"Escribe una fila por registro en la hoja «{plantilla.hoja}», "
               f"a partir de la fila {FILA_DATOS}.")
    linea("2", "La fila de ejemplo está marcada en gris. Bórrala antes de cargar el archivo, "
               "o déjala: el sistema la ignora porque reconoce su marca.")
    linea("3", "Guarda el archivo y súbelo en Administración → Importar. El sistema revisa "
               "el archivo completo y te informa los errores fila por fila.")
    linea("4", "Si hay algún error, no se carga nada. Corrige el archivo y vuelve a subirlo.")
    fila += 1

    if plantilla.requiere:
        seccion("QUÉ DEBE EXISTIR ANTES")
        for clave in plantilla.requiere:
            requerida = PLANTILLAS.get(clave)
            if requerida:
                linea(requerida.nombre,
                      f"Esta plantilla hace referencia a {requerida.nombre.lower()} por su "
                      f"código, así que deben estar cargados antes.")
        fila += 1

    if plantilla.notas:
        seccion("REGLAS QUE CONVIENE CONOCER")
        for nota in plantilla.notas:
            linea("·", nota)
        fila += 1

    seccion("LAS COLUMNAS, UNA POR UNA")
    linea("Columna", "Qué se espera", negrita=True)
    for columna in plantilla.columnas:
        partes = []
        if columna.obligatoria:
            partes.append("OBLIGATORIA.")
        if columna.ayuda:
            partes.append(columna.ayuda)
        if columna.referencia:
            partes.append("Se escribe el código, no el nombre.")
        if columna.opciones:
            partes.append("Valores admitidos: " + " · ".join(columna.opciones) + ".")
        if columna.tipo == "fecha":
            partes.append("Formato de fecha: AAAA-MM-DD, por ejemplo 2026-08-15.")
        if columna.tipo == "si_no":
            partes.append("Escribe Sí o No.")
        if columna.minimo is not None or columna.maximo is not None:
            partes.append(f"Entre {columna.minimo:g} y {columna.maximo:g}."
                          if columna.maximo is not None else f"Mínimo {columna.minimo:g}.")
        linea(columna.titulo, " ".join(partes) or "Texto libre.")

    fila += 1
    seccion("ADVERTENCIA")
    linea("·", "La importación crea registros nuevos; no actualiza los existentes. Si un "
               "código ya está en el sistema, esa fila se informa como error y no se "
               "duplica nada.")
    linea("·", "Los códigos de riesgos, controles, planes e indicadores los genera el "
               "sistema. No los escribas: las columnas de código que sí debes llenar son "
               "las que hacen referencia a otro registro.")
    linea("·", "Los valores calculados —score, criticidad, solidez, pérdida neta, "
               "semáforo— no se importan: los deriva el sistema con la metodología "
               "vigente.")


def _hoja_catalogos(libro: Workbook, plantilla: Plantilla, db: Session) -> str | None:
    """
    Hoja auxiliar con los valores admitidos y los códigos existentes.

    Sirve de dos formas: como referencia para quien llena a mano, y como origen de las
    listas desplegables. Sin ella, las opciones largas —las siete categorías de Basilea—
    habría que escribirlas a mano y con acentos exactos.
    """
    columnas_con_opciones = [c for c in plantilla.columnas if c.opciones]
    columnas_con_referencia = [c for c in plantilla.columnas if c.referencia]
    if not columnas_con_opciones and not columnas_con_referencia:
        return None

    hoja = libro.create_sheet("Valores admitidos")
    columna_actual = 1

    for columna in columnas_con_opciones:
        letra = get_column_letter(columna_actual)
        hoja.column_dimensions[letra].width = max(16, min(40, len(columna.titulo) + 8))
        celda = hoja.cell(row=1, column=columna_actual, value=columna.titulo)
        celda.font = Font(name=TIPOGRAFIA, size=9, bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor=TINTA)
        for indice, opcion in enumerate(columna.opciones, start=2):
            valor = hoja.cell(row=indice, column=columna_actual, value=opcion)
            valor.font = Font(name=TIPOGRAFIA, size=9)
        columna.letra_catalogo = letra
        columna.filas_catalogo = len(columna.opciones)
        columna_actual += 1

    # Códigos ya existentes, para copiar y pegar sin equivocarse
    for columna in columnas_con_referencia:
        # El campo por el que se referencia sale del registro y no se asume «codigo»: algunos
        # catálogos —los perfiles del sistema, por ejemplo— se identifican por su nombre, y dar
        # por hecho el código rompía la generación de la plantilla.
        modelo, campo_clave = _modelo_de_referencia(columna.referencia[0])
        registros = db.execute(
            select(modelo).order_by(getattr(modelo, campo_clave))
        ).scalars().unique().all()
        letra = get_column_letter(columna_actual)
        hoja.column_dimensions[letra].width = 40
        celda = hoja.cell(row=1, column=columna_actual,
                          value=f"{columna.titulo} (existentes)")
        celda.font = Font(name=TIPOGRAFIA, size=9, bold=True, color=TINTA)
        celda.fill = PatternFill("solid", fgColor=ACENTO)
        for indice, registro in enumerate(registros[:FILAS_PREPARADAS], start=2):
            clave = getattr(registro, campo_clave, "")
            nombre = getattr(registro, "nombre", None) or getattr(registro, "titulo", "")
            # Si la clave ya ES el nombre, no se repite: «CISO — CISO» no ayuda a nadie.
            etiqueta = str(clave) if str(clave) == str(nombre) else f"{clave} — {nombre}"
            valor = hoja.cell(row=indice, column=columna_actual, value=etiqueta[:120])
            valor.font = Font(name=TIPOGRAFIA, size=9)
        columna_actual += 1

    return "Valores admitidos"


def _modelo_de_referencia(entidad: str):
    return {
        "area": (Area, "codigo"),
        "proceso": (Proceso, "codigo"),
        "activo": (ActivoInformacion, "codigo"),
        "riesgo": (Riesgo, "codigo"),
        "control": (Control, "codigo"),
        "kri": (Kri, "codigo"),
        "rol": (Rol, "nombre"),
        "aplicativo": (Aplicativo, "nombre"),
        "perfil_acceso": (PerfilAcceso, "nombre"),
        # El cargo faltaba: la matriz de accesos lo referencia, y sin esto su plantilla no se
        # podía ni descargar.
        "cargo": (Cargo, "nombre"),
    }[entidad]


def generar_plantilla(db: Session, clave: str, con_ejemplo: bool = True) -> bytes:
    """Libro de Excel con la hoja de datos, las instrucciones y los valores admitidos."""
    from app.modules.catalogos import service as cfg

    plantilla = obtener_plantilla(clave)
    entidad = cfg.leer(db, "entidad", settings.ENTIDAD)

    libro = Workbook()
    if "Sheet" in libro.sheetnames:
        del libro["Sheet"]

    hoja = libro.create_sheet(plantilla.hoja)

    # Membrete
    hoja["A1"] = plantilla.nombre
    hoja["A1"].font = Font(name=TIPOGRAFIA, size=15, bold=True, color=TINTA)
    hoja["A2"] = f"{entidad} · Sistema de Gestión de Riesgos"
    hoja["A2"].font = Font(name=TIPOGRAFIA, size=9, color="63636C")
    hoja["A3"] = (f"Escribe una fila por registro desde la fila {FILA_DATOS}. "
                  "Lee la hoja «Instrucciones» antes de empezar.")
    hoja["A3"].font = Font(name=TIPOGRAFIA, size=9, italic=True, color="746F66")
    hoja["A4"] = f"Generada el {fechas.ahora_local():%d/%m/%Y %H:%M}"
    hoja["A4"].font = Font(name=TIPOGRAFIA, size=8, color="746F66")
    for f in (1, 2, 3, 4):
        hoja.merge_cells(start_row=f, start_column=1, end_row=f,
                         end_column=max(4, len(plantilla.columnas)))

    # Cabecera
    for indice, columna in enumerate(plantilla.columnas, start=1):
        celda = hoja.cell(row=FILA_CABECERA, column=indice, value=columna.titulo)
        celda.font = Font(name=TIPOGRAFIA, size=9, bold=True,
                          color=TINTA if columna.obligatoria else "FFFFFF")
        celda.fill = PatternFill("solid",
                                 fgColor=ACENTO if columna.obligatoria else TINTA)
        celda.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        celda.border = BORDE
        hoja.column_dimensions[get_column_letter(indice)].width = columna.ancho
        if columna.ayuda or columna.opciones:
            texto = columna.ayuda
            if columna.opciones:
                texto = (texto + " " if texto else "") + \
                        "Valores: " + ", ".join(columna.opciones)
            celda.comment = None  # los comentarios de openpyxl no siempre se ven; va en la ayuda
    hoja.row_dimensions[FILA_CABECERA].height = 30
    hoja.freeze_panes = hoja.cell(row=FILA_DATOS, column=1)

    # Fila de ejemplo, marcada para que el importador la ignore
    if con_ejemplo:
        hoja.cell(row=FILA_DATOS, column=1).value = None
        for indice, columna in enumerate(plantilla.columnas, start=1):
            celda = hoja.cell(row=FILA_DATOS, column=indice, value=columna.ejemplo or None)
            celda.font = Font(name=TIPOGRAFIA, size=9, italic=True, color="746F66")
            celda.fill = PatternFill("solid", fgColor=GRIS)
            celda.border = BORDE
        marca = hoja.cell(row=FILA_DATOS, column=len(plantilla.columnas) + 1,
                          value="EJEMPLO — borra esta fila")
        marca.font = Font(name=TIPOGRAFIA, size=8, bold=True, color="9C0F30")

    # Formato y validación de las filas por llenar
    for indice, columna in enumerate(plantilla.columnas, start=1):
        letra = get_column_letter(indice)
        primera = FILA_DATOS + (1 if con_ejemplo else 0)
        rango = f"{letra}{primera}:{letra}{primera + FILAS_PREPARADAS}"

        if columna.tipo == "fecha":
            for fila in range(primera, primera + FILAS_PREPARADAS + 1):
                hoja.cell(row=fila, column=indice).number_format = "YYYY-MM-DD"
        elif columna.tipo == "decimal":
            for fila in range(primera, primera + FILAS_PREPARADAS + 1):
                hoja.cell(row=fila, column=indice).number_format = "#,##0.00"

        if columna.opciones:
            # Las opciones cortas van embebidas; las largas se apuntan a la hoja auxiliar
            juntas = ",".join(columna.opciones)
            if len(juntas) <= 240:
                validacion = DataValidation(
                    type="list", formula1=f'"{juntas}"', allow_blank=not columna.obligatoria,
                )
                validacion.error = (
                    f"Valor no admitido en «{columna.titulo}». "
                    f"Elige uno de la lista."
                )
                validacion.errorTitle = "Valor no admitido"
                hoja.add_data_validation(validacion)
                validacion.add(rango)

    _hoja_catalogos(libro, plantilla, db)
    _hoja_instrucciones(libro, plantilla, entidad)
    libro.active = 0

    flujo = io.BytesIO()
    libro.save(flujo)
    flujo.seek(0)
    return flujo.read()


def generar_juego_completo(db: Session) -> bytes:
    """
    Un solo libro con todas las plantillas, en el orden en que hay que cargarlas.

    Es lo que conviene para una carga inicial: se llena de arriba a abajo y cada hoja
    referencia códigos que las anteriores ya definieron.
    """
    from app.modules.catalogos import service as cfg

    entidad = cfg.leer(db, "entidad", settings.ENTIDAD)
    libro = Workbook()
    if "Sheet" in libro.sheetnames:
        del libro["Sheet"]

    portada = libro.create_sheet("Orden de carga")
    portada.column_dimensions["A"].width = 6
    portada.column_dimensions["B"].width = 30
    portada.column_dimensions["C"].width = 74

    portada["A1"] = entidad
    portada["A1"].font = Font(name=TIPOGRAFIA, size=18, bold=True, color=TINTA)
    portada["A2"] = "Juego completo de plantillas de importación"
    portada["A2"].font = Font(name=TIPOGRAFIA, size=12, bold=True)
    portada["A3"] = ("Llena las hojas en este orden: cada una hace referencia a códigos que "
                     "definen las anteriores. Sube el archivo hoja por hoja.")
    portada["A3"].font = Font(name=TIPOGRAFIA, size=9, color="63636C")
    for f in (1, 2, 3):
        portada.merge_cells(start_row=f, start_column=1, end_row=f, end_column=3)

    fila = 5
    for encabezado, columna in (("#", 1), ("Hoja", 2), ("Qué contiene", 3)):
        celda = portada.cell(row=fila, column=columna, value=encabezado)
        celda.font = Font(name=TIPOGRAFIA, size=9, bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor=TINTA)
    fila += 1

    for plantilla in por_orden():
        portada.cell(row=fila, column=1, value=plantilla.orden).font = Font(
            name=TIPOGRAFIA, size=9)
        portada.cell(row=fila, column=2, value=plantilla.hoja).font = Font(
            name=TIPOGRAFIA, size=9, bold=True)
        celda = portada.cell(row=fila, column=3, value=plantilla.descripcion)
        celda.font = Font(name=TIPOGRAFIA, size=9, color="63636C")
        celda.alignment = Alignment(wrap_text=True, vertical="top")
        fila += 1

    # Cada hoja de datos, sin ejemplo para no confundir en un juego largo
    for plantilla in por_orden():
        parcial = load_workbook(io.BytesIO(generar_plantilla(db, plantilla.clave,
                                                            con_ejemplo=True)))
        origen = parcial[plantilla.hoja]
        destino = libro.create_sheet(plantilla.hoja)
        for fila_celdas in origen.iter_rows():
            for celda in fila_celdas:
                nueva = destino.cell(row=celda.row, column=celda.column, value=celda.value)
                nueva.font = celda.font.copy()
                nueva.fill = celda.fill.copy()
                nueva.border = celda.border.copy()
                nueva.alignment = celda.alignment.copy()
                nueva.number_format = celda.number_format
        for letra, dim in origen.column_dimensions.items():
            destino.column_dimensions[letra].width = dim.width
        destino.freeze_panes = origen.freeze_panes

    libro.active = 0
    flujo = io.BytesIO()
    libro.save(flujo)
    flujo.seek(0)
    return flujo.read()
