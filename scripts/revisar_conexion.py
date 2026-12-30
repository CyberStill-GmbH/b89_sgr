"""
Dice a qué base de datos está conectado el sistema, y por qué.

Existe porque «el sistema no usa la base nueva» es un síntoma con cinco causas posibles, y sin
mirar dentro no se distinguen: falta la línea en el `.env`, está escrita en el archivo de ejemplo
en lugar del real, tiene un error de sintaxis, falta el conector, o el servidor no responde.

    PYTHONPATH=. python scripts/revisar_conexion.py

No escribe nada: solo mira y explica.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _titulo(texto: str) -> None:
    print(f"\n── {texto} " + "─" * max(0, 68 - len(texto)))


def main() -> int:
    print("\n" + "═" * 72)
    print("  ¿A QUÉ BASE DE DATOS ESTÁ CONECTADO EL SISTEMA?")
    print("═" * 72)

    # ── 1 · El archivo de configuración ─────────────────────────────────────
    _titulo("El archivo de configuración")
    env = RAIZ / ".env"
    ejemplo = RAIZ / ".env.example"

    if not env.exists():
        print(f"  ✗ No existe {env}")
        print("\n    El sistema está usando los valores de fábrica, y el de fábrica es SQLite.")
        print("    Crea el archivo copiando el ejemplo:")
        print("      cp .env.example .env")
        print("    y añade dentro la línea DATABASE_URL con tu servidor.")
        return 1

    texto = env.read_text(encoding="utf-8", errors="replace")
    activas = [
        l for l in texto.splitlines()
        if l.strip().startswith("DATABASE_URL")
    ]
    print(f"  ✓ {env}")

    if not activas:
        print("\n  ✗ El archivo NO tiene ninguna línea DATABASE_URL activa.")
        comentadas = [
            l for l in texto.splitlines()
            if "DATABASE_URL" in l and l.strip().startswith("#")
        ]
        if comentadas:
            print(f"    Hay {len(comentadas)} línea(s) comentada(s) con DATABASE_URL. Una línea")
            print("    que empieza con # es un comentario: no configura nada.")
            print("\n    Descoméntala quitando el #, o añade la tuya al final del archivo:")
        else:
            print("\n    Añádela al final del archivo:")
        print("      DATABASE_URL=mssql+pyodbc://usuario:clave@servidor:1433/BASE"
              "?driver=ODBC+Driver+18+for+SQL+Server")
        if ejemplo.exists() and "DATABASE_URL" in ejemplo.read_text(errors="replace"):
            print("\n    Ojo con un error frecuente: editar .env.example en lugar de .env.")
            print("    El sistema lee .env; el ejemplo solo sirve de plantilla.")
        return 1

    if len(activas) > 1:
        print(f"\n  ⚠ Hay {len(activas)} líneas DATABASE_URL activas. Manda la ÚLTIMA;")
        print("    las anteriores no hacen nada y confunden a quien revise el archivo.")

    # ── 2 · Qué valor quedó vigente ─────────────────────────────────────────
    _titulo("El valor vigente")
    if "DATABASE_URL" in os.environ:
        print("  ⚠ La variable DATABASE_URL también está en el entorno del sistema operativo.")
        print("    Esa manda sobre el archivo .env, así que el archivo podría no aplicarse.")

    from app.core.config import settings

    url = settings.DATABASE_URL
    motor = url.split("://")[0] if "://" in url else "?"
    # No se imprime la contraseña: este resultado se pega en correos y tiquetes.
    visible = url
    if "@" in url and "://" in url:
        esquema, resto = url.split("://", 1)
        credenciales, servidor = resto.split("@", 1)
        if ":" in credenciales:
            usuario = credenciales.split(":", 1)[0]
            visible = f"{esquema}://{usuario}:••••••@{servidor}"

    print(f"  motor : {motor}")
    print(f"  cadena: {visible}")

    NOMBRES = {
        "sqlite": "SQLite (un archivo local)",
        "mssql+pyodbc": "SQL Server, por ODBC",
        "mssql": "SQL Server",
        "postgresql+psycopg": "PostgreSQL",
        "postgresql": "PostgreSQL",
    }
    print(f"  es    : {NOMBRES.get(motor, motor)}")

    if motor.startswith("sqlite"):
        print("\n  ✗ Sigue en SQLite.")
        print("    La línea DATABASE_URL del .env no está apuntando al servidor. Revisa que no")
        print("    empiece con #, que no haya otra línea DATABASE_URL más abajo, y que la")
        print("    variable no esté definida en el entorno del sistema.")
        return 1

    # ── 3 · El conector ─────────────────────────────────────────────────────
    _titulo("El conector")
    paquete = {"mssql+pyodbc": "pyodbc", "mssql": "pyodbc",
               "postgresql+psycopg": "psycopg"}.get(motor)
    if paquete:
        try:
            modulo = __import__(paquete)
            print(f"  ✓ {paquete} instalado"
                  + (f" ({modulo.version})" if hasattr(modulo, "version") else ""))
            if paquete == "pyodbc":
                drivers = modulo.drivers()
                sql = [d for d in drivers if "SQL Server" in d]
                if sql:
                    print(f"  ✓ drivers ODBC para SQL Server: {', '.join(sql)}")
                else:
                    print("  ✗ No hay ningún driver ODBC para SQL Server instalado.")
                    print(f"    Los que hay: {', '.join(drivers) or 'ninguno'}")
                    print("    Hace falta «ODBC Driver 18 for SQL Server», que se instala en el")
                    print("    sistema operativo y no con pip.")
                    return 1
                if "driver=" not in url.lower():
                    print("\n  ⚠ La cadena no indica el driver. Añade al final:")
                    print("      ?driver=ODBC+Driver+18+for+SQL+Server")
        except ImportError:
            print(f"  ✗ Falta el paquete «{paquete}».")
            print(f"    Instálalo:  pip install {paquete}")
            return 1

    # ── 4 · La conexión ─────────────────────────────────────────────────────
    _titulo("La conexión")
    from sqlalchemy import create_engine, func, inspect, select

    from app.domain import models  # noqa: F401
    from app.domain.models import Base

    try:
        motor_bd = create_engine(url, future=True)
        with motor_bd.connect() as conexion:
            conexion.execute(select(1))
        print("  ✓ El servidor responde.")
    except Exception as error:  # noqa: BLE001
        print("  ✗ No se pudo conectar.")
        print(f"    {type(error).__name__}: {str(error)[:300]}")
        print("\n    Revisa, en este orden:")
        print("      · Que el servidor y el puerto sean los correctos")
        print("      · Que el firewall permita el 1433 desde este equipo")
        print("      · Que el usuario y la clave sean válidos")
        print("      · Si el certificado es propio: &TrustServerCertificate=yes")
        return 1

    # ── 5 · Qué hay dentro ──────────────────────────────────────────────────
    _titulo("Qué hay en esa base")
    existen = set(inspect(motor_bd).get_table_names())
    esperadas = {t.name for t in Base.metadata.sorted_tables}
    faltan = sorted(esperadas - existen)

    print(f"  tablas del sistema encontradas: {len(esperadas & existen)} de {len(esperadas)}")
    if faltan:
        print(f"  ✗ Faltan {len(faltan)}: {', '.join(faltan[:8])}"
              + ("…" if len(faltan) > 8 else ""))
        print("    Ejecuta 01_esquema.sql, o deja que el sistema las cree al arrancar.")
        return 1

    with motor_bd.connect() as conexion:
        conteos = {}
        for tabla in Base.metadata.sorted_tables:
            conteos[tabla.name] = conexion.execute(
                select(func.count()).select_from(tabla)
            ).scalar_one()

    total = sum(conteos.values())
    print(f"  ✓ Las {len(esperadas)} tablas están. {total} registro(s) en total.")
    con_datos = {k: v for k, v in conteos.items() if v}
    for nombre in ("usuario", "rol", "riesgo", "control", "plan_accion", "auditoria"):
        if nombre in conteos:
            print(f"    {nombre:16} {conteos[nombre]}")

    if not conteos.get("usuario"):
        print("\n  ⚠ No hay ningún usuario. Nadie podrá entrar.")
        print("    Ejecuta 02_datos.sql, o arranca el sistema para que cree la cuenta")
        print("    administradora inicial.")

    print("\n" + "═" * 72)
    print("  ✓ El sistema está configurado contra esa base y responde.")
    print("═" * 72 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
