"""
Aplicar los cambios de esquema pendientes, ahora y a la vista.

El sistema los aplica solo al arrancar. Este guion existe para lo otro: **verlos antes**.

En una entidad supervisada, un cambio de esquema en producción no se ejecuta porque un servicio
lo haga al levantarse. Se revisa, se respalda, se aplica y se comprueba. Esto cubre los cuatro
pasos, y en ese orden.

Uso:

    PYTHONPATH=. python scripts/aplicar_esquema.py              # solo mira y reporta
    PYTHONPATH=. python scripts/aplicar_esquema.py --sql        # imprime el SQL, no ejecuta
    PYTHONPATH=. python scripts/aplicar_esquema.py --aplicar    # ejecuta

Sin argumentos NO toca nada. Es deliberado: el modo que se escribe por costumbre debe ser el
que no puede romper nada.
"""
from __future__ import annotations

import sys

from sqlalchemy import String, Text, inspect

from app.core.config import settings
from app.core.database import Base, engine
from app.core.migraciones import (
    COLUMNAS_NUEVAS, INDICES_NUEVOS, RELLENOS, _clausula_agregar,
)
from app.domain import models  # noqa: F401  (registra los modelos en el metadata)


def titulo(texto: str) -> None:
    print(f"\n  {texto}")
    print("  " + "─" * 70)


def _sin_credenciales(url: str) -> str:
    """La cadena de conexión sin la contraseña, para poder pegarla en un tiquete."""
    if "@" not in url:
        return url
    izquierda, derecha = url.split("@", 1)
    if ":" in izquierda:
        esquema = izquierda.rsplit(":", 1)[0]
        return f"{esquema}:***@{derecha}"
    return url


def columnas_faltantes(inspector) -> list[tuple[str, str, str]]:
    """(tabla, columna, definición) de lo que hay que agregar."""
    dialecto = engine.dialect.name
    faltan = []
    for tabla, columnas in COLUMNAS_NUEVAS.items():
        if not inspector.has_table(tabla):
            continue
        existentes = {c["name"] for c in inspector.get_columns(tabla)}
        for columna, tipos in columnas.items():
            if columna in existentes:
                continue
            definicion = tipos.get(dialecto)
            if definicion:
                faltan.append((tabla, columna, definicion))
    return faltan


def columnas_estrechas(inspector) -> list[tuple[str, str, int, int]]:
    """(tabla, columna, largo actual, largo que pide el modelo)."""
    if engine.dialect.name == "sqlite":
        # SQLite no aplica el largo de un VARCHAR: no hay nada que ampliar.
        return []
    estrechas = []
    for tabla in Base.metadata.sorted_tables:
        if not inspector.has_table(tabla.name):
            continue
        actuales = {c["name"]: c for c in inspector.get_columns(tabla.name)}
        for columna in tabla.columns:
            if not isinstance(columna.type, String) or isinstance(columna.type, Text):
                continue
            quiere = columna.type.length
            en_base = actuales.get(columna.name)
            if not quiere or en_base is None:
                continue
            tiene = getattr(en_base["type"], "length", None)
            if tiene is not None and tiene < quiere:
                estrechas.append((tabla.name, columna.name, tiene, quiere))
    return estrechas


def indices_faltantes(inspector) -> list[tuple[str, str, list[str]]]:
    faltan = []
    for tabla, indices in INDICES_NUEVOS.items():
        if not inspector.has_table(tabla):
            continue
        existentes = {i["name"] for i in inspector.get_indexes(tabla)}
        columnas = {c["name"] for c in inspector.get_columns(tabla)}
        for nombre, cols in indices.items():
            if nombre not in existentes and set(cols) <= columnas:
                faltan.append((tabla, nombre, cols))
    return faltan


