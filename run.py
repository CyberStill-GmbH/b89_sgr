"""Lanzador local del SGR.  Uso:  python run.py  [--reload] [--no-browser]"""
from __future__ import annotations

import sys
import webbrowser
from threading import Timer

import uvicorn

from app.core.config import settings


def abrir_navegador() -> None:
    """
    Abre la interfaz del sistema, no la documentación de la API.

    Abría «/docs», que es el mapa completo de rutas y esquemas: útil para desarrollar y
    desconcertante para quien solo quiere usar el sistema.
    """
    try:
        webbrowser.open(f"http://{settings.HOST}:{settings.PORT}/")
    except Exception:  # noqa: BLE001
        pass


def _motor_legible(url: str) -> str:
    """
    Describe la base en una línea, sin exponer la contraseña.

    El motor se nombra por lo que es y no solo con la cadena de conexión: alguien que acaba de
    migrar a un servidor necesita ver de un golpe si el sistema le hizo caso, y una cadena larga
    con el driver al final no se lee de un vistazo. La contraseña se oculta porque esta salida se
    pega en tiquetes y en correos.
    """
    motor = url.split("://")[0] if "://" in url else url
    NOMBRES = {
        "sqlite": "SQLite · archivo local, sin escrituras concurrentes",
        "mssql+pyodbc": "SQL Server",
        "mssql": "SQL Server",
        "postgresql+psycopg": "PostgreSQL",
        "postgresql": "PostgreSQL",
    }
    nombre = NOMBRES.get(motor, motor)

    if motor.startswith("sqlite"):
        archivo = url.split("///")[-1] if "///" in url else url
        return f"{nombre}\n               {archivo}"

    visible = url
    if "@" in url and "://" in url:
        esquema, resto = url.split("://", 1)
        credenciales, servidor = resto.split("@", 1)
        if ":" in credenciales:
            visible = f"{esquema}://{credenciales.split(':', 1)[0]}:••••••@{servidor}"
    return f"{nombre}\n               {visible}"



if __name__ == "__main__":
    print("=" * 74)
    print(f"  {settings.APP_NAME}")
    print(f"  {settings.ENTIDAD}  ·  v{settings.VERSION}")
    print("-" * 74)
    print(f"  Interfaz     http://{settings.HOST}:{settings.PORT}")
    if settings.DOCS_HABILITADAS:
        print(f"  API (docs)   http://{settings.HOST}:{settings.PORT}/docs")
    else:
        print("  API (docs)   desactivada (DOCS_HABILITADAS=false)")
    # El motor se nombra por lo que es, no solo con la cadena de conexión. Alguien que acaba de
    # migrar a un servidor necesita ver de un golpe si el sistema le hizo caso, y una cadena
    # larga con el driver al final no se lee de un vistazo. La contraseña se oculta porque esta
    # salida se pega en tiquetes y en correos.
    print(f"  Base         {_motor_legible(settings.DATABASE_URL)}")
    print("-" * 74)
    print("  Ctrl+C para detener")
    print("=" * 74)

    if "--no-browser" not in sys.argv:
        Timer(2.0, abrir_navegador).start()

    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload="--reload" in sys.argv,
        log_level="debug" if settings.DEBUG else "info",
    )
