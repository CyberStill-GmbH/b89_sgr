"""
Migraciones de esquema para bases que ya existen.

Por qué hace falta esto
───────────────────────
`Base.metadata.create_all()` crea las tablas que FALTAN. No toca las que ya están. Así que
cuando una versión nueva añade una columna a una tabla existente, create_all no hace nada, la
base queda sin esa columna, y el sistema revienta en la primera consulta que la mencione —con
un «no such column» que no dice qué hacer—.

Es exactamente lo que pasó al añadir el módulo de proyectos: la tabla `proyecto` se creó sola,
porque era nueva, pero `plan_accion.proyecto_id` no se agregó, y listar proyectos fallaba al
cargar su cartera.

Qué hace y qué no
─────────────────
Sólo AÑADE: columnas que faltan, índices que faltan, y el relleno de las columnas nuevas en las
filas que ya existían. Nunca borra ni renombra. Una migración que destruye datos no puede
correr sola al arrancar, y ésta corre sola al arrancar.

Y es idempotente: arrancar el sistema mil veces da el mismo resultado que arrancarlo una vez.
Se apoya en lo que la base declara tener, no en un número de versión que alguien tenga que
acordarse de subir.
"""

from __future__ import annotations

import logging

from sqlalchemy import Engine, inspect, text

registro = logging.getLogger("sgr")


# ═════════════════════════════════════════════════════════════════════════════
# Qué se añade
# ═════════════════════════════════════════════════════════════════════════════
#
# La definición se da POR DIALECTO y no se deduce del modelo a propósito: el modelo cambia con
# el tiempo, y esta lista describe qué le faltaba a una base VIEJA, que es un hecho histórico y
# no debe moverse. Además el mismo tipo se escribe distinto en cada motor.

COLUMNAS_NUEVAS: dict[str, dict[str, dict[str, str]]] = {
    # ── Directorio corporativo (Entra ID) ───────────────────────────────────
    # Una cuenta que ya existía es LOCAL: convertirla en cuenta de directorio la dejaría
    # fuera del sistema en cuanto la sincronización no la encontrara en el grupo.
    "usuario": {
        "origen": {
            "sqlite": "VARCHAR(12) NOT NULL DEFAULT 'local'",
            "postgresql": "VARCHAR(12) NOT NULL DEFAULT 'local'",
            "mssql": "VARCHAR(12) NOT NULL DEFAULT 'local'",
        },
        "entra_oid": {
            "sqlite": "VARCHAR(64)", "postgresql": "VARCHAR(64)", "mssql": "VARCHAR(64)",
        },
        "entra_upn": {
            "sqlite": "VARCHAR(160)", "postgresql": "VARCHAR(160)", "mssql": "VARCHAR(160)",
        },
        "sincronizado_en": {
            "sqlite": "DATETIME", "postgresql": "TIMESTAMP", "mssql": "DATETIME2",
        },
    },
    # ── Criticidad de procesos y subprocesos ────────────────────────────────
    # Antes era el booleano «critico»; ahora es una escala. La traducción va en RELLENOS.
    "proceso": {
        "criticidad": {
            "sqlite": "VARCHAR(20) NOT NULL DEFAULT 'Bajo'",
            "postgresql": "VARCHAR(20) NOT NULL DEFAULT 'Bajo'",
            "mssql": "VARCHAR(20) NOT NULL DEFAULT 'Bajo'",
        },
    },
    "subproceso": {
        "criticidad": {
            "sqlite": "VARCHAR(20) NOT NULL DEFAULT 'Bajo'",
            "postgresql": "VARCHAR(20) NOT NULL DEFAULT 'Bajo'",
            "mssql": "VARCHAR(20) NOT NULL DEFAULT 'Bajo'",
        },
    },
    # ── Proyectos ───────────────────────────────────────────────────────────
    # La tabla «proyecto» la crea create_all porque es nueva. Estas columnas no, porque sus
    # tablas ya existían: es justo el caso que dejaba la base a medias.
    "plan_accion": {
        "proyecto_id": {
            "sqlite": "INTEGER", "postgresql": "INTEGER", "mssql": "INT",
        },
    },
}

