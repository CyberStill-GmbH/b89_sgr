"""
Genera los scripts SQL para crear el esquema y cargar los datos en SQL Server.

Existe porque en la mayoría de las empresas el DBA ejecuta scripts y no deja que una aplicación
cree tablas en su servidor. Este guion produce lo que se le puede entregar: el DDL y los INSERT,
revisables antes de ejecutarlos.

## Cómo se usa

    PYTHONPATH=. python scripts/generar_sql.py

Deja tres archivos en `sql_servidor/`:

    00_LEEME.txt        Qué es cada archivo y en qué orden ejecutarlos
    01_esquema.sql      CREATE TABLE de las 39 tablas, con sus claves e índices
    02_datos.sql        Los INSERT de lo que hay registrado hoy

Con `--solo-esquema` se omite el segundo, que es lo que se quiere para una instalación nueva.

## Decisiones que conviene conocer

**El DDL lo genera SQLAlchemy con el dialecto de SQL Server**, no lo escribo a mano. Escribirlo a
mano significaría mantener dos definiciones del modelo, y la segunda se desactualiza en el primer
cambio que alguien olvide replicar.

**Los identificadores se conservan.** La matriz, las asignaciones y las evidencias apuntan a
registros por su identificador, así que renumerarlos rompería esas referencias. Eso obliga a
`SET IDENTITY_INSERT`, que el script emite por tabla.

**El texto va con el prefijo `N`.** Sin él, SQL Server convierte a la página de códigos del
servidor y las tildes y las eñes se pierden o se convierten en interrogaciones.

**Las tablas van en orden de dependencia**, primero las referenciadas, para que ninguna clave
foránea apunte a algo que todavía no existe.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.dialects import mssql
from sqlalchemy.schema import AddConstraint, CreateIndex, CreateTable

from app.core.config import settings

# Importa el registro de tipos para SQL Server: sin esto el DDL saldría con VARCHAR y perdería
# las tildes al insertarse.
from app.core import database  # noqa: F401
from app.domain import models  # noqa: F401  (registra los modelos en los metadatos)
from app.domain.models import Base

SALIDA = Path("sql_servidor")
DIALECTO = mssql.dialect()
POR_LOTE = 900   # SQL Server admite 1000 filas por INSERT ... VALUES; se deja margen

# Bitácoras operativas. Crecen sin límite con el uso y no son información de gestión: son el
# rastro de quién entró y qué pantalla abrió. Se pueden omitir para que el script sea manejable.
#
# «auditoria» NO está en esta lista a propósito: es la pista de auditoría de los cambios sobre los
# registros, y es exactamente lo que una revisión pide. Perderla al migrar sería perder el
# historial de quién aprobó qué.
BITACORAS = ("registro_actividad", "sesion", "intento_acceso")


def _literal(valor) -> str:
    """
    Convierte un valor de Python en un literal de T-SQL.

    El escapado de las comillas es lo que evita que un texto con un apóstrofo —«Créditos 'A'»—
    rompa el script o, peor, lo convierta en algo distinto de lo que decía.
    """
    if valor is None:
        return "NULL"
    if isinstance(valor, bool):
        return "1" if valor else "0"
    if isinstance(valor, (int, float, Decimal)):
        return str(valor)
    if isinstance(valor, datetime):
        return f"'{valor:%Y-%m-%d %H:%M:%S.%f}'"
    if isinstance(valor, date):
        return f"'{valor:%Y-%m-%d}'"
    if isinstance(valor, (dict, list)):
        # Las columnas JSON se guardan como texto en SQL Server
        return "N'" + json.dumps(valor, ensure_ascii=False).replace("'", "''") + "'"
    if isinstance(valor, (bytes, bytearray)):
        return "0x" + valor.hex()
    # El prefijo N es obligatorio: sin él las tildes y las eñes se pierden al convertir a la
    # página de códigos del servidor.
    return "N'" + str(valor).replace("'", "''") + "'"


def _tiene_identidad(tabla) -> bool:
    """Si la tabla tiene una clave autoincremental, que obliga a IDENTITY_INSERT."""
    return any(
        c.primary_key and c.autoincrement and c.type.python_type is int
        for c in tabla.columns
    )


def generar_esquema() -> str:
    """
    El DDL en tres tramos: tablas, claves foráneas, índices.

    Las claves foráneas se añaden con ALTER TABLE **después** de crear todas las tablas, no en
    línea dentro de cada CREATE. Con las restricciones en línea, el orden de creación importa: si
    una tabla se crea antes que aquella a la que apunta, SQL Server rechaza la restricción con
    «references invalid table». Añadiéndolas al final, el orden deja de importar.

    Y hay una razón más fuerte: si una restricción falla, el mensaje la nombra y se ve cuál es. En
    línea, el fallo aborta la creación de la tabla entera y lo que sigue produce una cascada de
    errores donde el primero —el único que importa— queda sepultado.

    **Todo va en un solo lote, sin `GO` intermedios.** `GO` no es una instrucción de SQL Server:
    es una marca que sqlcmd usa para partir el archivo en lotes. Con `XACT_ABORT` y un `GO` en
    medio, un error deshace la transacción pero sqlcmd sigue ejecutando los lotes siguientes: cada
    uno falla al no encontrar las tablas que el rollback deshizo, y el resultado es una lista de
    errores que no señala la causa. En un solo lote, se detiene donde falla y lo dice.
    """
    lineas = [
        "-- ═══════════════════════════════════════════════════════════════════════",
        "-- ESQUEMA DEL SISTEMA DE GESTIÓN DE RIESGOS",
        f"-- Generado el {datetime.now():%d/%m/%Y %H:%M} desde las definiciones del sistema.",
        "--",
        "-- Ejecutar sobre una base VACÍA.",
        "--",
        "-- Va en un solo lote, sin GO intermedios, a propósito: con GO en medio, un error",
        "-- deshace la transacción pero sqlcmd sigue con los lotes siguientes, y cada uno falla",
        "-- al no encontrar lo que el rollback deshizo. El resultado es una cascada de errores",
        "-- donde el primero —el único que importa— queda sepultado.",
        "--",
        "-- Las claves foráneas se añaden al final con ALTER TABLE, después de crear todas las",
        "-- tablas. Así el orden de creación deja de importar, y si una restricción falla el",
        "-- mensaje la nombra.",
        "-- ═══════════════════════════════════════════════════════════════════════",
        "",
        "SET NOCOUNT ON;",
        "SET XACT_ABORT ON;",
        "",
        "-- Si la base ya tiene tablas del sistema, se detiene antes de tocar nada.",
        "IF EXISTS (SELECT 1 FROM sys.tables WHERE name = 'riesgo')",
        "BEGIN",
        "    RAISERROR (N'La base ya tiene las tablas del sistema. Usa una base vacía.',",
        "               16, 1);",
        "    SET NOEXEC ON;",
        "END",
        "",
        "BEGIN TRANSACTION;",
        "",
        "-- ══ 1 · Tablas, sin claves foráneas ══",
        "",
    ]
    for tabla in Base.metadata.sorted_tables:
        # include_foreign_key_constraints=[] deja fuera las claves foráneas: se añaden después.
        ddl = CreateTable(tabla, include_foreign_key_constraints=[]).compile(dialect=DIALECTO)
        lineas.append(str(ddl).strip() + ";")
        lineas.append("")

    lineas += [
        "-- ══ 2 · Claves foráneas ══",
        "--",
        "-- Cada una con NOMBRE PROPIO. Sin nombre, SQL Server inventa uno como",
        "-- «FK_plan_acci__riesg_208CD6FA», y cuando una restricción falla el mensaje no dice",
        "-- cuál es: hay que ir a buscarla.",
        "--",
        "-- Todas con ON DELETE NO ACTION, aunque el modelo declare CASCADE o SET NULL. La razón",
        "-- es una restricción real de SQL Server: rechaza que existan varias rutas de borrado en",
        "-- cascada que converjan en la misma tabla (error 1785). Y en este modelo las hay: al",
        "-- borrar un riesgo se llega a plan_accion por dos caminos —directo, y a través de kri—.",
        "-- SQLite lo acepta sin protestar, así que el problema solo aparece en SQL Server.",
        "--",
        "-- No se pierde nada: la aplicación borra los registros dependientes por su cuenta, con",
        "-- «cascade=all, delete-orphan» en el modelo. La restricción de la base es la última red,",
        "-- no el mecanismo. Lo que sí cambia: si alguien borra una fila con un DELETE directo",
        "-- sobre la base, la restricción lo impedirá en lugar de arrastrar lo dependiente.",
        "",
    ]
    foraneas = 0
    for tabla in Base.metadata.sorted_tables:
        for restriccion in sorted(tabla.foreign_key_constraints,
                                  key=lambda r: sorted(c.name for c in r.columns)):
            columnas = [c.name for c in restriccion.columns]
            elementos = list(restriccion.elements)
            destino = elementos[0].column.table.name
            columnas_destino = [e.column.name for e in elementos]

            # El nombre se construye para que sea legible y único: tabla, columnas y destino.
            nombre = f"FK_{tabla.name}__{'_'.join(columnas)}__{destino}"
            if len(nombre) > 128:   # el límite de SQL Server para un identificador
                nombre = nombre[:120] + f"_{foraneas:04d}"

            lineas.append(
                f"ALTER TABLE [{tabla.name}] WITH CHECK ADD CONSTRAINT [{nombre}]\n"
                f"    FOREIGN KEY ({', '.join(f'[{c}]' for c in columnas)}) "
                f"REFERENCES [{destino}] "
                f"({', '.join(f'[{c}]' for c in columnas_destino)});"
            )
            foraneas += 1
    lineas.append("")

    indices = [
        str(CreateIndex(i).compile(dialect=DIALECTO)).strip() + ";"
        for tabla in Base.metadata.sorted_tables for i in tabla.indexes
    ]
    if indices:
        lineas.append("-- ══ 3 · Índices ══")
        lineas.append("")
        lineas.extend(indices)
        lineas.append("")

    lineas += [
        "COMMIT TRANSACTION;",
        "",
        f"PRINT N'Esquema creado: {len(Base.metadata.sorted_tables)} tablas, "
        f"{foraneas} claves foráneas, {len(indices)} índices.';",
        "SET NOEXEC OFF;",
        "GO",
    ]
    return "\n".join(lineas)


def generar_datos(sin_bitacoras: bool = False) -> tuple[str, dict[str, int]]:
    motor = create_engine(settings.DATABASE_URL, future=True)
    lineas = [
        "-- ═══════════════════════════════════════════════════════════════════════",
        "-- DATOS DEL SISTEMA DE GESTIÓN DE RIESGOS",
        f"-- Generado el {datetime.now():%d/%m/%Y %H:%M}",
        "--",
        "-- Ejecutar DESPUÉS de 01_esquema.sql, sobre la misma base.",
        "--",
        "-- Los identificadores se conservan a propósito: la matriz de accesos, las",
        "-- asignaciones y las evidencias apuntan a registros por su identificador, y",
        "-- renumerarlos rompería todas esas referencias. Por eso cada tabla con clave",
        "-- autoincremental lleva su SET IDENTITY_INSERT.",
        "--",
        "-- El texto va con el prefijo N: sin él las tildes y las eñes se pierden al",
        "-- convertir a la página de códigos del servidor.",
        "-- ═══════════════════════════════════════════════════════════════════════",
        "",
        "-- Va en un solo lote, sin GO intermedios: con GO en medio, un error deshace la",
        "-- transacción pero sqlcmd sigue con los lotes siguientes, y el resultado es una",
        "-- cascada de errores donde el primero —el único que importa— queda sepultado.",
        "",
        "SET NOCOUNT ON;",
        "SET XACT_ABORT ON;",
        "",
        "BEGIN TRANSACTION;",
        "",
    ]
    conteos: dict[str, int] = {}
    omitidas_por_ausencia: list[str] = []

    if sin_bitacoras:
        lineas.insert(
            len(lineas) - 4,
            "-- Sin las bitácoras operativas: "
            + ", ".join(BITACORAS)
            + ".\n-- La pista de auditoría de los cambios SÍ está incluida.",
        )

    with motor.connect() as conexion:
        existentes = set(inspect(motor).get_table_names())
        for tabla in Base.metadata.sorted_tables:
            if tabla.name not in existentes:
                # La base de origen es de una versión anterior y no tiene esta tabla. Se anota y
                # se sigue: detenerse aquí impediría migrar por una tabla que estaba vacía.
                omitidas_por_ausencia.append(tabla.name)
                conteos[tabla.name] = 0
                continue
            if sin_bitacoras and tabla.name in BITACORAS:
                conteos[tabla.name] = 0
                continue
            filas = [dict(f._mapping) for f in conexion.execute(select(tabla))]
            conteos[tabla.name] = len(filas)
            if not filas:
                continue

            columnas = [c.name for c in tabla.columns]
            entre_corchetes = ", ".join(f"[{c}]" for c in columnas)
            identidad = _tiene_identidad(tabla)

            lineas.append(f"-- ── {tabla.name} · {len(filas)} fila(s) ──")
            if identidad:
                lineas.append(f"SET IDENTITY_INSERT [{tabla.name}] ON;")

            for inicio in range(0, len(filas), POR_LOTE):
                lote = filas[inicio:inicio + POR_LOTE]
                lineas.append(f"INSERT INTO [{tabla.name}] ({entre_corchetes}) VALUES")
                valores = [
                    "  (" + ", ".join(_literal(fila[c]) for c in columnas) + ")"
                    for fila in lote
                ]
                lineas.append(",\n".join(valores) + ";")

            if identidad:
                lineas.append(f"SET IDENTITY_INSERT [{tabla.name}] OFF;")
            lineas.append("")

    total = sum(conteos.values())
    lineas += [
        "COMMIT TRANSACTION;",
        "",
        f"PRINT N'Datos cargados: {total} registro(s).';",
        "GO",
    ]
    return "\n".join(lineas), conteos


def generar_leeme(conteos: dict[str, int] | None) -> str:
    total = sum(conteos.values()) if conteos else 0
    return f"""SISTEMA DE GESTIÓN DE RIESGOS · Scripts para SQL Server
