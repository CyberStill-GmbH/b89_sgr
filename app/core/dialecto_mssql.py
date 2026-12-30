"""
Ajustes de tipos para SQL Server, en un solo sitio.

SQLAlchemy traduce `String` a `VARCHAR` y `Text` a `VARCHAR(max)` en SQL Server. Eso **pierde las
tildes y las eñes**: `VARCHAR` guarda un byte por carácter según la página de códigos del servidor,
y si esa página no contempla un carácter, se guarda un interrogante. En un sistema en español, con
nombres como «Créditos» o «Ñandú», eso corrompe los datos en silencio: nada falla, el texto queda
mal.

Escribir el literal con el prefijo `N` al insertar no basta. La conversión ocurre al escribir en la
columna, así que si la columna es `VARCHAR`, el prefijo solo retrasa la pérdida un paso.

Se resuelve acá y no cambiando las ciento cincuenta columnas del modelo, por dos razones. La
primera es que cambiarlas una por una deja la puerta abierta a que la próxima se declare mal. La
segunda es que **el ajuste vale para los dos caminos a la vez**: el que crea las tablas desde la
aplicación y el que genera el script para el DBA. Si solo se corrigiera el generador, los dos
caminos producirían esquemas distintos y nadie se enteraría hasta encontrar datos corruptos.

`DateTime` pasa a `DATETIME2` por precisión: `DATETIME` redondea a incrementos de 3,33
milisegundos, y las marcas de tiempo de la auditoría se guardan con microsegundos.
"""
from __future__ import annotations

from sqlalchemy import DateTime, String, Text
from sqlalchemy.ext.compiler import compiles


@compiles(String, "mssql")
def _texto_unicode(tipo, compilador, **kw) -> str:
    """VARCHAR → NVARCHAR, conservando la longitud declarada."""
    # Text hereda de String, pero tiene su propia regla más abajo: se delega para no duplicar.
    if isinstance(tipo, Text):
        return "NVARCHAR(MAX)"
    if tipo.length is None:
        return "NVARCHAR(MAX)"
    return f"NVARCHAR({tipo.length})"


@compiles(Text, "mssql")
def _texto_largo_unicode(tipo, compilador, **kw) -> str:
    return "NVARCHAR(MAX)"


@compiles(DateTime, "mssql")
def _fecha_hora_precisa(tipo, compilador, **kw) -> str:
    """
    DATETIME → DATETIME2.

    DATETIME redondea a incrementos de 3,33 milisegundos, y la auditoría guarda microsegundos: con
    DATETIME dos asientos del mismo instante podrían quedar con la misma marca y perderse su orden.
    """
    return "DATETIME2"