INDICES_NUEVOS: dict[str, dict[str, list[str]]] = {
    # Un ALTER TABLE ... ADD COLUMN no crea el índice de la columna, aunque el modelo lo
    # declare. Sin esto la base queda con la columna y sin su índice, y nadie lo nota hasta
    # que la sincronización del directorio tarda minutos.
    "usuario": {
        "ix_usuario_origen": ["origen"],
        "ix_usuario_entra_oid": ["entra_oid"],
    },
    "plan_accion": {
        "ix_plan_accion_proyecto_id": ["proyecto_id"],
    },
}

# Relleno de las filas que ya existían, cuando el valor por omisión no basta.
#
# El orden importa: el subproceso LEE la criticidad de su proceso, así que la del proceso tiene
# que estar traducida antes. Con el orden invertido todos los subprocesos heredarían «Bajo» y
# el error no se vería —la columna existiría y su valor sería válido, sólo que equivocado—,
# que es la peor clase de error de migración.
RELLENOS: tuple[dict[str, str], ...] = (
    {
        "tabla": "proceso",
        "disparada_por": "criticidad",
        "sql": "UPDATE proceso SET criticidad = CASE WHEN critico = 1 THEN 'Alto' "
               "ELSE 'Bajo' END",
        "sql_postgresql": "UPDATE proceso SET criticidad = CASE WHEN critico THEN 'Alto' "
                          "ELSE 'Bajo' END",
    },
    {
        "tabla": "subproceso",
        "disparada_por": "criticidad",
        "sql": "UPDATE subproceso SET criticidad = ("
               "  SELECT p.criticidad FROM proceso p WHERE p.id = subproceso.proceso_id"
               ") WHERE proceso_id IS NOT NULL",
    },
)


def _clausula_agregar(dialecto: str) -> str:
    """SQL Server dice ADD; los demás, ADD COLUMN."""
    return "ADD" if dialecto == "mssql" else "ADD COLUMN"


# ═════════════════════════════════════════════════════════════════════════════
# Aplicación
# ═════════════════════════════════════════════════════════════════════════════


def asegurar_columnas(motor: Engine) -> list[str]:
    """
    Añade las columnas que falten. Devuelve las que añadió, como «tabla.columna».

    Una tabla que todavía no existe se salta sin ruido: create_all la creará completa y no
    hay nada que migrar en ella.
    """
    dialecto = motor.dialect.name
    inspector = inspect(motor)
    agregadas: list[str] = []

    with motor.begin() as conexion:
        for tabla, columnas in COLUMNAS_NUEVAS.items():
            if not inspector.has_table(tabla):
                continue
            existentes = {c["name"] for c in inspector.get_columns(tabla)}
            for columna, tipos in columnas.items():
                if columna in existentes:
                    continue
                definicion = tipos.get(dialecto)
                if not definicion:
                    registro.warning(
                        "Esquema: no sé cómo añadir %s.%s en %s; hazlo a mano.",
                        tabla, columna, dialecto,
                    )
                    continue
                conexion.execute(text(
                    f"ALTER TABLE {tabla} {_clausula_agregar(dialecto)} "
                    f"{columna} {definicion}"
                ))
                agregadas.append(f"{tabla}.{columna}")
                registro.info("Esquema: se añadió %s.%s", tabla, columna)

    return agregadas


def asegurar_indices(motor: Engine) -> list[str]:
    """Crea los índices que falten sobre columnas que ya existan. Devuelve los creados."""
    inspector = inspect(motor)
    creados: list[str] = []

    with motor.begin() as conexion:
        for tabla, indices in INDICES_NUEVOS.items():
            if not inspector.has_table(tabla):
                continue
            existentes = {i["name"] for i in inspector.get_indexes(tabla)}
            columnas = {c["name"] for c in inspector.get_columns(tabla)}
            for nombre, cols in indices.items():
                # Si la columna no está, el índice no se puede crear y tampoco hace falta
                # avisar: la pasada de columnas ya dijo lo que no supo añadir.
                if nombre in existentes or not set(cols) <= columnas:
                    continue
                conexion.execute(text(
                    f"CREATE INDEX {nombre} ON {tabla} ({', '.join(cols)})"
                ))
                creados.append(nombre)
                registro.info("Esquema: se creó el índice %s", nombre)

    return creados