Generado el {datetime.now():%d/%m/%Y %H:%M}

QUÉ HAY ACÁ

  01_esquema.sql   Crea las {len(Base.metadata.sorted_tables)} tablas del sistema, con sus
                   claves primarias, foráneas, restricciones de unicidad e índices.

  02_datos.sql     Carga {total} registro(s) existentes.
                   Para una instalación nueva, este archivo no se ejecuta.

ORDEN DE EJECUCIÓN

  1. Crear una base VACÍA en el servidor. El sistema no necesita un esquema propio: usa
     el predeterminado del usuario con que se conecta.

  2. Ejecutar 01_esquema.sql sobre esa base.

  3. Ejecutar 02_datos.sql, solo si se está migrando desde una instalación anterior.

  4. Dar al usuario de la aplicación permisos de lectura y escritura sobre las tablas.
     No necesita permiso para crear ni alterar tablas: solo SELECT, INSERT, UPDATE y
     DELETE.

  5. Configurar la aplicación apuntando a esa base, en su archivo .env:

       DATABASE_URL=mssql+pyodbc://usuario:clave@servidor:1433/BASE?driver=ODBC+Driver+18+for+SQL+Server

     Con autenticación de Windows, en lugar del usuario y la clave:
       &trusted_connection=yes

     Si el servidor usa un certificado propio, añadir:
       &TrustServerCertificate=yes

  6. Instalar el conector en el equipo de la aplicación:  pip install pyodbc
     (necesita el ODBC Driver 18 for SQL Server instalado en el sistema operativo)

  7. Ejecutar la verificación antes de dar la instalación por buena:
       python scripts/verificar.py

