"""
Repara las áreas cuya línea de defensa quedó guardada como texto.

Por qué hace falta
──────────────────
`linea_defensa` es un número: 1, 2 o 3. Un guion de carga escribió el nombre —«Primera»— y
SQLite lo aceptó sin protestar, porque no aplica los tipos que declara la columna. El error
aparece después, al serializar la respuesta de /api/areas, y tumba TODA pantalla que liste
áreas: riesgos, procesos, catálogos.

Es el patrón incómodo de SQLite: guarda cualquier cosa y el sistema se entera tarde y lejos
del sitio donde se rompió.

Se corre así, con el sistema detenido:

    PYTHONPATH=. python scripts/reparar_areas.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402

# Cómo se traduce cada nombre a su número. Se aceptan las formas que alguien pudo escribir.
EQUIVALENCIAS = {
    "primera": 1, "primera línea": 1, "primera linea": 1, "1a": 1, "i": 1,
    "segunda": 2, "segunda línea": 2, "segunda linea": 2, "2a": 2, "ii": 2,
    "tercera": 3, "tercera línea": 3, "tercera linea": 3, "3a": 3, "iii": 3,
}


def main() -> int:
    print()
    print("  REPARACIÓN DE LA LÍNEA DE DEFENSA DE LAS ÁREAS")
    print("  " + "─" * 62)
    print()

    with engine.begin() as conexion:
        filas = conexion.execute(
            text("SELECT id, codigo, nombre, linea_defensa FROM area")
        ).fetchall()

        malas = []
        for fila in filas:
            valor = fila[3]
            if isinstance(valor, int) or (isinstance(valor, str) and valor.strip().isdigit()):
                continue
            malas.append(fila)

        if not malas:
            print("  No hay nada que reparar: todas las áreas tienen un número.")
            print()
            return 0

        for fila in malas:
            texto_ = str(fila[3] or "").strip().lower()
            numero = EQUIVALENCIAS.get(texto_)
            if numero is None:
                # No se adivina: se deja en 1 y se dice, para que alguien lo revise. Inventar
                # una línea de defensa cambia quién responde por un área.
                numero = 1
                print(f"    ! {fila[1]} — {fila[2]}: «{fila[3]}» no se reconoce. Se pone 1; "
                      f"revísalo en Administración → Áreas.")
            else:
                print(f"    ✓ {fila[1]} — {fila[2]}: «{fila[3]}» → {numero}")
            conexion.execute(
                text("UPDATE area SET linea_defensa = :n WHERE id = :i"),
                {"n": numero, "i": fila[0]},
            )

    print()
    print(f"  {len(malas)} área(s) reparada(s). Ya puedes arrancar el sistema.")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