def aplicar_rellenos(motor: Engine, agregadas: list[str]) -> list[str]:
    """
    Rellena las columnas recién añadidas en las filas que ya existían.

    Sólo se ejecuta para las columnas que ESTA pasada añadió. Correrlo siempre pisaría valores
    que alguien ya corrigió a mano, que es cómo una migración destruye trabajo.
    """
    if not agregadas:
        return []

    dialecto = motor.dialect.name
    inspector = inspect(motor)
    nuevas = set(agregadas)
    aplicados: list[str] = []

    with motor.begin() as conexion:
        for relleno in RELLENOS:
            clave = f"{relleno['tabla']}.{relleno['disparada_por']}"
            if clave not in nuevas or not inspector.has_table(relleno["tabla"]):
                continue
            conexion.execute(text(relleno.get(f"sql_{dialecto}") or relleno["sql"]))
            aplicados.append(clave)
            registro.info("Esquema: se rellenó %s en las filas existentes", clave)

    return aplicados


# ═════════════════════════════════════════════════════════════════════════════
# Ampliar una columna de texto que se quedó corta
# ═════════════════════════════════════════════════════════════════════════════
#
# Es el otro desajuste que create_all no resuelve: el modelo pasa de VARCHAR(60) a VARCHAR(300)
# y la base se queda en 60. En SQLite da igual —no aplica el largo—, pero en PostgreSQL y en
# SQL Server el INSERT falla con «string or binary data would be truncated», un mensaje que no
# dice ni qué fila ni qué columna.
#
# SQL Server no deja alterar el tipo de una columna indexada: hay que retirar el índice,
# ampliar y volver a crearlo. Por eso esto devuelve un PLAN de varias sentencias y no un ALTER
# suelto, y por eso puede devolver nada: si un índice no se puede recrear con fidelidad
# —porque incluye columnas que el inspector no describe del todo—, es mejor decir que se haga
# a mano que recrearlo mal y perder una restricción de unicidad sin que nadie se entere.


def _plan_de_ampliacion(
    dialecto: str,
    tabla: str,
    columna: str,
    largo: int,
    nulo: bool,
    indices: list[dict] | None = None,
    unicos: list[dict] | None = None,
) -> list[str] | None:
    """Las sentencias para llevar `tabla.columna` a VARCHAR(largo), o nada si no se puede."""
    if dialecto == "sqlite":
        return []          # no aplica el largo: no hay nada que hacer

    if dialecto == "postgresql":
        # Ampliar un varchar no reescribe la tabla ni molesta a los índices.
        return [f"ALTER TABLE {tabla} ALTER COLUMN {columna} TYPE VARCHAR({largo})"]

    if dialecto != "mssql":
        return None

    afectados = [
        i for i in (indices or []) if columna in (i.get("column_names") or [])
    ]
    unicos_afectados = [
        u for u in (unicos or []) if columna in (u.get("column_names") or [])
    ]
    # Un índice cuyo nombre no conocemos no se puede recrear.
    if any(not i.get("name") for i in afectados) or \
       any(not u.get("name") for u in unicos_afectados):
        return None

    # Tampoco uno cuya definición va más allá de «estas columnas»: columnas INCLUDE, filtros
    # WHERE, órdenes descendentes. Un CREATE INDEX simple los perdería en silencio, y el
    # sistema quedaría con un índice que se llama igual que el anterior y no es el mismo —una
    # unicidad filtrada que desaparece admite duplicados sin que nada avise—. Ante eso es
    # mejor no tocar la columna y decirlo: quedarse corto se nota; perder una restricción, no.
    def _reproducible(definicion: dict) -> bool:
        opciones = definicion.get("dialect_options") or {}
        if any(v for v in opciones.values()):
            return False
        return not definicion.get("expressions") and not definicion.get("sorting")

    if not all(_reproducible(i) for i in afectados) or \
       not all(_reproducible(u) for u in unicos_afectados):
        return None

    plan: list[str] = []
    for i in afectados:
        plan.append(f"DROP INDEX {i['name']} ON {tabla}")
    for u in unicos_afectados:
        plan.append(f"ALTER TABLE {tabla} DROP CONSTRAINT {u['name']}")

    nulidad = "NULL" if nulo else "NOT NULL"
    plan.append(
        f"ALTER TABLE {tabla} ALTER COLUMN {columna} VARCHAR({largo}) {nulidad}"
    )

    for i in afectados:
        unico = "UNIQUE " if i.get("unique") else ""
        cols = ", ".join(i["column_names"])
        plan.append(f"CREATE {unico}INDEX {i['name']} ON {tabla} ({cols})")
    for u in unicos_afectados:
        cols = ", ".join(u["column_names"])
        plan.append(f"ALTER TABLE {tabla} ADD CONSTRAINT {u['name']} UNIQUE ({cols})")

    return plan