def sentencias(inspector) -> list[str]:
    """El SQL exacto, en el orden en que hay que ejecutarlo."""
    dialecto = engine.dialect.name
    sql: list[str] = []

    for tabla, columna, definicion in columnas_faltantes(inspector):
        sql.append(
            f"ALTER TABLE {tabla} {_clausula_agregar(dialecto)} {columna} {definicion};"
        )

    # La ampliación puede necesitar retirar y recrear índices: se pide el plan completo, no
    # solo el ALTER, para que lo que se imprime sea exactamente lo que se ejecutaría.
    from app.core.migraciones import _plan_de_ampliacion

    for tabla, columna, _tiene, quiere in columnas_estrechas(inspector):
        nulo = True
        for t in Base.metadata.sorted_tables:
            if t.name == tabla:
                nulo = t.columns[columna].nullable
        plan = _plan_de_ampliacion(
            dialecto, tabla, columna, quiere, nulo,
            inspector.get_indexes(tabla), inspector.get_unique_constraints(tabla),
        )
        if plan is None:
            sql.append(
                f"-- «{tabla}.{columna}» tiene un índice que no se puede recrear con "
                f"fidelidad. Amplíala a mano a VARCHAR({quiere})."
            )
        else:
            sql.extend(s + ";" for s in plan)

    # Los rellenos van DESPUÉS de crear la columna que traducen.
    nuevas = {f"{t}.{c}" for t, c, _ in columnas_faltantes(inspector)}
    for relleno in RELLENOS:
        if f"{relleno['tabla']}.{relleno['disparada_por']}" in nuevas:
            sql.append((relleno.get(f"sql_{dialecto}") or relleno["sql"]) + ";")

    for tabla, nombre, cols in indices_faltantes(inspector):
        sql.append(f"CREATE INDEX {nombre} ON {tabla} ({', '.join(cols)});")

    return sql


def main() -> int:
    modo_sql = "--sql" in sys.argv
    aplicar = "--aplicar" in sys.argv

    print()
    print("  CAMBIOS DE ESQUEMA PENDIENTES")
    print("  " + "═" * 70)

    inspector = inspect(engine)
    print(f"\n  Motor:    {engine.dialect.name}")
    print(f"  Conexión: {_sin_credenciales(settings.DATABASE_URL or 'sqlite en datos/sgr.db')}")

    nuevas = columnas_faltantes(inspector)
    estrechas = columnas_estrechas(inspector)
    indices = indices_faltantes(inspector)
    sql = sentencias(inspector)

    if not sql:
        print("\n  No hay nada pendiente: el esquema ya está al día.\n")
        return 0

    titulo(f"1 · Columnas nuevas ({len(nuevas)})")
    for tabla, columna, definicion in nuevas:
        print(f"    {tabla}.{columna}  →  {definicion}")
    if not nuevas:
        print("    ninguna")

    titulo(f"2 · Columnas que se quedaron cortas ({len(estrechas)})")
    for tabla, columna, tiene, quiere in estrechas:
        print(f"    {tabla}.{columna}  {tiene} → {quiere} caracteres")
    if not estrechas:
        print("    ninguna")

    titulo(f"3 · Índices por crear ({len(indices)})")
    for _tabla, nombre, cols in indices:
        print(f"    {nombre}  ({', '.join(cols)})")
    if not indices:
        print("    ninguno")

    if modo_sql:
        titulo("SQL exacto")
        print()
        for s in sql:
            print(f"  {s}")
        print()
        print("  Ejecútalo tú si prefieres no darle permiso ALTER al usuario del sistema.")
        print()
        return 0

    if not aplicar:
        print()
        print("  " + "─" * 70)
        print("  No se aplicó nada. Esto solo mira.")
        print()
        print("  Para ver el SQL:   PYTHONPATH=. python scripts/aplicar_esquema.py --sql")
        print("  Para aplicarlo:    PYTHONPATH=. python scripts/aplicar_esquema.py --aplicar")
        print()
        print("  RESPALDA LA BASE ANTES. Todo esto es aditivo y reversible, pero un cambio de")
        print("  esquema sin respaldo previo no se hace en una entidad supervisada.")
        print()
        return 0

    # ── Aplicar ──────────────────────────────────────────────────────────────
    titulo("Aplicando")
    from app.core.migraciones import (
        ampliar_columnas, aplicar_rellenos, asegurar_columnas, asegurar_indices,
    )

    agregadas = asegurar_columnas(engine)
    for x in agregadas:
        print(f"    ✓ columna agregada    {x}")

    ampliadas = ampliar_columnas(engine)
    for x in ampliadas:
        print(f"    ✓ columna ampliada    {x}")

    rellenados = aplicar_rellenos(engine, agregadas)
    for x in rellenados:
        print(f"    ✓ datos traducidos    {x}")

    creados = asegurar_indices(engine)
    for x in creados:
        print(f"    ✓ índice creado       {x}")

    # Se vuelve a mirar: lo que no quedó resuelto tiene que verse ahora, no en la primera
    # consulta que falle mañana.
    restante = sentencias(inspect(engine))
    print()
    if restante:
        print(f"  Quedan {len(restante)} sentencia(s) sin aplicar:")
        for s in restante:
            print(f"    {s}")
        print()
        print("  Suele significar que el usuario de la base no tiene permiso ALTER. Pásale el")
        print("  SQL de arriba al DBA: «--sql» lo imprime completo.")
        print()
        return 1

    print("  El esquema quedó al día. Vuelve a respaldar antes de seguir trabajando.")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
