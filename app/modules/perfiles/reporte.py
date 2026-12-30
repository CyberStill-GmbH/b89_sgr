"""
Reporte de los perfiles del sistema y sus aprobaciones.

Dos hojas. **Alcance** cruza perfiles con pantallas, en la misma forma que la matriz de accesos:
es el documento que se anexa a un acta cuando el Comité aprueba los perfiles. **Aprobaciones** es
la secuencia de eventos —quién aprobó, quién ejecutó, con qué respaldo— que una auditoría pide
para verificar que los cambios de privilegios estuvieron autorizados.
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import fechas, security
from app.core.exportacion import blindar_libro
from app.domain.models import Rol
from app.modules.catalogos import service as cfg
from app.modules.perfiles import service as svc

TINTA = "FF0B0B0D"
ACENTO = "FFFF5999"
ARENA = "FFF4F1E8"
ROJO_SUAVE = "FFFDEFF2"
VERDE_SUAVE = "FFEDF5EF"
LINEA = Side(style="thin", color="FFDDD9D0")
BORDE = Border(left=LINEA, right=LINEA, top=LINEA, bottom=LINEA)

ETIQUETA_NIVEL = {
    "escritura": "Lectura y escritura",
    "registro": "Registro",
    "lectura": "Solo lectura",
    "ninguno": "",
}


def _membrete(hoja, titulo: str, subtitulo: str, columnas: int) -> int:
    hoja["A1"] = titulo
    hoja["A1"].font = Font(name="Satoshi", size=15, bold=True, color="FFFFFFFF")
    hoja["A2"] = subtitulo
    hoja["A2"].font = Font(name="Satoshi", size=10, color="FFFFFFFF")
    hoja["A3"] = f"Emitido el {fechas.ahora_local():%d/%m/%Y %H:%M}"
    hoja["A3"].font = Font(name="Satoshi", size=9, color="FFBBBBBB")
    for fila in (1, 2, 3):
        for col in range(1, max(columnas, 6) + 1):
            hoja.cell(row=fila, column=col).fill = PatternFill("solid", fgColor=TINTA)
    for col in range(1, max(columnas, 6) + 1):
        hoja.cell(row=4, column=col).fill = PatternFill("solid", fgColor=ACENTO)
    hoja.row_dimensions[4].height = 4
    return 6


def _hoja_alcance(libro: Workbook, db: Session, entidad: str) -> None:
    roles = [
        r for r in db.execute(select(Rol).order_by(Rol.nombre)).scalars().all()
        if not svc.es_administrativo(r)
    ]
    hoja = libro.active
    hoja.title = "Alcance"
    fila = _membrete(
        hoja, "Alcance de los perfiles",
        f"{entidad} · Qué pantallas ve cada perfil y con qué nivel",
        len(roles) + 1,
    )
    hoja.cell(row=fila, column=1, value=(
        "Los perfiles administrativos no aparecen: tienen todos los permisos por construcción, "
        "así que documentar su alcance es enumerar el sistema completo."
    )).font = Font(name="Satoshi", size=9, italic=True, color="FF6B6B6B")
    fila += 2

    encabezado = fila
    hoja.cell(row=encabezado, column=1, value="Pantalla")
    for indice, rol in enumerate(roles, start=2):
        celda = hoja.cell(row=encabezado, column=indice, value=rol.nombre)
        celda.alignment = Alignment(textRotation=60, vertical="bottom", horizontal="center")
    for col in range(1, len(roles) + 2):
        celda = hoja.cell(row=encabezado, column=col)
        celda.font = Font(name="Satoshi", size=9, bold=True)
        celda.fill = PatternFill("solid", fgColor=ARENA)
        celda.border = BORDE
    hoja.row_dimensions[encabezado].height = 110

    niveles = {r.id: security.pantallas_de_permisos(list(r.permisos or [])) for r in roles}
    for desplazamiento, pantalla in enumerate(security.PANTALLAS, start=1):
        actual = encabezado + desplazamiento
        celda = hoja.cell(row=actual, column=1, value=pantalla["nombre"])
        celda.font = Font(name="Satoshi", size=9, bold=True)
        celda.border = BORDE
        for indice, rol in enumerate(roles, start=2):
            nivel = niveles[rol.id].get(pantalla["clave"], "ninguno")
            valor = hoja.cell(row=actual, column=indice, value=ETIQUETA_NIVEL[nivel])
            valor.font = Font(name="Satoshi", size=8,
                              bold=nivel == "escritura")
            valor.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            valor.border = BORDE
            if nivel == "escritura":
                valor.fill = PatternFill("solid", fgColor="FFFDF6E3")
            elif nivel == "registro":
                valor.fill = PatternFill("solid", fgColor="FFEEF3FA")
            elif nivel == "lectura":
                valor.fill = PatternFill("solid", fgColor=VERDE_SUAVE)

    hoja.column_dimensions["A"].width = 34
    for indice in range(2, len(roles) + 2):
        hoja.column_dimensions[get_column_letter(indice)].width = 15
    hoja.freeze_panes = hoja.cell(row=encabezado + 1, column=2)


def _hoja_aprobaciones(libro: Workbook, db: Session, entidad: str) -> None:
    hoja = libro.create_sheet("Aprobaciones")
    columnas = (
        ("Perfil", 26), ("Estado", 22), ("Tipo", 14), ("Aprobado por", 24),
        ("Fecha de aprobación", 18), ("Ejecutado por", 24), ("Fecha de ejecución", 18),
        ("Aprueba = ejecuta", 16), ("Referencia", 22), ("Evidencia", 11),
        ("Permisos aprobados", 17), ("Observaciones", 44), ("Registrado por", 18),
    )
    fila = _membrete(
        hoja, "Aprobaciones de los perfiles",
        f"{entidad} · Quién autorizó cada alcance y quién lo ejecutó",
        len(columnas),
    )
    hoja.cell(row=fila, column=1, value=(
        "Que quien aprueba y quien ejecuta sean la misma persona es un hallazgo de segregación "
        "de funciones, y se marca en su columna."
    )).font = Font(name="Satoshi", size=9, italic=True, color="FF6B6B6B")
    fila += 2

    for indice, (titulo, ancho) in enumerate(columnas, start=1):
        celda = hoja.cell(row=fila, column=indice, value=titulo)
        celda.font = Font(name="Satoshi", size=9, bold=True)
        celda.fill = PatternFill("solid", fgColor=ARENA)
        celda.border = BORDE
        hoja.column_dimensions[get_column_letter(indice)].width = ancho

    actual = fila
    datos = svc.panorama(db)
    for perfil in datos["perfiles"]:
        if perfil["administrativo"]:
            continue
        detalle = svc.detalle(db, db.get(Rol, perfil["rol_id"]))
        eventos = detalle["historial"] or [None]
        for evento in eventos:
            actual += 1
            valores = (
                perfil["nombre"],
                perfil["estado"],
                evento["tipo"] if evento else "",
                evento["aprobado_por"] if evento else "",
                evento["fecha_aprobacion"] if evento else "",
                evento["ejecutado_por"] if evento else "",
                evento["fecha_ejecucion"] if evento else "",
                ("SÍ" if evento["misma_persona_aprueba_y_ejecuta"] else "No")
                if evento else "",
                evento["referencia"] if evento else "",
                ("Sí" if evento["tiene_evidencia"] else "FALTA") if evento else "",
                len(evento["permisos_aprobados"]) if evento else "",
                evento["observaciones"] if evento else "",
                evento["registrado_por"] if evento else "",
            )
            for indice, valor in enumerate(valores, start=1):
                celda = hoja.cell(row=actual, column=indice, value=valor)
                celda.font = Font(name="Satoshi", size=9)
                celda.border = BORDE
                celda.alignment = Alignment(vertical="top", wrap_text=indice == 12)
                if indice in (5, 7):
                    celda.number_format = "DD/MM/YYYY"
            if perfil["estado"] != "Conforme":
                for indice in range(1, len(columnas) + 1):
                    hoja.cell(row=actual, column=indice).fill = PatternFill(
                        "solid", fgColor=ROJO_SUAVE)
            if evento and evento["misma_persona_aprueba_y_ejecuta"]:
                marca = hoja.cell(row=actual, column=8)
                marca.fill = PatternFill("solid", fgColor=ROJO_SUAVE)
                marca.font = Font(name="Satoshi", size=9, bold=True)

    hoja.freeze_panes = hoja.cell(row=fila + 1, column=1)


def generar(db: Session) -> bytes:
    entidad = cfg.leer(db, "entidad", "la entidad")
    libro = Workbook()
    _hoja_alcance(libro, db, entidad)
    _hoja_aprobaciones(libro, db, entidad)
    memoria = io.BytesIO()
    blindar_libro(libro)  # neutraliza inyección de fórmulas (CWE-1236)
    libro.save(memoria)
    return memoria.getvalue()