def ampliar_columnas(motor: Engine) -> list[str]:
    """
    Lleva al largo del modelo las columnas de texto que se quedaron cortas.

    El largo lo manda el modelo, no una lista escrita a mano: acá no hay un hecho histórico
    que preservar, sino una diferencia entre lo que el código espera hoy y lo que la base
    tiene. Devuelve las que amplió, como «tabla.columna (60 → 300)».
    """
    from sqlalchemy import String, Text

    from app.core.database import Base

    dialecto = motor.dialect.name
    if dialecto == "sqlite":
        return []

    inspector = inspect(motor)
    ampliadas: list[str] = []

    with motor.begin() as conexion:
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
                if tiene is None or tiene >= quiere:
                    continue

                plan = _plan_de_ampliacion(
                    dialecto, tabla.name, columna.name, quiere, columna.nullable,
                    inspector.get_indexes(tabla.name),
                    inspector.get_unique_constraints(tabla.name),
                )
                if plan is None:
                    registro.warning(
                        "Esquema: %s.%s se quedó en VARCHAR(%s) y el modelo pide %s, pero "
                        "tiene un índice que no se puede recrear con fidelidad. Amplíala a "
                        "mano.", tabla.name, columna.name, tiene, quiere,
                    )
                    continue
                for sentencia in plan:
                    conexion.execute(text(sentencia))
                ampliadas.append(f"{tabla.name}.{columna.name} ({tiene} → {quiere})")
                registro.info(
                    "Esquema: se amplió %s.%s de %s a %s",
                    tabla.name, columna.name, tiene, quiere,
                )

    return ampliadas


# ═════════════════════════════════════════════════════════════════════════════
# La red de seguridad: lo que el modelo declara y la tabla no tiene
# ═════════════════════════════════════════════════════════════════════════════
#
# La lista de arriba es explícita a propósito: describe qué le faltaba a una base VIEJA y
# lleva los valores con que se rellenan las filas existentes. Pero depende de que alguien se
# acuerde de añadir una fila cada vez que el modelo gana una columna, y esa dependencia ya
# falló: el módulo de proyectos creció con `tiene_presupuesto` y `patrocinador_id`, nadie las
# añadió acá, y toda instalación que ya tenía la tabla «proyecto» quedó con una consulta
# imposible —«no such column»— en la primera pantalla que la mirara.
#
# Esto lo cubre por construcción: compara lo que el modelo declara contra lo que la tabla
# tiene, y añade la diferencia. No sustituye a la lista explícita, va después; lo que aquélla
# resolvió, acá ya no falta.
#
# Sólo añade lo que se puede añadir sin riesgo: columnas que admiten nulo, o que traen un
# valor por omisión con el que llenar las filas que ya existen. Una columna obligatoria y sin
# defecto NO se inventa —¿con qué valor se llenarían las filas actuales?—: se avisa y se deja
# para una migración escrita a mano.


