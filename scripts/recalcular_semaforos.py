"""
Recalcular el semáforo de las mediciones ya registradas.

El estado de cada medición —Verde, Ámbar, Rojo— se guarda junto al valor, no se calcula al
mostrarlo. Es lo correcto: así una medición conserva el semáforo que tuvo cuando se registró,
aunque después alguien mueva los umbrales, y el histórico sigue contando lo que pasó.

**Ya no hace falta ejecutarlo para que la pantalla acierte.** El semáforo que se muestra se
calcula con los umbrales vigentes, no se lee de la columna. Esto solo pone al día el valor
guardado, que es lo que leen algunos reportes exportados.

Se ejecuta cuando cambia la regla de clasificación o los umbrales de un indicador, para que la
columna no contradiga a la pantalla si alguien la consulta directamente en la base.

Uso:

    PYTHONPATH=. python scripts/recalcular_semaforos.py            # solo mira y reporta
    PYTHONPATH=. python scripts/recalcular_semaforos.py --aplicar  # actualiza

Sin argumentos no toca nada.
"""
from __future__ import annotations

import sys

from sqlalchemy import select

from app.core.database import SessionLocal, engine
from app.domain.models import Kri, MedicionKri


def _hay_base() -> bool:
    """
    Si la base todavía no tiene esquema, este guion no tiene nada que recalcular.

    Sin esta comprobación el guion moría con un volcado de SQLAlchemy —«no such table: kri»—
    que no dice qué hacer. Quien lo corre suele ser un administrador que acaba de instalar el
    sistema, y merece una frase en lugar de una traza.
    """
    from sqlalchemy import inspect

    return inspect(engine).has_table("kri")


def main() -> int:
    if not _hay_base():
        print()
        print("  La base todavía no tiene esquema, así que no hay semáforos que recalcular.")
        print("  Arranca el sistema una vez —python run.py— y vuelve a ejecutar este guion.")
        print()
        return 0

    aplicar = "--aplicar" in sys.argv
    db = SessionLocal()

    try:
        indicadores = db.execute(select(Kri).order_by(Kri.codigo)).scalars().unique().all()

        cambios: list[tuple[str, str, float, str, str]] = []
        for kri in indicadores:
            for medicion in kri.mediciones:
                correcto = kri.semaforo(medicion.valor)
                if correcto != medicion.estado:
                    cambios.append(
                        (kri.codigo, medicion.periodo, medicion.valor,
                         medicion.estado, correcto)
                    )

        print()
        print("  SEMÁFOROS DE LAS MEDICIONES REGISTRADAS")
        print("  " + "═" * 70)
        print()
        print(f"  Indicadores: {len(indicadores)}")
        print(f"  Mediciones:  {sum(len(k.mediciones) for k in indicadores)}")

        if not cambios:
            print()
            print("  Todos los semáforos concuerdan con los umbrales. No hay nada que hacer.")
            print()
            return 0

        print()
        print(f"  {len(cambios)} medición(es) con el semáforo desactualizado:")
        print("  " + "─" * 70)
        print(f"    {'INDICADOR':<12} {'PERIODO':<10} {'VALOR':>10}   {'GUARDADO':<12} CORRECTO")
        for codigo, periodo, valor, viejo, nuevo in cambios:
            print(f"    {codigo:<12} {periodo:<10} {valor:>10.2f}   {viejo:<12} {nuevo}")

        if not aplicar:
            print()
            print("  " + "─" * 70)
            print("  No se cambió nada. Esto solo mira.")
            print()
            print("  Para actualizarlos:")
            print("      PYTHONPATH=. python scripts/recalcular_semaforos.py --aplicar")
            print()
            print("  Afecta al semáforo mostrado y al conteo de «indicadores en rojo» del")
            print("  tablero. No toca los valores medidos ni las fechas.")
            print()
            return 0

        for kri in indicadores:
            for medicion in kri.mediciones:
                correcto = kri.semaforo(medicion.valor)
                if correcto != medicion.estado:
                    medicion.estado = correcto
                    db.add(medicion)
        db.commit()

        print()
        print(f"  {len(cambios)} semáforo(s) actualizado(s).")
        print()
        print("  Los valores medidos y sus fechas no se tocaron: solo la clasificación, que se")
        print("  deriva de ellos y de los umbrales.")
        print()
        return 0

    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
