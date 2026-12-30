"""
Copia el contenido de una base a otra: de SQLite a SQL Server, o entre dos cualesquiera.

El sistema usa SQLAlchemy, así que cambiar de motor es cambiar `DATABASE_URL`. Lo que no cambia
solo es **lo que ya está registrado**: este guion lo lleva de una base a la otra.

## Cómo se usa

    # 1 · Con el sistema DETENIDO, se comprueba que la base destino responde
    PYTHONPATH=. python scripts/migrar_base.py --destino "mssql+pyodbc://..." --revisar

    # 2 · Se copia
    PYTHONPATH=. python scripts/migrar_base.py --destino "mssql+pyodbc://..." --aplicar

    # 3 · Se apunta el sistema a la base nueva, en el .env
    DATABASE_URL=mssql+pyodbc://...

El origen es la base que el `.env` tenga configurada, así que normalmente no hace falta indicarlo.

## Lo que hace y lo que no

**Crea el esquema en el destino** con las mismas definiciones del sistema, así que no hay que
escribir DDL a mano ni mantener dos versiones del modelo.

**Copia respetando el orden de dependencias**: primero las tablas a las que otras apuntan. Sin ese
orden, una clave foránea fallaría y la copia quedaría a medias.

**Conserva los identificadores.** Es imprescindible: la matriz, las asignaciones y las evidencias
apuntan a registros por su identificador, y renumerarlos rompería todas esas referencias.

**No copia los archivos de evidencia.** Viven en `datos/evidencias/` y no en la base; hay que
copiar esa carpeta al servidor nuevo por separado. El guion lo recuerda al terminar.

**No migra al revés de forma incremental.** Es una copia completa a un destino vacío: si el destino
ya tiene datos, se detiene en lugar de mezclar dos bases, que es la forma más rápida de terminar
con registros duplicados y nadie sabiendo cuáles son buenos.
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.domain.models import Base

# Se importa el módulo entero para que todos los modelos queden registrados en los metadatos
from app.domain import models  # noqa: F401


def _tablas_en_orden() -> list:
    """
    Las tablas ordenadas por dependencia: primero las referenciadas.

    SQLAlchemy ya calcula ese orden, y usarlo evita el error clásico de insertar una fila cuya
    clave foránea apunta a algo que todavía no existe.
    """
    return list(Base.metadata.sorted_tables)


def revisar(destino: str) -> int:
    """Comprueba que el destino responde y está vacío, sin escribir nada."""
    print(f"\n  Origen : {settings.DATABASE_URL.split('://')[0]}://…")
    print(f"  Destino: {destino.split('://')[0]}://…\n")

    try:
        motor = create_engine(destino, future=True)
        with motor.connect() as conexion:
            conexion.execute(select(1))
    except Exception as error:  # noqa: BLE001
        print("  ✗ No se pudo conectar al destino.")
        print(f"    {type(error).__name__}: {str(error)[:220]}")
        print("\n  Revisa, en este orden:")
        print("    · Que el servidor acepte conexiones desde esta máquina (firewall, puerto 1433)")
        print("    · Que la cadena incluya el driver: ?driver=ODBC+Driver+18+for+SQL+Server")
        print("    · Que el usuario tenga permiso para crear tablas en esa base")
        print("    · Que el paquete del driver esté instalado: pip install pyodbc")
        return 1

    print("  ✓ El destino responde.")

    inspector = inspect(motor)
    existentes = set(inspector.get_table_names())
    nuestras = {t.name for t in _tablas_en_orden()}
    coinciden = existentes & nuestras

    origen = create_engine(settings.DATABASE_URL, future=True)
    with Session(origen) as sesion:
        conteos = {}
        for tabla in _tablas_en_orden():
            try:
                conteos[tabla.name] = sesion.execute(
                    select(func.count()).select_from(tabla)
                ).scalar_one()
            except Exception:  # noqa: BLE001
                conteos[tabla.name] = None

    total = sum(v for v in conteos.values() if v)
    print(f"  {len(nuestras)} tabla(s) del sistema · {total} registro(s) en el origen\n")
    for nombre, cuantos in conteos.items():
        if cuantos:
            print(f"    {nombre:26} {cuantos}")

    if coinciden:
        print(f"\n  ✗ El destino ya tiene {len(coinciden)} tabla(s) del sistema.")
        print("    La copia se detiene ahí: mezclar dos bases es la forma más rápida de terminar")
        print("    con registros duplicados y nadie sabiendo cuáles son buenos.")
        print("    Usa una base vacía, o vacíala antes si estás seguro de que no hace falta.")
        return 1

    print("\n  ✓ El destino está vacío. Se puede copiar con --aplicar.")
    return 0


def aplicar(destino: str) -> int:
    """Crea el esquema en el destino y copia todos los registros."""
    if revisar(destino) != 0:
        return 1

    motor_origen = create_engine(settings.DATABASE_URL, future=True)
    motor_destino = create_engine(destino, future=True)

    print("\n  Creando el esquema en el destino…")
    Base.metadata.create_all(motor_destino)
    print("  ✓ Esquema creado.")

    print("\n  Copiando registros…")
    copiados = 0
    with motor_origen.connect() as leer, motor_destino.begin() as escribir:
        for tabla in _tablas_en_orden():
            filas = [dict(f._mapping) for f in leer.execute(select(tabla))]
            if not filas:
                continue
            # Se insertan en bloques: una sentencia por fila sobre una red hace la copia
            # innecesariamente lenta cuando hay miles de registros.
            for inicio in range(0, len(filas), 500):
                escribir.execute(tabla.insert(), filas[inicio:inicio + 500])
            copiados += len(filas)
            print(f"    {tabla.name:26} {len(filas)}")

    print(f"\n  ✓ Se copiaron {copiados} registro(s).")
    print("\n  Falta por hacer, y el guion no puede hacerlo:")
    print("    1. Copiar la carpeta datos/evidencias/ al servidor nuevo. Los archivos adjuntos")
    print("       viven ahí, no en la base: sin ellos, las evidencias quedan referenciadas y")
    print("       ausentes.")
    print("    2. Copiar datos/apariencia/ si personalizaste el logo.")
    print("    3. Cambiar DATABASE_URL en el .env y volver a arrancar.")
    print("    4. Conservar el MISMO SECRET_KEY: es la pimienta de los hashes de contraseña, y")
    print("       con otro valor ninguna contraseña existente volvería a validar.")
    print("    5. Ejecutar scripts/verificar.py contra la base nueva antes de dar por buena la")
    print("       migración.")
    return 0


def main() -> int:
    analizador = argparse.ArgumentParser(
        description="Copia el contenido del sistema a otra base de datos.",
    )
    analizador.add_argument("--destino", required=True,
                            help="URL de la base destino, en formato SQLAlchemy")
    grupo = analizador.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--revisar", action="store_true",
                       help="Solo comprueba la conexión y qué se copiaría")
    grupo.add_argument("--aplicar", action="store_true",
                       help="Crea el esquema y copia los registros")
    args = analizador.parse_args()

    print("\n" + "─" * 72)
    print("  MIGRACIÓN DE LA BASE DE DATOS")
    print("─" * 72)
    resultado = revisar(args.destino) if args.revisar else aplicar(args.destino)
    print("─" * 72 + "\n")
    return resultado


if __name__ == "__main__":
    sys.exit(main())