def _literal_por_omision(columna) -> str | None:
    """El valor por omisión como literal SQL, si es un valor y no una función."""
    defecto = columna.default
    if defecto is None or not getattr(defecto, "is_scalar", False):
        return None
    valor = defecto.arg
    if isinstance(valor, bool):
        return "1" if valor else "0"
    if isinstance(valor, (int, float)):
        return str(valor)
    if isinstance(valor, str):
        return "'" + valor.replace("'", "''") + "'"
    return None


def asegurar_columnas_del_modelo(motor: Engine) -> list[str]:
    """Añade a cada tabla existente las columnas que su modelo declara y ella no tiene."""
    from app.core.database import Base

    dialecto = motor.dialect.name
    inspector = inspect(motor)
    agregadas: list[str] = []

    with motor.begin() as conexion:
        for tabla in Base.metadata.sorted_tables:
            if not inspector.has_table(tabla.name):
                continue        # create_all la creará entera
            existentes = {c["name"] for c in inspector.get_columns(tabla.name)}
            for columna in tabla.columns:
                if columna.name in existentes or columna.primary_key:
                    continue

                tipo = columna.type.compile(dialect=motor.dialect)
                literal = _literal_por_omision(columna)

                if columna.nullable:
                    definicion = tipo
                elif literal is not None:
                    definicion = f"{tipo} NOT NULL DEFAULT {literal}"
                else:
                    registro.warning(
                        "Esquema: %s.%s es obligatoria y no trae valor por omisión, así que "
                        "no se puede añadir sola: no hay con qué llenar las filas que ya "
                        "existen. Hace falta una migración escrita a mano.",
                        tabla.name, columna.name,
                    )
                    continue

                conexion.execute(text(
                    f"ALTER TABLE {tabla.name} {_clausula_agregar(dialecto)} "
                    f"{columna.name} {definicion}"
                ))
                agregadas.append(f"{tabla.name}.{columna.name}")
                registro.info(
                    "Esquema: se añadió %s.%s (declarada en el modelo)",
                    tabla.name, columna.name,
                )

    return agregadas


def asegurar_indices_del_modelo(motor: Engine) -> list[str]:
    """Crea los índices que el modelo declara sobre tablas que ya existían."""
    from app.core.database import Base

    inspector = inspect(motor)
    creados: list[str] = []

    with motor.begin() as conexion:
        for tabla in Base.metadata.sorted_tables:
            if not inspector.has_table(tabla.name):
                continue
            existentes = {i["name"] for i in inspector.get_indexes(tabla.name)}
            columnas = {c["name"] for c in inspector.get_columns(tabla.name)}
            for indice in tabla.indexes:
                nombres = [c.name for c in indice.columns]
                if indice.name in existentes or not set(nombres) <= columnas:
                    continue
                unico = "UNIQUE " if indice.unique else ""
                conexion.execute(text(
                    f"CREATE {unico}INDEX {indice.name} ON {tabla.name} "
                    f"({', '.join(nombres)})"
                ))
                creados.append(indice.name)
                registro.info("Esquema: se creó el índice %s (declarado en el modelo)",
                              indice.name)

    return creados


# ═════════════════════════════════════════════════════════════════════════════
# Valores que quedaron con el tipo equivocado
# ═════════════════════════════════════════════════════════════════════════════
#
# SQLite no aplica los tipos que declara la columna: acepta «Primera» en un INTEGER y lo
# guarda tal cual. El sistema sólo se entera al serializar la respuesta, y entonces devuelve
# un 500 que tumba TODA pantalla que liste esa tabla. El dato malo puede entrar por un guion
# de carga, por una importación o por alguien editando la base a mano.
#
# Esto lo normaliza al arrancar. Va acá y no en un guion aparte a propósito: un guion hay que
# saber que existe y acordarse de ejecutarlo, y para entonces el sistema lleva horas caído.

