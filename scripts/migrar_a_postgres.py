"""
Traspasa los datos de SQLite a PostgreSQL.

Qué hace
────────
Crea el esquema en el destino y copia todas las filas, tabla por tabla, en el orden de sus
dependencias. Al final ajusta las secuencias de los identificadores, que es el paso que casi
siempre se olvida: sin él, el primer registro que alguien cree en Postgres choca con un
identificador que ya existe y el sistema parece roto justo al estrenarlo.

NO toca el origen. La base SQLite queda intacta, así que si algo sale mal basta con devolver
DATABASE_URL a donde estaba.

Cómo se usa
───────────
Con el sistema DETENIDO, y con la base de destino ya creada y vacía:

    PYTHONPATH=. python scripts/migrar_a_postgres.py \\
        --origen sqlite:///./datos/sgr_payments.db \\
        --destino postgresql+psycopg://usuario:clave@servidor:5432/sgr_payments

Para ver qué haría sin escribir nada, añade --ensayo.

Después, en el .env de esa instalación:

    DATABASE_URL=postgresql+psycopg://usuario:clave@servidor:5432/sgr_payments

Por qué Postgres
────────────────
La razón que suele darse —que SQLite acepta texto en una columna numérica— es real pero
menor: el sistema ya normaliza eso al arrancar. Las dos que pesan de verdad:

· SQLite serializa las escrituras. Con varias personas trabajando la matriz a la vez aparecen
  bloqueos, y no hay ajuste que lo evite: es cómo está hecho.
· No tiene recuperación a un punto en el tiempo. Cuando una revisión pregunte por la política
  de respaldos de un sistema que sostiene la gestión de riesgos de una entidad supervisada,
  «copiamos el archivo» es una respuesta incómoda.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, func, inspect, select, text  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.domain import models  # noqa: E402,F401  (registra los modelos en el metadata)


def contar(motor, tabla: str) -> int:
    with motor.connect() as conexion:
        return conexion.execute(
            select(func.count()).select_from(text(f'"{tabla}"'))
        ).scalar_one()


def main() -> int:
    analizador = argparse.ArgumentParser(description=__doc__)
    analizador.add_argument("--origen", required=True, help="DATABASE_URL de la base SQLite")
    analizador.add_argument("--destino", required=True, help="DATABASE_URL de PostgreSQL")
    analizador.add_argument("--ensayo", action="store_true",
                            help="Sólo informa: no escribe nada en el destino")
    args = analizador.parse_args()

    print()
    print("  TRASPASO DE DATOS A POSTGRESQL")
    print("  " + "─" * 66)
    print()
    print(f"  Origen:  {args.origen}")
    print(f"  Destino: {args.destino.split('@')[-1]}")
    print()

    origen = create_engine(args.origen)
    destino = create_engine(args.destino)

    # ── Comprobaciones antes de tocar nada ──────────────────────────────────
    inspector_origen = inspect(origen)
    tablas_origen = set(inspector_origen.get_table_names())
    if not tablas_origen:
        print("  El origen no tiene tablas. ¿Es la base correcta?")
        return 1

    # El ensayo NO toca el destino: sirve para ver qué se copiaría antes de tener el servidor
    # a mano, y exigir la conexión lo volvería inútil justo cuando más se usa.
    ya_hay: list[str] = []
    if not args.ensayo:
        try:
            inspector_destino = inspect(destino)
            ya_hay = [
                t.name for t in Base.metadata.sorted_tables
                if inspector_destino.has_table(t.name) and contar(destino, t.name) > 0
            ]
        except Exception as exc:  # noqa: BLE001
            # Un volcado de SQLAlchemy no le dice a nadie qué hacer. Lo que hace falta saber
            # es que no se llegó al servidor, y eso casi siempre es el host, el puerto o que
            # la base no está creada todavía.
            print("  No se pudo conectar con el destino.")
            print()
            print(f"    {type(exc).__name__}: {str(exc).splitlines()[0][:160]}")
            print()
            print("  Comprueba el host y el puerto, que la base exista y esté vacía, y que")
            print("  el usuario tenga permiso para crear tablas. Para ver qué se copiaría")
            print("  sin conectarte todavía, vuelve a ejecutarlo con --ensayo.")
            print()
            return 1

    if ya_hay:
        # Copiar sobre datos existentes duplicaría filas y rompería las claves únicas a medio
        # camino, dejando el destino en un estado peor que vacío.
        print("  El destino YA tiene datos en: " + ", ".join(ya_hay[:8]))
        print()
        print("  Este guion sólo escribe sobre una base vacía. Vacíala o crea otra: copiar")
        print("  encima duplicaría filas y rompería las claves únicas a mitad del traspaso.")
        print()
        return 1

    # ── El esquema ──────────────────────────────────────────────────────────
    if args.ensayo:
        print("  (ensayo: no se crea el esquema ni se copia nada)")
    else:
        Base.metadata.create_all(bind=destino)
        print("  ✓ esquema creado en el destino")
    print()

    # ── Las filas, en orden de dependencias ─────────────────────────────────
    total = 0
    saltadas: list[str] = []
    for tabla in Base.metadata.sorted_tables:
        if tabla.name not in tablas_origen:
            saltadas.append(tabla.name)
            continue

        with origen.connect() as lectura:
            filas = [dict(f) for f in lectura.execute(
                select(tabla)
            ).mappings().all()]

        if not filas:
            continue
        if args.ensayo:
            print(f"    · {tabla.name:26} {len(filas):>6} fila(s)")
            total += len(filas)
            continue

        # En bloques: una tabla de auditoría con cien mil asientos en una sola sentencia
        # agota la memoria del servidor y falla entera.
        with destino.begin() as escritura:
            for i in range(0, len(filas), 500):
                escritura.execute(tabla.insert(), filas[i:i + 500])
        print(f"    ✓ {tabla.name:26} {len(filas):>6} fila(s)")
        total += len(filas)

    print()
    if saltadas:
        print(f"  {len(saltadas)} tabla(s) no existían en el origen y se crearon vacías.")
        print()

    # ── Las secuencias ──────────────────────────────────────────────────────
    #
    # Postgres lleva un contador propio por cada columna autoincremental. Al insertar filas
    # con su identificador explícito, ese contador NO avanza: se queda en 1. El primer
    # registro que alguien cree después choca con un identificador existente, y el error
    # aparece al estrenar el sistema, que es el peor momento posible.
    if not args.ensayo:
        ajustadas = 0
        with destino.begin() as conexion:
            for tabla in Base.metadata.sorted_tables:
                claves = [c for c in tabla.primary_key.columns if c.autoincrement]
                for columna in claves:
                    conexion.execute(text(
                        f"SELECT setval("
                        f"  pg_get_serial_sequence('{tabla.name}', '{columna.name}'),"
                        f"  COALESCE((SELECT MAX({columna.name}) FROM {tabla.name}), 1),"
                        f"  (SELECT MAX({columna.name}) IS NOT NULL FROM {tabla.name})"
                        f")"
                    ))
                    ajustadas += 1
        print(f"  ✓ {ajustadas} secuencia(s) de identificadores puestas al día")
        print()

    print("  " + "─" * 66)
    print(f"  {total} fila(s) " + ("se copiarían." if args.ensayo else "copiadas."))
    print()
    if not args.ensayo:
        print("  Ahora, en el .env de esta instalación:")
        print(f"      DATABASE_URL={args.destino}")
        print()
        print("  Arranca el sistema y comprueba una pantalla de cada módulo antes de")
        print("  retirar la base SQLite. El archivo original NO se tocó.")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
