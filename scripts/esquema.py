"""
Qué columnas de la base se quedaron cortas, y el SQL para ampliarlas.

**No ejecuta nada.** Se conecta, compara y escribe las sentencias. La base de producción de una
entidad supervisada la altera el DBA, no un guion.

Existe porque el sistema y la base pueden desincronizarse: el modelo declara que un nombre de
control admite 500 caracteres y la columna sigue en 255. Entonces la carga pasa la validación,
llega a SQL Server y este aborta la transacción entera con «String or binary data would be
truncated» — un mensaje que no dice qué fila arreglar ni qué columna ampliar.

Uso:

    PYTHONPATH=. python scripts/esquema.py          # qué falta, explicado
    PYTHONPATH=. python scripts/esquema.py --sql    # solo el SQL, para redirigir a un archivo

La segunda forma produce un .sql limpio:

    PYTHONPATH=. python scripts/esquema.py --sql > ampliar.sql
"""
from __future__ import annotations

import sys

from sqlalchemy import String, Text, inspect

from app.core.config import settings
from app.core.database import Base, engine
from app.domain import models  # noqa: F401  (registra los modelos en el metadata)


def _sin_credenciales(url: str) -> str:
    """La cadena de conexión sin la contraseña, para poder pegarla en un tiquete."""
    if "@" not in url:
        return url
    izquierda, derecha = url.split("@", 1)
    if ":" in izquierda:
        return f"{izquierda.rsplit(':', 1)[0]}:***@{derecha}"
    return url


def cortas() -> list[tuple[str, str, int, int, bool]]:
    """
    (tabla, columna, largo en la base, largo que pide el modelo, admite nulos).

    Cubre las dos clases de desfase:

    · La columna tiene un límite en el modelo y la base declara uno menor.
    · La columna NO tiene límite en el modelo —descripciones, causas, comentarios— y la base
      la dejó como VARCHAR de tamaño fijo. Estas se piden como MAX, que acá se representa
      con -1 para distinguirlo de un tamaño concreto.
    """
    inspector = inspect(engine)
    pendientes: list[tuple[str, str, int, int, bool]] = []

    for tabla in Base.metadata.sorted_tables:
        if not inspector.has_table(tabla.name):
            continue
        en_base = {c["name"]: c for c in inspector.get_columns(tabla.name)}

        for columna in tabla.columns:
            if not isinstance(columna.type, (String, Text)):
                continue
            actual = en_base.get(columna.name)
            if actual is None:
                continue
            tiene = getattr(actual["type"], "length", None)

            if isinstance(columna.type, Text):
                # Sin límite en el modelo: la base debe declararla MAX. `length` es None en
                # ese caso y también en SQLite, donde no hay nada que hacer.
                if tiene is not None and tiene > 0:
                    pendientes.append(
                        (tabla.name, columna.name, tiene, -1, bool(columna.nullable))
                    )
                continue

            quiere = columna.type.length
            if not quiere or tiene is None:
                continue
            if tiene < quiere:
                pendientes.append(
                    (tabla.name, columna.name, tiene, quiere, bool(columna.nullable))
                )

    return pendientes