NUMEROS_ESCRITOS = {
    "primera": 1, "primera línea": 1, "primera linea": 1, "1a": 1, "i": 1, "uno": 1,
    "segunda": 2, "segunda línea": 2, "segunda linea": 2, "2a": 2, "ii": 2, "dos": 2,
    "tercera": 3, "tercera línea": 3, "tercera linea": 3, "3a": 3, "iii": 3, "tres": 3,
}


def normalizar_enteros(motor: Engine) -> list[str]:
    """
    Convierte a número los enteros que quedaron guardados como texto.

    Recorre las columnas INTEGER de todas las tablas del modelo y arregla lo que encuentra.
    Es genérico y no una lista de casos conocidos, porque el siguiente va a estar en otra
    columna y nadie va a acordarse de añadirlo.

    Lo que no se puede traducir se deja como está y se avisa: inventar un valor sería peor
    que el error: en «línea de defensa» cambiaría quién responde por un área.
    """
    from sqlalchemy import Integer

    from app.core.database import Base

    if motor.dialect.name != "sqlite":
        return []          # los demás motores rechazan el dato al escribirlo

    inspector = inspect(motor)
    arreglados: list[str] = []

    with motor.begin() as conexion:
        for tabla in Base.metadata.sorted_tables:
            if not inspector.has_table(tabla.name):
                continue
            enteras = [
                c.name for c in tabla.columns
                if isinstance(c.type, Integer) and not c.primary_key
            ]
            if not enteras:
                continue

            for columna in enteras:
                filas = conexion.execute(text(
                    f"SELECT rowid, {columna} FROM {tabla.name} "  # noqa: S608
                    f"WHERE typeof({columna}) = 'text'"
                )).fetchall()
                for rowid, valor in filas:
                    crudo = str(valor or "").strip()
                    if crudo.isdigit():
                        numero = int(crudo)
                    else:
                        numero = NUMEROS_ESCRITOS.get(crudo.lower())
                    if numero is None:
                        registro.warning(
                            "Esquema: %s.%s tiene el texto «%s» en una columna numérica y no "
                            "se puede traducir. Corrígelo a mano: dejarlo hace fallar toda "
                            "pantalla que lea esa tabla.",
                            tabla.name, columna, crudo,
                        )
                        continue
                    conexion.execute(
                        text(f"UPDATE {tabla.name} SET {columna} = :n "  # noqa: S608
                             f"WHERE rowid = :r"),
                        {"n": numero, "r": rowid},
                    )
                    arreglados.append(f"{tabla.name}.{columna}=«{crudo}»→{numero}")
                    registro.info(
                        "Esquema: %s.%s tenía «%s» y se normalizó a %s",
                        tabla.name, columna, crudo, numero,
                    )

    return arreglados


def migrar(motor: Engine) -> dict[str, list[str]]:
    """
    Todo el trabajo de esquema, en el orden correcto.

    Columnas primero, después el relleno —que necesita las columnas—, y los índices al final,
    porque indexar una columna vacía y luego llenarla es más lento que al revés.
    """
    # La lista explícita primero: es la que trae los valores con que se rellenan las filas
    # existentes, y el relleno depende de saber cuáles añadió ELLA.
    agregadas = asegurar_columnas(motor)
    rellenados = aplicar_rellenos(motor, agregadas)

    # Y después la red de seguridad, para todo lo que el modelo declara y nadie apuntó.
    agregadas += asegurar_columnas_del_modelo(motor)

    ampliadas = ampliar_columnas(motor)
    creados = asegurar_indices(motor) + asegurar_indices_del_modelo(motor)
    # Y al final, lo que quedó con el tipo equivocado: después de que las columnas existan.
    normalizados = normalizar_enteros(motor)
    return {
        "columnas": agregadas, "ampliadas": ampliadas,
        "rellenos": rellenados, "indices": creados,
        "normalizados": normalizados,
    }