LO QUE ESTOS SCRIPTS NO HACEN

  · No copian los archivos adjuntos. Las evidencias documentales viven en la carpeta
    datos/evidencias/ y no en la base: hay que copiarla al equipo donde corra la
    aplicación. Sin ella, las evidencias quedan referenciadas y ausentes.

  · No copian datos/apariencia/, donde vive el logo si se personalizó.

  · No trasladan el SECRET_KEY. Es la pimienta de los hashes de contraseña, y debe ser
    EL MISMO que en la instalación anterior: con otro valor ninguna contraseña existente
    volvería a validar y habría que restablecerlas todas.

NOTAS PARA QUIEN LOS REVISE

  · Ambos scripts corren dentro de una transacción con XACT_ABORT activo: cualquier
    error los aborta completos. Es deliberado — un esquema a medias o una carga parcial
    son peores que no haber empezado.

  · 02_datos.sql usa SET IDENTITY_INSERT porque los identificadores se conservan. La
    matriz de accesos, las asignaciones de responsables y las evidencias apuntan a
    registros por su identificador; renumerarlos rompería todas esas referencias.

  · El texto va con el prefijo N (NVARCHAR). Sin él, las tildes y las eñes se pierden al
    convertirse a la página de códigos del servidor.

  · El esquema no fija colación. Si la base usa una colación sensible a mayúsculas, el
    sistema sigue funcionando: las comparaciones que no deben distinguirlas ya usan
    LOWER() de forma explícita.