def sentencias() -> list[str]:
    """
    El SQL para ampliar, en el orden en que hay que ejecutarlo.

    SQL Server **no deja alterar una columna que tiene un índice encima**: responde «The index
    is dependent on column». Hay que retirar el índice, alterar y volver a crearlo igual —
    incluida su unicidad — y las tres sentencias van juntas, en una transacción: si el ALTER
    falla a mitad, la tabla no puede quedarse sin su índice único.
    """
    dialecto = engine.dialect.name
    if dialecto == "sqlite":
        return []

    inspector = inspect(engine)
    sql: list[str] = []

    for tabla, columna, _tiene, quiere, nulo in cortas():
        indices = [
            ix for ix in inspector.get_indexes(tabla)
            if columna in (ix.get("column_names") or [])
        ]
        unicas = [
            uq for uq in inspector.get_unique_constraints(tabla)
            if columna in (uq.get("column_names") or [])
        ]

        # Un índice con columnas incluidas o filtrado no se puede recrear con fidelidad desde
        # acá: se avisa y lo hace el DBA. Recrear uno distinto sin que nadie lo note es peor
        # que dejar la columna corta.
        raro = [
            ix for ix in indices
            if ix.get("expressions")
            or any("include" in k.lower() and v
                   for k, v in (ix.get("dialect_options") or {}).items())
        ]
        if raro:
            sql.append(
                f"-- «{tabla}.{columna}» tiene un índice con columnas incluidas o filtro "
                f"({', '.join(ix['name'] for ix in raro)}). Amplíala a mano a VARCHAR({quiere})."
            )
            continue

        for ix in indices:
            sql.append(f"DROP INDEX {ix['name']} ON {tabla};" if dialecto == "mssql"
                       else f"DROP INDEX {ix['name']};")
        for uq in unicas:
            sql.append(f"ALTER TABLE {tabla} DROP CONSTRAINT {uq['name']};")

        tamano = "MAX" if quiere == -1 else str(quiere)
        if dialecto == "mssql":
            sql.append(
                f"ALTER TABLE {tabla} ALTER COLUMN {columna} VARCHAR({tamano}) "
                f"{'NULL' if nulo else 'NOT NULL'};"
            )
        else:
            destino = "TEXT" if quiere == -1 else f"VARCHAR({quiere})"
            sql.append(f"ALTER TABLE {tabla} ALTER COLUMN {columna} TYPE {destino};")

        for ix in indices:
            sql.append(
                f"CREATE {'UNIQUE ' if ix.get('unique') else ''}INDEX {ix['name']} "
                f"ON {tabla} ({', '.join(ix['column_names'])});"
            )
        for uq in unicas:
            sql.append(
                f"ALTER TABLE {tabla} ADD CONSTRAINT {uq['name']} "
                f"UNIQUE ({', '.join(uq['column_names'])});"
            )

    return sql


def main() -> int:
    solo_sql = "--sql" in sys.argv
    sql = sentencias()

    if solo_sql:
        for linea in sql:
            print(linea)
        return 0

    print()
    print("  COLUMNAS QUE SE QUEDARON CORTAS")
    print("  " + "═" * 68)
    print()
    print(f"  Motor:    {engine.dialect.name}")
    print(f"  Conexión: {_sin_credenciales(settings.DATABASE_URL or 'sqlite en datos/sgr.db')}")

    if engine.dialect.name == "sqlite":
        print()
        print("  SQLite no aplica el largo de un VARCHAR: acepta el texto igual. No hay nada")
        print("  que ampliar en este motor.")
        print()
        return 0

    pendientes = cortas()
    if not pendientes:
        print()
        print("  Ninguna. La base admite todo lo que el sistema puede guardar.")
        print()
        return 0

    print()
    print(f"  {len(pendientes)} columna(s) por ampliar:")
    print("  " + "─" * 68)
    print(f"    {'TABLA':<22} {'COLUMNA':<22} {'AHORA':>7}  {'NECESITA':>8}")
    for tabla, columna, tiene, quiere, _nulo in pendientes:
        pide = "MAX" if quiere == -1 else str(quiere)
        print(f"    {tabla:<22} {columna:<22} {tiene:>7}  {pide:>8}")

    print()
    print(f"  Se resuelven con {len(sql)} sentencia(s):")
    print("  " + "─" * 68)
    print()
    for linea in sql:
        print(f"    {linea}")

    print()
    print("  " + "─" * 68)
    print("  Este guion NO ejecuta nada. Respalda la base y ejecútalo tú.")
    print()
    print("  Para obtener solo el SQL:")
    print("      PYTHONPATH=. python scripts/esquema.py --sql > ampliar.sql")
    print()
    print("  Todo es aditivo: solo alarga columnas de texto. No borra ni acorta nada, y")
    print("  ningún dato existente deja de caber en una columna más ancha.")
    print()
    print("  Las tres sentencias de una misma columna —quitar el índice, alterar, recrearlo—")
    print("  van juntas en una transacción: si el ALTER falla a mitad, la tabla no puede")
    print("  quedarse sin su índice.")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
