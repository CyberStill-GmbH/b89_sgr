"""
Neutralización de inyección de fórmulas en los libros y CSV exportables (CWE-1236).

Un nombre o descripción que un usuario escribe (un riesgo, un control, un evento…) y que
empieza por `= + - @` es interpretado como FÓRMULA por Excel/LibreOffice al abrir el archivo:
`=HYPERLINK`/`=WEBSERVICE` exfiltran datos y, con DDE, se puede llegar a ejecutar comandos en
la estación de quien abre el reporte. El dato debe conservarse tal cual, pero mostrarse como
TEXTO, nunca ejecutarse.

- En XLSX se fuerza el tipo de celda a texto (`data_type="s"`): el valor se preserva exacto y
  Excel lo muestra literal, sin evaluarlo. No deja artefactos visibles.
- En CSV, que no tiene tipos, se antepone un apóstrofo (la mitigación estándar).
"""
from __future__ import annotations

# Caracteres que, al inicio de una celda, disparan la interpretación como fórmula.
_INICIO_PELIGROSO = ("=", "+", "-", "@", "\t", "\r", "\n")


def _es_peligrosa(valor: object) -> bool:
    return isinstance(valor, str) and len(valor) > 0 and valor[0] in _INICIO_PELIGROSO


def neutralizar_csv(valor: object) -> object:
    """Para CSV: antepone un apóstrofo al texto que podría interpretarse como fórmula."""
    if _es_peligrosa(valor):
        return "'" + valor  # type: ignore[operator]
    return valor


def asegurar_texto(celda) -> None:
    """Para openpyxl: fuerza a tipo texto una celda cuyo valor arrancaría una fórmula."""
    if _es_peligrosa(celda.value):
        celda.data_type = "s"


def blindar_libro(libro) -> None:
    """
    Recorre todas las hojas de un libro openpyxl y neutraliza cualquier celda que, por su
    contenido, Excel interpretaría como fórmula. Se llama justo antes de guardar: garantiza
    que ninguna celda inyectada sobreviva, sin tener que recordar envolver cada escritura.
    """
    for hoja in libro.worksheets:
        for fila in hoja.iter_rows():
            for celda in fila:
                asegurar_texto(celda)