"""


def main() -> int:
    analizador = argparse.ArgumentParser(
        description="Genera los scripts SQL para SQL Server.")
    analizador.add_argument("--solo-esquema", action="store_true",
                            help="No genera el archivo de datos")
    analizador.add_argument("--sin-bitacoras", action="store_true",
                            help="Omite el registro de actividad, las sesiones y los intentos "
                                 "de acceso. La pista de auditoría de los cambios se conserva.")
    analizador.add_argument("--salida", default=str(SALIDA),
                            help="Carpeta donde dejar los archivos")
    args = analizador.parse_args()

    destino = Path(args.salida)
    destino.mkdir(parents=True, exist_ok=True)

    print("\n" + "─" * 72)
    print("  SCRIPTS SQL PARA SQL SERVER")
    print("─" * 72 + "\n")

    esquema = generar_esquema()
    (destino / "01_esquema.sql").write_text(esquema, encoding="utf-8")
    print(f"  01_esquema.sql   {len(Base.metadata.sorted_tables)} tablas · "
          f"{len(esquema.splitlines())} líneas")

    conteos = None
    if not args.solo_esquema:
        datos, conteos = generar_datos(args.sin_bitacoras)
        (destino / "02_datos.sql").write_text(datos, encoding="utf-8")
        con_filas = {k: v for k, v in conteos.items() if v}
        print(f"  02_datos.sql     {sum(conteos.values())} registro(s) en "
              f"{len(con_filas)} tabla(s)")

    (destino / "00_LEEME.txt").write_text(generar_leeme(conteos), encoding="utf-8")
    print("  00_LEEME.txt     el orden de ejecución y lo que estos scripts no hacen")

    print(f"\n  Todo en: {destino}/")
    print("─" * 72 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
