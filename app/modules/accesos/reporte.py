"""
Reporte en Excel de la matriz de accesos y los permisos temporales.

Es un libro propio y no una hoja más del consolidado, por dos razones. La primera es de uso: el
destinatario de este reporte es quien revisa accesos, y no le sirve recibirlo dentro de un libro
de veinte hojas sobre riesgos operacionales. La segunda es de riesgo: el consolidado es una
función larga con fórmulas encadenadas entre hojas, y añadirle piezas tiene más probabilidad de
romper algo que de aportar.

Tres hojas, en el orden en que se leen:

**Matriz** — la rejilla tal como se ve en pantalla, para poder imprimirla o anexarla a un acta.
**Permisos temporales** — con los días de exceso calculados, que es el dato que se pregunta.
**Excepciones** — solo los permisos que dan más de lo que el cargo justifica.
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import fechas
from app.core.exportacion import blindar_libro
from app.modules.accesos import service as svc
from app.modules.catalogos import service as cfg

TINTA = "FF0B0B0D"
ACENTO = "FFFF5999"
ARENA = "FFF4F1E8"
ROJO_SUAVE = "FFFDEFF2"
LINEA = Side(style="thin", color="FFDDD9D0")
BORDE = Border(left=LINEA, right=LINEA, top=LINEA, bottom=LINEA)


def _encabezado(hoja, titulo: str, subtitulo: str, columnas: int) -> int:
    """Membrete de la hoja. Devuelve la fila donde empieza la tabla."""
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


def _hoja_matriz(libro: Workbook, db: Session, entidad: str) -> None:
    datos = svc.matriz(db)
    hoja = libro.active
    hoja.title = "Matriz"
    total_columnas = len(datos["aplicativos"]) + 1
    fila = _encabezado(
        hoja, "Matriz de accesos",
        f"{entidad} · Perfil que corresponde a cada cargo en cada aplicativo",
        total_columnas,
    )

    r = datos["resumen"]
    hoja.cell(row=fila, column=1, value=(
        f"Cobertura {r['cobertura_pct']} % — {r['accesos_declarados']} de "
        f"{r['combinaciones_posibles']} combinaciones declaradas. "
        f"{r['accesos_privilegiados']} acceso(s) con perfil privilegiado."
    )).font = Font(name="Satoshi", size=9, italic=True, color="FF6B6B6B")
    fila += 2

    encabezado = fila
    hoja.cell(row=encabezado, column=1, value="Cargo")
    for indice, app in enumerate(datos["aplicativos"], start=2):
        celda = hoja.cell(row=encabezado, column=indice,
                          value=app["nombre"] + (" *" if app["critico"] else ""))
        celda.alignment = Alignment(textRotation=60, vertical="bottom", horizontal="center")
    for col in range(1, total_columnas + 1):
        celda = hoja.cell(row=encabezado, column=col)
        celda.font = Font(name="Satoshi", size=9, bold=True)
        celda.fill = PatternFill("solid", fgColor=ARENA)
        celda.border = BORDE
    hoja.row_dimensions[encabezado].height = 96

    for desplazamiento, filaDatos in enumerate(datos["filas"], start=1):
        actual = encabezado + desplazamiento
        celda = hoja.cell(row=actual, column=1, value=filaDatos["cargo"])
        celda.font = Font(name="Satoshi", size=9, bold=True)
        celda.border = BORDE
        for indice, acceso in enumerate(filaDatos["accesos"], start=2):
            valor = hoja.cell(row=actual, column=indice, value=acceso["perfil"] or "")
            valor.font = Font(name="Satoshi", size=8,
                              bold=bool(acceso["privilegiado"]))
            valor.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            valor.border = BORDE
            if acceso["privilegiado"]:
                valor.fill = PatternFill("solid", fgColor="FFFDF6E3")

    hoja.column_dimensions["A"].width = 34
    for indice in range(2, total_columnas + 1):
        hoja.column_dimensions[get_column_letter(indice)].width = 13
    hoja.freeze_panes = hoja.cell(row=encabezado + 1, column=2)

    ultima = encabezado + len(datos["filas"]) + 2
    hoja.cell(row=ultima, column=1, value=(
        "Los aplicativos marcados con * son críticos. Los perfiles en negrita conceden "
        "privilegios amplios. Una celda vacía significa que nadie se pronunció sobre ese cruce, "
        "que es distinto de haber declarado «Sin acceso»."
    )).font = Font(name="Satoshi", size=8, italic=True, color="FF6B6B6B")


def _hoja_permisos(libro: Workbook, db: Session, entidad: str) -> None:
    from datetime import date

    hoja = libro.create_sheet("Permisos temporales")
    columnas = (
        ("Persona", 26), ("Cargo", 26), ("Aplicativo", 24), ("Perfil", 22),
        ("Privilegiado", 12), ("Sustento", 11), ("Motivo", 46), ("Solicitado por", 22),
        ("Aprobado por", 22), ("Desde", 12), ("Hasta", 12), ("Estado", 13),
        ("Días de exceso", 14), ("Revocado el", 13), ("Constancia", 40),
    )
    fila = _encabezado(
        hoja, "Permisos temporales de acceso",
        f"{entidad} · Accesos concedidos por un plazo, fuera de la matriz",
        len(columnas),
    )

    for indice, (titulo, ancho) in enumerate(columnas, start=1):
        celda = hoja.cell(row=fila, column=indice, value=titulo)
        celda.font = Font(name="Satoshi", size=9, bold=True)
        celda.fill = PatternFill("solid", fgColor=ARENA)
        celda.border = BORDE
        hoja.column_dimensions[get_column_letter(indice)].width = ancho

    permisos = svc.listar_permisos(db)
    # El sustento se resuelve en bloque: preguntar por cada permiso serían tantas consultas
    # como filas para pintar una columna.
    respaldados = svc.con_sustento(db, "permiso_temporal", [p.id for p in permisos])

    for desplazamiento, permiso in enumerate(permisos, start=1):
        actual = fila + desplazamiento
        # Los días de exceso son el dato que se pregunta en una revisión: cuánto tiempo estuvo
        # vigente un acceso después de su plazo.
        exceso = ""
        if permiso.estado == "Vencido":
            exceso = (date.today() - permiso.fecha_fin).days
        elif permiso.estado == "Revocado" and permiso.revocado_en:
            exceso = max(0, (permiso.revocado_en - permiso.fecha_fin).days)

        valores = (
            permiso.persona,
            permiso.cargo.nombre if permiso.cargo else "",
            permiso.aplicativo.nombre,
            permiso.perfil.nombre,
            "Sí" if permiso.perfil.privilegiado else "No",
            "Sí" if permiso.id in respaldados else "FALTA",
            permiso.motivo,
            permiso.solicitado_por or "",
            permiso.aprobado_por,
            permiso.fecha_inicio,
            permiso.fecha_fin,
            permiso.estado,
            exceso,
            permiso.revocado_en or "",
            permiso.constancia_revocacion or "",
        )
        for indice, valor in enumerate(valores, start=1):
            celda = hoja.cell(row=actual, column=indice, value=valor)
            celda.font = Font(name="Satoshi", size=9)
            celda.border = BORDE
            celda.alignment = Alignment(vertical="top", wrap_text=indice in (7, 15))
            if indice in (10, 11, 14):
                celda.number_format = "DD/MM/YYYY"
        if permiso.estado == "Vencido":
            for indice in range(1, len(columnas) + 1):
                hoja.cell(row=actual, column=indice).fill = PatternFill(
                    "solid", fgColor=ROJO_SUAVE)
        if permiso.id not in respaldados:
            # La falta de sustento se resalta en su celda: un permiso sin el correo que lo
            # autoriza es un hallazgo, aunque el plazo esté vigente.
            celda_sustento = hoja.cell(row=actual, column=6)
            celda_sustento.fill = PatternFill("solid", fgColor=ROJO_SUAVE)
            celda_sustento.font = Font(name="Satoshi", size=9, bold=True)

    hoja.freeze_panes = hoja.cell(row=fila + 1, column=1)


def _hoja_excepciones(libro: Workbook, db: Session, entidad: str) -> None:
    hoja = libro.create_sheet("Excepciones")
    columnas = (
        ("Persona", 26), ("Cargo", 26), ("Aplicativo", 24), ("Perfil concedido", 22),
        ("Privilegiado", 12), ("En qué excede a la matriz", 56), ("Hasta", 12),
        ("Estado", 13),
    )
    fila = _encabezado(
        hoja, "Excepciones a la matriz",
        f"{entidad} · Permisos que conceden más de lo que el cargo justifica",
        len(columnas),
    )

    hoja.cell(row=fila, column=1, value=(
        "Un permiso temporal que coincide con el perfil que el cargo ya tendría no aparece acá: "
        "no cambia nada. Solo se listan los que dan algo distinto."
    )).font = Font(name="Satoshi", size=9, italic=True, color="FF6B6B6B")
    fila += 2

    for indice, (titulo, ancho) in enumerate(columnas, start=1):
        celda = hoja.cell(row=fila, column=indice, value=titulo)
        celda.font = Font(name="Satoshi", size=9, bold=True)
        celda.fill = PatternFill("solid", fgColor=ARENA)
        celda.border = BORDE
        hoja.column_dimensions[get_column_letter(indice)].width = ancho

    for desplazamiento, x in enumerate(svc.excepciones(db), start=1):
        actual = fila + desplazamiento
        valores = (
            x["persona"], x["cargo"] or "", x["aplicativo"], x["perfil"],
            "Sí" if x["privilegiado"] else "No", x["motivo"], x["fecha_fin"], x["estado"],
        )
        for indice, valor in enumerate(valores, start=1):
            celda = hoja.cell(row=actual, column=indice, value=valor)
            celda.font = Font(name="Satoshi", size=9)
            celda.border = BORDE
            celda.alignment = Alignment(vertical="top", wrap_text=indice == 6)
            if indice == 7:
                celda.number_format = "DD/MM/YYYY"
        if x["estado"] == "Vencido":
            for indice in range(1, len(columnas) + 1):
                hoja.cell(row=actual, column=indice).fill = PatternFill(
                    "solid", fgColor=ROJO_SUAVE)

    hoja.freeze_panes = hoja.cell(row=fila + 1, column=1)


def _hoja_mapeo(libro: Workbook, db: Session, entidad: str) -> None:
    """
    Una sección por aplicativo: sus perfiles contra sus pantallas.

    Van en una sola hoja con secciones y no en una hoja por aplicativo, porque con quince sistemas
    el libro tendría quince pestañas que nadie recorre. Con secciones se lee de arriba abajo.
    """
    from app.domain.models import Aplicativo as _App

    hoja = libro.create_sheet("Qué concede cada perfil")
    fila = _encabezado(
        hoja, "Qué pantallas concede cada perfil",
        f"{entidad} · El detalle que permite juzgar si un acceso de la matriz es adecuado",
        8,
    )
    hoja.cell(row=fila, column=1, value=(
        "L = solo lectura · E = lectura y escritura · vacío = sin acceso. Las pantallas marcadas "
        "con * son sensibles: su uso indebido tiene consecuencia directa."
    )).font = Font(name="Satoshi", size=9, italic=True, color="FF6B6B6B")
    fila += 2

    aplicativos = db.execute(
        select(_App).where(_App.activo == True).order_by(_App.nombre)
    ).scalars().all()

    hoja.column_dimensions["A"].width = 30
    for aplicativo in aplicativos:
        m = svc.mapeo_de_aplicativo(db, aplicativo.id)
        if not m["pantallas"] or not m["perfiles"]:
            continue

        titulo = hoja.cell(row=fila, column=1, value=aplicativo.nombre
                           + (" (crítico)" if aplicativo.critico else ""))
        titulo.font = Font(name="Satoshi", size=11, bold=True)
        fila += 1

        hoja.cell(row=fila, column=1, value="Perfil").font = Font(
            name="Satoshi", size=9, bold=True)
        hoja.cell(row=fila, column=1).fill = PatternFill("solid", fgColor=ARENA)
        hoja.cell(row=fila, column=1).border = BORDE
        for indice, pantalla in enumerate(m["pantallas"], start=2):
            celda = hoja.cell(row=fila, column=indice,
                              value=pantalla["nombre"] + (" *" if pantalla["sensible"] else ""))
            celda.font = Font(name="Satoshi", size=8, bold=True)
            celda.alignment = Alignment(textRotation=60, vertical="bottom",
                                        horizontal="center")
            celda.fill = PatternFill("solid", fgColor=ARENA)
            celda.border = BORDE
            if hoja.column_dimensions[get_column_letter(indice)].width in (None, 0):
                hoja.column_dimensions[get_column_letter(indice)].width = 11
        hoja.row_dimensions[fila].height = 104
        fila += 1

        for perfil in m["filas"]:
            celda = hoja.cell(row=fila, column=1, value=perfil["perfil"])
            celda.font = Font(name="Satoshi", size=9, bold=perfil["privilegiado"])
            celda.border = BORDE
            for indice, (acceso, pantalla) in enumerate(
                    zip(perfil["accesos"], m["pantallas"]), start=2):
                marca = {"lectura": "L", "escritura": "E"}.get(acceso["nivel"], "")
                valor = hoja.cell(row=fila, column=indice, value=marca)
                valor.font = Font(name="Satoshi", size=9,
                                  bold=acceso["nivel"] == "escritura")
                valor.alignment = Alignment(horizontal="center", vertical="center")
                valor.border = BORDE
                if acceso["nivel"] == "escritura" and pantalla["sensible"]:
                    valor.fill = PatternFill("solid", fgColor=ROJO_SUAVE)
                elif acceso["nivel"] == "escritura":
                    valor.fill = PatternFill("solid", fgColor="FFFDF6E3")
            fila += 1

        r = m["resumen"]
        nota = hoja.cell(row=fila, column=1, value=(
            f"Cobertura {r['cobertura_pct']} % · {r['pantallas_sensibles']} pantalla(s) "
            f"sensible(s) · {r['escrituras_sobre_sensibles']} escritura(s) sobre sensibles"
        ))
        nota.font = Font(name="Satoshi", size=8, italic=True, color="FF6B6B6B")
        fila += 3


def generar(db: Session) -> bytes:
    """El libro completo, en memoria."""
    entidad = cfg.leer(db, "entidad", "la entidad")
    libro = Workbook()
    _hoja_matriz(libro, db, entidad)
    _hoja_permisos(libro, db, entidad)
    _hoja_excepciones(libro, db, entidad)
    _hoja_mapeo(libro, db, entidad)

    memoria = io.BytesIO()
    blindar_libro(libro)  # neutraliza inyección de fórmulas (CWE-1236)
    libro.save(memoria)
    return memoria.getvalue()
