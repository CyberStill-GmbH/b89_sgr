"""
En qué estado está esta instalación.

Cuando un arreglo «no funciona», hay tres explicaciones posibles y desde fuera se ven igual:
el código no se reemplazó, se reemplazó y no se reinició, o el navegador sigue sirviendo el
archivo viejo de su caché.

Esto las distingue. No cambia nada: mira y reporta.

    PYTHONPATH=. python scripts/revisar_instalacion.py
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def marca(ok: bool) -> str:
    return "✓" if ok else "✗"


def contiene(ruta: str, texto: str) -> bool:
    archivo = RAIZ / ruta
    return archivo.exists() and texto in archivo.read_text(encoding="utf-8")


def main() -> int:
    print()
    print("  ESTADO DE ESTA INSTALACIÓN")
    print("  " + "═" * 68)
    print(f"\n  Carpeta: {RAIZ}")

    # ── 1 · ¿Está el código nuevo en el disco? ───────────────────────────────
    print("\n  1 · Código en el disco")
    print("  " + "─" * 68)

    comprobaciones = [
        ("Corregir una medición (servicio)",
         "app/modules/kri/service.py", "def corregir_medicion"),
        ("Corregir una medición (ruta)",
         "app/modules/kri/router.py", "Corregir el valor de una medición"),
        ("El umbral rojo delimita el tramo rojo",
         "app/domain/models.py", "if valor >= self.umbral_rojo"),
        ("El identificador viaja en la serie",
         "app/modules/kri/service.py", '"id": m.id,'),
        ("Botón «Corregir» en la pantalla",
         "app/static/js/vistas/vigilancia.js", "dialogoCorregirMedicion"),
        ("El indicador no manda el vínculo de cuenta",
         "app/static/js/vistas/vigilancia.js", "conCuenta: false"),
        ("El semáforo se calcula, no se lee de la base",
         "app/modules/kri/service.py", '"estado": kri.semaforo(m.valor)'),
        ("Solo el responsable y el admin registran mediciones",
         "app/modules/kri/router.py", "_exigir_ser_el_responsable"),
        ("El plan puede nacer de un KRI o ser libre",
         "app/modules/planes/service.py", "sin_vinculo"),
        ("Selector de origen en dos pasos",
         "app/static/js/vistas/tratamiento.js", "tipo_origen"),
        ("Servicio de eventos completo",
         "app/modules/eventos/service.py", "SEVERIDADES"),
        ("Paginación en las tablas",
         "app/static/js/ui.js", "filas_por_pagina"),
        ("Filtros por columna en las búsquedas",
         "app/static/js/ui.js", "clave_campo"),
        ("Plantilla de la matriz de accesos",
         "app/modules/importacion/plantillas.py", 'clave="matriz_accesos"'),
        ("Los nombres con tilde se encuentran al importar",
         "app/modules/importacion/lector.py", "casefold()"),
        ("La auditoría se pide por tramos, no entera",
         "app/modules/auditoria/router.py", "desplazamiento"),
        ("Tabla que pagina contra el servidor",
         "app/static/js/ui.js", "cuadroRemoto"),
        ("El indicador tiene nombre y descripción por separado",
         "app/static/js/vistas/vigilancia.js", "Corto y reconocible"),
        ("El cargo del usuario sale del catálogo",
         "app/static/js/vistas/gobierno.js", "function campoCargo"),
        ("La columna del SGR en la matriz se calcula sola",
         "app/modules/accesos/service.py", "def sincronizar_sgr"),
        ("La matriz filtra por cargo y por aplicativo",
         "app/static/js/vistas/matriz_accesos.js", "filtro_aplicativo"),
        ("El importador valida contra el largo REAL de la base",
         "app/modules/importacion/lector.py", "def largos_reales"),
    ]
    faltan_codigo = []
    for descripcion, ruta, texto in comprobaciones:
        ok = contiene(ruta, texto)
        print(f"    {marca(ok)} {descripcion}")
        if not ok:
            faltan_codigo.append(ruta)

    if faltan_codigo:
        print()
        print("    → El código NO está actualizado. Reemplaza las carpetas «app» y «scripts»")
        print("      con las del paquete y vuelve a ejecutar esto.")
        print()
        return 1

    # ── 1b · Archivos que llegaron vacíos ────────────────────────────────────
    print("\n  1b · Archivos de código vacíos")
    print("  " + "─" * 68)

    # Un módulo de 0 bytes no falla al arrancar: falla cuando alguien abre la pantalla que lo
    # usa, y el mensaje que se ve es «No se pudo cargar la pantalla». Pasó con el servicio de
    # eventos, que llegó vacío en un paquete y nadie lo notó hasta usarlo.
    vacios = [
        str(f.relative_to(RAIZ))
        for f in (RAIZ / "app").rglob("*.py")
        if f.stat().st_size == 0 and f.name != "__init__.py"
    ]
    if vacios:
        print(f"    ✗ {len(vacios)} archivo(s) de 0 bytes:")
        for v in vacios:
            print(f"        {v}")
        print()
        print("      → Un módulo vacío no impide arrancar: rompe la pantalla que lo usa.")
        print("        Vuelve a copiarlo del paquete.")
        return 1
    print("    ✓ Ningún módulo llegó vacío.")

    # ── 2 · ¿Y en la base? ───────────────────────────────────────────────────
    print("\n  2 · Datos")
    print("  " + "─" * 68)

    from sqlalchemy import select

    from app.core.config import settings
    from app.core.database import SessionLocal
    from app.domain.models import Kri

    print(f"    Base: {settings.DATABASE_URL or 'sqlite en datos/sgr.db'}")
    db = SessionLocal()
    try:
        indicadores = db.execute(select(Kri)).scalars().unique().all()
        desfasadas = [
            (k.codigo, m.periodo, m.valor, m.estado, k.semaforo(m.valor))
            for k in indicadores for m in k.mediciones
            if k.semaforo(m.valor) != m.estado
        ]
        print(f"    Indicadores: {len(indicadores)} · "
              f"Mediciones: {sum(len(k.mediciones) for k in indicadores)}")

        if desfasadas:
            print(f"\n    ✗ {len(desfasadas)} medición(es) con el semáforo de la regla anterior:")
            for codigo, periodo, valor, viejo, nuevo in desfasadas[:10]:
                print(f"        {codigo}  {periodo}  {valor:g}  {viejo} → {nuevo}")
            print()
            print("      La PANTALLA ya muestra el semáforo correcto: se calcula con los")
            print("      umbrales vigentes. Esto es solo la columna guardada, que leen algunos")
            print("      reportes exportados. Para ponerla al día:")
            print("            PYTHONPATH=. python scripts/recalcular_semaforos.py --aplicar")
        else:
            print("    ✓ Todos los semáforos concuerdan con sus umbrales.")
    finally:
        db.close()

    # ── 3 · Lo que no se puede comprobar desde acá ───────────────────────────
    # ── 2b · ¿La base admite lo que el sistema puede guardar? ────────────────
    print("\n  2b · Largo de las columnas de texto")
    print("  " + "─" * 68)
    try:
        from scripts.esquema import cortas

        pendientes = cortas()
        if pendientes:
            print(f"    ✗ {len(pendientes)} columna(s) más cortas en la base que en el sistema:")
            for tabla, columna, tiene, quiere, _n in pendientes[:8]:
                print(f"        {tabla}.{columna}  {tiene} → {quiere}")
            print()
            print("      → Una carga con un texto largo abortará entera en SQL Server. El SQL")
            print("        para arreglarlo:  PYTHONPATH=. python scripts/esquema.py --sql")
        else:
            print("    ✓ La base admite todo lo que el sistema puede guardar.")
    except Exception as exc:  # noqa: BLE001
        print(f"    · No se pudo comprobar: {exc}")

    print("\n  3 · Lo que hay que confirmar a mano")
    print("  " + "─" * 68)
    print("    · ¿Reiniciaste el sistema después de reemplazar los archivos? Python carga el")
    print("      código una vez, al arrancar: sin reinicio sigue corriendo el anterior.")
    print()
    print("    · ¿Recargaste el navegador SIN caché? Los archivos de pantalla se guardan en")
    print("      la caché del navegador. Ctrl+F5 en Windows, Cmd+Shift+R en Mac.")
    print()
    print("    Los tres síntomas —el mismo error, el semáforo en rojo y la falta del botón—")
    print("    aparecen juntos cuando falta alguna de esas dos cosas.")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
