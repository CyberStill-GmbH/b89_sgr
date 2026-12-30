"""
Lectura, validación y alta de un archivo de importación.

El flujo tiene dos etapas separadas a propósito:

*Validar* lee el archivo completo, resuelve las referencias por código, comprueba tipos y
obligatoriedad, y devuelve el detalle de todo lo que está mal, fila por fila y columna por
columna. No escribe nada.

*Aplicar* vuelve a validar y, solo si no queda ningún error, da de alta los registros en una
sola transacción. Si algo falla a mitad de camino, se deshace todo.

La separación existe porque una carga parcial es peor que ninguna: deja la matriz en un
estado que nadie sabe describir, con la mitad de los riesgos cargados y sin saber cuáles.
"""
from __future__ import annotations

import logging
from typing import Callable

import io
from datetime import date, datetime

from fastapi import HTTPException, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.domain.models import (
    Cargo,
    Subproceso,
    Aplicativo,
    PerfilAcceso,
    Rol,
    ActivoInformacion, Area, Control, Kri, Proceso, Riesgo, Usuario,
)
from app.modules.importacion.plantillas import Columna, Plantilla
from app.modules.importacion.service import (
    obtener_plantilla,
)

_log = logging.getLogger("sgr.importacion")

MAX_FILAS = 2000
SI = {"si", "sí", "s", "true", "1", "verdadero", "x"}
NO = {"no", "n", "false", "0", "falso", ""}


class ErrorFila(Exception):
    """Problema en una fila concreta. Se acumulan todos antes de responder."""


# ─────────────────────────────────────────────────────────────────────────────
# Lectura del archivo
# ─────────────────────────────────────────────────────────────────────────────


async def leer_archivo(archivo: UploadFile, plantilla: Plantilla) -> list[dict]:
    """
    Extrae las filas con datos, tolerando que la plantilla se haya reordenado.

    Las columnas se localizan por su título y no por su posición: alguien que inserta una
    columna o cambia el orden no debería romper la carga.
    """
    nombre = (archivo.filename or "").lower()
    if not nombre.endswith((".xlsx", ".xlsm")):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "El archivo debe ser una hoja de cálculo de Excel (.xlsx).",
                "detalles": ["Descarga la plantilla, llénala y súbela sin cambiar el formato."],
            },
        )

    # Tope de tamaño ANTES de cargar todo en memoria (CWE-400/CWE-770). Se lee por trozos y se
    # corta en cuanto se supera el límite: una carga enorme o un .xlsx en bomba de descompresión
    # ya no puede agotar la memoria del worker. El límite reproduce el de las evidencias.
    from app.core.config import settings
    limite = settings.IMPORT_MAX_MB * 1024 * 1024
    partes: list[bytes] = []
    leidos = 0
    while True:
        trozo = await archivo.read(1024 * 1024)
        if not trozo:
            break
        leidos += len(trozo)
        if leidos > limite:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                {
                    "error": f"El archivo supera el máximo de {settings.IMPORT_MAX_MB} MB.",
                    "detalles": ["Divide la carga en archivos más pequeños."],
                },
            )
        partes.append(trozo)
    contenido = b"".join(partes)

    try:
        libro = load_workbook(io.BytesIO(contenido), data_only=True)
    except HTTPException:
        raise
    except Exception:
        # No se devuelve el texto del error interno al cliente (CWE-209): puede filtrar
        # detalles de la librería o del motor. El detalle queda para el registro del servidor.
        _log.warning("No se pudo abrir un archivo de importación.", exc_info=True)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "No se pudo abrir el archivo.",
                "detalles": ["Debe ser una hoja de cálculo de Excel (.xlsx) válida. "
                             "Descarga la plantilla, llénala y súbela sin cambiar el formato."],
            },
        ) from None

    if plantilla.hoja in libro.sheetnames:
        hoja = libro[plantilla.hoja]
    else:
        # Se admite un libro de una sola hoja con otro nombre, que es lo que pasa cuando
        # alguien copia los datos a un archivo nuevo.
        if len(libro.sheetnames) == 1:
            hoja = libro[libro.sheetnames[0]]
        else:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": f"El archivo no tiene la hoja «{plantilla.hoja}».",
                    "detalles": [
                        f"Hojas encontradas: {', '.join(libro.sheetnames)}.",
                        "Usa la plantilla descargada sin renombrar sus hojas.",
                    ],
                },
            )

    # Localización de la cabecera: se elige la fila que reconoce más títulos, no la
    # primera que cruza un umbral. Alguien puede llenar solo las columnas que necesita, y
    # exigir una proporción del total rechazaría un archivo perfectamente válido.
    titulos_esperados = {c.titulo.strip().lower() for c in plantilla.columnas}
    minimo = 1 if len(titulos_esperados) < 3 else 2

    fila_cabecera = None
    mejor = 0
    for numero in range(1, min(hoja.max_row, 25) + 1):
        valores = {
            str(c.value).strip().lower()
            for c in hoja[numero] if c.value is not None
        }
        coincidencias = len(valores & titulos_esperados)
        if coincidencias > mejor:
            mejor, fila_cabecera = coincidencias, numero

    if fila_cabecera is None or mejor < minimo:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "No se encontró la fila de encabezados en el archivo.",
                "detalles": [
                    f"Se esperaba una fila con títulos como «{plantilla.columnas[0].titulo}».",
                    "Descarga la plantilla de nuevo y copia tus datos en ella.",
                ],
            },
        )

    posicion: dict[str, int] = {}
    for celda in hoja[fila_cabecera]:
        if celda.value is None:
            continue
        titulo = str(celda.value).strip().lower()
        for columna in plantilla.columnas:
            if columna.titulo.strip().lower() == titulo:
                posicion[columna.campo] = celda.column

    faltantes = [c.titulo for c in plantilla.columnas
                 if c.obligatoria and c.campo not in posicion]
    if faltantes:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "Al archivo le faltan columnas obligatorias.",
                "detalles": [f"Falta la columna «{t}»." for t in faltantes],
            },
        )

    filas: list[dict] = []
    for numero in range(fila_cabecera + 1, hoja.max_row + 1):
        # La fila de ejemplo de la plantilla lleva una marca en la columna siguiente
        marca = hoja.cell(row=numero, column=len(plantilla.columnas) + 1).value
        if marca and "EJEMPLO" in str(marca).upper():
            continue

        valores = {}
        for campo, columna_excel in posicion.items():
            valor = hoja.cell(row=numero, column=columna_excel).value
            if isinstance(valor, str):
                valor = valor.strip()
            valores[campo] = valor if valor not in ("", None) else None

        if all(v is None for v in valores.values()):
            continue   # fila en blanco
        valores["_fila"] = numero
        filas.append(valores)

        if len(filas) > MAX_FILAS:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": f"El archivo excede las {MAX_FILAS} filas admitidas por carga.",
                    "detalles": ["Divídelo en varios archivos y cárgalos por partes."],
                },
            )

    return filas


# ─────────────────────────────────────────────────────────────────────────────
# Conversión y validación de cada valor
# ─────────────────────────────────────────────────────────────────────────────


def largos_reales(db: Session, clave: str) -> dict[str, int]:
    """
    Cuántos caracteres admite de verdad cada columna EN LA BASE.

    El modelo declara 500 y el importador validaba contra eso. Pero si la base todavía tiene
    255 —porque el `ALTER` no se ha ejecutado— la fila pasa la validación, llega a SQL Server y
    este aborta la transacción entera: «String or binary data would be truncated». Se deshace
    toda la carga y el mensaje es de ODBC, sin decir qué fila arreglar.

    Preguntarle a la base evita eso. Cuesta una consulta de metadatos por importación, y
    convierte un derrumbe completo en un error de fila que además dice qué hay que hacer.
    """
    from sqlalchemy import String, Text, inspect

    from app.modules.importacion.plantillas import MODELOS as MODELOS_PLANTILLA

    from app.domain import models

    nombre = MODELOS_PLANTILLA.get(clave)
    clase = getattr(models, nombre, None) if nombre else None
    modelo = getattr(clase, "__table__", None)
    if modelo is None:
        return {}

    try:
        columnas = {c["name"]: c for c in inspect(db.get_bind()).get_columns(modelo.name)}
    except Exception:  # noqa: BLE001
        # Si no se puede inspeccionar —permisos, motor exótico— se sigue con el límite del
        # modelo: es lo que había antes y no empeora nada.
        return {}

    reales: dict[str, int] = {}
    for columna in modelo.columns:
        # Se miran TODAS las columnas de texto, también las que el modelo declara sin límite.
        # Una descripción es ilimitada para el sistema, pero si en la base quedó como
        # VARCHAR(500) el límite real es 500 —y era el único caso que esta comprobación no
        # veía, porque filtraba las columnas Text antes de preguntar—.
        if not isinstance(columna.type, (String, Text)):
            continue
        en_base = columnas.get(columna.name)
        largo = getattr(en_base["type"], "length", None) if en_base else None
        # `length` es None en SQLite y en VARCHAR(MAX): en ambos no hay tope que declarar.
        if largo and largo > 0:
            reales[columna.name] = largo
    return reales


def _convertir(columna: Columna, valor, problemas: list[str], largo_base: int | None = None):
    if valor is None:
        if columna.obligatoria:
            problemas.append(f"«{columna.titulo}» es obligatoria y está vacía.")
        return None

    if columna.tipo == "entero":
        try:
            numero = int(float(str(valor).replace(",", ".")))
        except (TypeError, ValueError):
            problemas.append(f"«{columna.titulo}»: «{valor}» no es un número entero.")
            return None
        valor = numero
    elif columna.tipo == "decimal":
        try:
            valor = float(str(valor).replace(",", "."))
        except (TypeError, ValueError):
            problemas.append(f"«{columna.titulo}»: «{valor}» no es un número.")
            return None
    elif columna.tipo == "fecha":
        if isinstance(valor, datetime):
            valor = valor.date()
        elif isinstance(valor, date):
            pass
        else:
            texto = str(valor).strip()[:10]
            for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
                try:
                    valor = datetime.strptime(texto, formato).date()
                    break
                except ValueError:
                    continue
            else:
                problemas.append(
                    f"«{columna.titulo}»: «{valor}» no es una fecha. Usa el formato "
                    "AAAA-MM-DD, por ejemplo 2026-08-15."
                )
                return None
    elif columna.tipo == "si_no":
        texto = str(valor).strip().lower()
        if texto in SI:
            valor = True
        elif texto in NO:
            valor = False
        else:
            problemas.append(f"«{columna.titulo}»: escribe Sí o No, no «{valor}».")
            return None

    if columna.opciones and columna.tipo not in ("si_no",):
        admitidos = {str(o).strip().lower(): o for o in columna.opciones}
        clave = str(valor).strip().lower()
        if clave not in admitidos:
            problemas.append(
                f"«{columna.titulo}»: «{valor}» no es un valor admitido. "
                f"Opciones: {', '.join(columna.opciones)}."
            )
            return None
        valor = admitidos[clave]
        if columna.tipo == "entero":
            valor = int(valor)

    # El largo se comprueba ACÁ y no en la base. Si llega a la base, SQL Server aborta la
    # transacción entera con «String or binary data would be truncated», se deshace toda la
    # carga y quien la lanzó recibe un error de ODBC que no dice qué fila arreglar.
    #
    # Se toma el MENOR entre lo que el modelo declara y lo que la base admite hoy: si el
    # esquema está por detrás, manda la base, porque es quien va a rechazar.
    tope = min([x for x in (columna.largo, largo_base) if x], default=None)
    if tope and isinstance(valor, str) and len(valor) > tope:
        # Tres situaciones distintas, y cada una pide una acción distinta. Decir siempre
        # «recorta el texto» cuando el campo ES la descripción —que el sistema no limita— manda
        # a la persona a mutilar un dato que el sistema sí admite: el problema está en la base.
        sin_limite_propio = columna.largo is None
        desfasada = largo_base and columna.largo and largo_base < columna.largo

        if sin_limite_propio:
            consejo = (
                f"El sistema no le pone límite, pero la columna de la base admite "
                f"{largo_base}. Pídele al DBA que la lleve a VARCHAR(MAX): el SQL está en "
                f"«scripts/esquema.py --sql». "
            )
        elif desfasada:
            consejo = (
                f"El sistema admite {columna.largo}, pero la columna de la base todavía está "
                f"en {largo_base}: pídele al DBA que ejecute el SQL de "
                f"«python scripts/esquema.py --sql». "
            )
        else:
            consejo = "Recorta el texto o pásalo a la columna de descripción. "

        problemas.append(
            f"«{columna.titulo}»: {len(valor)} caracteres, y el máximo son {tope}. "
            + consejo
            + f"Empieza por: «{valor[:60]}…»."
        )
        return None

    if columna.minimo is not None and isinstance(valor, (int, float)) and valor < columna.minimo:
        problemas.append(f"«{columna.titulo}»: {valor:g} es menor que el mínimo "
                         f"{columna.minimo:g}.")
        return None
    if columna.maximo is not None and isinstance(valor, (int, float)) and valor > columna.maximo:
        problemas.append(f"«{columna.titulo}»: {valor:g} supera el máximo "
                         f"{columna.maximo:g}.")
        return None

    return valor


# Los catálogos a los que una plantilla puede referirse. Debe coincidir con lo que declaran las
# columnas: una referencia a un catálogo que no esté acá falla al revisar el archivo, con un error
# que le llega a quien carga los datos en lugar de a quien añadió la plantilla. Hay una
# comprobación en la suite que verifica que ambos registros estén alineados.
MODELOS = {
    "area": Area, "proceso": Proceso, "riesgo": Riesgo, "control": Control, "kri": Kri,
    "activo": ActivoInformacion, "aplicativo": Aplicativo, "rol": Rol,
    "perfil_acceso": PerfilAcceso, "cargo": Cargo,
}

# Columnas que admiten varios códigos separados por punto y coma
MULTIPLES = {"activos"}


def _resolver_varias(db: Session, columna: Columna, valor, problemas: list[str],
                     nuevos: dict[str, dict[str, int]]) -> list[int]:
    """
    Resuelve una columna que admite varios códigos separados por punto y coma.

    Se usa en los activos afectados por un riesgo de seguridad, que pueden ser más de uno.
    """
    identificadores = []
    for parte in str(valor).replace(",", ";").split(";"):
        parte = parte.strip()
        if not parte:
            continue
        resuelto = _resolver_referencia(db, columna, parte, problemas, nuevos)
        if resuelto is not None:
            identificadores.append(resuelto)
    return identificadores


def _resolver_referencia(db: Session, columna: Columna, valor, problemas: list[str],
                         nuevos: dict[str, dict[str, int]]):
    """
    Convierte un código en el identificador interno del registro al que apunta.

    Se admite el formato «CÓDIGO — Nombre», que es lo que queda si alguien copia y pega
    desde la hoja de valores admitidos.

    Los registros creados en la misma carga también cuentan: así se puede subir en un solo
    archivo un riesgo y sus controles, aunque el riesgo no exista todavía en la base.
    """
    entidad = columna.referencia[0]
    codigo = str(valor).split("—")[0].split("--")[0].strip()

    if codigo in nuevos.get(entidad, {}):
        return nuevos[entidad][codigo]

    modelo = MODELOS[entidad]

    # Se busca por código Y por nombre, sin distinguir mayúsculas.
    #
    # Quien llena una plantilla tiene el nombre del área o del aplicativo delante; el código
    # interno puede no conocerlo, y algunos catálogos —los aplicativos, los perfiles— no tienen
    # código en absoluto. Exigir el código convertía la carga masiva en un ejercicio de buscar
    # equivalencias a mano, que es justo lo que la carga masiva viene a evitar.
    condiciones = []
    if hasattr(modelo, "codigo"):
        condiciones.append(func.lower(modelo.codigo) == codigo.lower())
    if hasattr(modelo, "nombre"):
        condiciones.append(func.lower(modelo.nombre) == codigo.lower())

    registro = None
    if condiciones:
        encontrados = db.execute(select(modelo).where(or_(*condiciones))).scalars().all()

        # SQLite solo baja las mayúsculas ASCII: para su `lower()`, «AUDITORÍA» sigue teniendo
        # la Í mayúscula y nunca coincide con «auditoría». Con nombres como «ANALISTA DE
        # AUDITORÍA INTERNA» o «ADMINISTRACIÓN Y LOGÍSTICA» eso rechaza filas correctas y dice
        # que el cargo «no existe», que es de los errores más desconcertantes posibles: el
        # nombre está ahí, escrito igual.
        #
        # Se repite la comparación en Python, que sí conoce el alfabeto entero. Solo cuando la
        # consulta no encontró nada: en el caso normal no cuesta nada.
        if not encontrados:
            buscado = codigo.strip().casefold()
            encontrados = [
                fila for fila in db.execute(select(modelo)).scalars().all()
                if (getattr(fila, "nombre", "") or "").strip().casefold() == buscado
                or (getattr(fila, "codigo", "") or "").strip().casefold() == buscado
            ]

        if len(encontrados) == 1:
            registro = encontrados[0]
        elif len(encontrados) > 1:
            # El mismo texto es el código de uno y el nombre de otro: adivinar sería peor que
            # pedir que se aclare.
            problemas.append(
                f"«{columna.titulo}»: «{codigo}» coincide con más de un registro. "
                f"Usa el código para que no haya ambigüedad."
            )
            return None

    if registro is None:
        problemas.append(
            f"«{columna.titulo}»: no existe ningún registro con el código o el nombre "
            f"«{codigo}». Verifica que esté cargado y escrito igual; la hoja «Valores "
            f"admitidos» lista los que existen."
        )
        return None
    return registro.id


def _revisar_perfil_pantalla(db: Session, datos: dict) -> list[str]:
    """Comprueba que la pantalla exista DENTRO del aplicativo de la fila."""
    from app.domain.models import PantallaAplicativo

    nombre = (datos.get("pantalla") or "").strip()
    if not nombre or not datos.get("aplicativo"):
        return []

    existe = db.execute(
        select(PantallaAplicativo).where(
            PantallaAplicativo.aplicativo_id == datos["aplicativo"],
            func.lower(PantallaAplicativo.nombre) == nombre.lower(),
        )
    ).scalar_one_or_none()
    if existe is not None:
        return []

    disponibles = db.execute(
        select(PantallaAplicativo.nombre)
        .where(PantallaAplicativo.aplicativo_id == datos["aplicativo"])
        .order_by(PantallaAplicativo.nombre)
    ).scalars().all()
    if disponibles:
        pista = ("Ese aplicativo tiene: "
                 + ", ".join(f"«{x}»" for x in disponibles[:6])
                 + ("…" if len(disponibles) > 6 else "."))
    else:
        pista = ("Ese aplicativo no tiene ninguna pantalla registrada: cárgalas con la plantilla "
                 "«Pantallas de aplicativos».")
    return [f"«Pantalla»: no existe «{nombre}» en ese aplicativo. {pista}"]


VALIDACIONES_EXTRA: dict[str, Callable[[Session, dict], list[str]]] = {
    "accesos_perfil_pantalla": _revisar_perfil_pantalla,
}


def validar(db: Session, clave: str, filas: list[dict]) -> dict:
    """
    Revisa el archivo completo sin escribir nada.

    Devuelve, por cada fila, si es válida y qué problemas tiene. La validación de los
    valores es la de esta capa; las reglas metodológicas las aplica el servicio de cada
    módulo al dar de alta, y sus errores se informan igual.
    """
    plantilla = obtener_plantilla(clave)
    resultado_filas: list[dict] = []
    codigos_vistos: dict[str, int] = {}
    # Se pregunta UNA vez por importación, no por fila.
    reales = largos_reales(db, clave)

    for cruda in filas:
        problemas: list[str] = []
        datos: dict = {}

        for columna in plantilla.columnas:
            valor = _convertir(columna, cruda.get(columna.campo), problemas,
                               reales.get(columna.campo))
            if valor is None:
                continue
            if columna.referencia and columna.campo in MULTIPLES:
                datos[columna.campo] = _resolver_varias(db, columna, valor, problemas, {})
            elif columna.referencia:
                identificador = _resolver_referencia(db, columna, valor, problemas, {})
                if identificador is not None:
                    datos[columna.campo] = identificador
            else:
                datos[columna.campo] = valor

        # Un código repetido dentro del mismo archivo
        codigo_propio = datos.get("codigo")
        if codigo_propio:
            if codigo_propio in codigos_vistos:
                problemas.append(
                    f"El código «{codigo_propio}» ya aparece en la fila "
                    f"{codigos_vistos[codigo_propio]} de este mismo archivo."
                )
            else:
                codigos_vistos[codigo_propio] = cruda["_fila"]
            modelo = MODELOS.get(clave.rstrip("s")) or MODELOS.get(clave[:-1])
            if modelo is not None:
                existente = db.execute(
                    select(modelo).where(modelo.codigo == codigo_propio)
                ).scalars().first()
                if existente is not None:
                    problemas.append(
                        f"El código «{codigo_propio}» ya existe en el sistema. La "
                        f"importación no actualiza registros, así que esta fila se omitiría."
                    )

        # Validación propia de la plantilla, si la tiene.
        #
        # Hace falta porque algunas comprobaciones no se pueden expresar como una referencia
        # genérica: la pantalla de un aplicativo solo es única dentro de él, así que resolverla
        # exige saber de qué aplicativo habla la fila. Sin esto, la revisión daba por válida una
        # fila que fallaría al aplicar, y eso es peor que un error: promete algo que no cumple.
        revision = VALIDACIONES_EXTRA.get(clave)
        if revision is not None and not problemas:
            problemas.extend(revision(db, datos) or [])

        resultado_filas.append({
            "fila": cruda["_fila"],
            "valida": not problemas,
            "problemas": problemas,
            "resumen": _resumir(plantilla, datos, cruda),
        })

    validas = sum(1 for f in resultado_filas if f["valida"])
    return {
        "plantilla": plantilla.clave,
        "nombre": plantilla.nombre,
        "filas_leidas": len(resultado_filas),
        "filas_validas": validas,
        "filas_con_error": len(resultado_filas) - validas,
        "puede_aplicarse": validas > 0 and validas == len(resultado_filas),
        "detalle": resultado_filas,
        "nota": (
            "No se cargó nada: esta revisión no modifica el sistema. Si hay filas con error, "
            "corrígelas en el archivo y vuelve a subirlo: la carga es completa o no es."
        ),
    }


def _resumir(plantilla: Plantilla, datos: dict, cruda: dict) -> str:
    """Descripción corta de la fila, para que la revisión se lea sin abrir el archivo."""
    for campo in ("nombre", "titulo", "accion"):
        if cruda.get(campo):
            return str(cruda[campo])[:90]
    if cruda.get("kri_id"):
        return f"Medición de {cruda['kri_id']} · {cruda.get('valor', '')}"
    return " · ".join(str(v)[:30] for v in list(cruda.values())[:3] if v is not None)


# ─────────────────────────────────────────────────────────────────────────────
# Alta
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Alta de cada tipo de registro
#
# Un ayudante por plantilla y un registro que los une, en lugar de una cadena de trece «if» sobre
# la clave. El módulo ya usaba esta forma para las plantillas y para las entidades con evidencia,
# así que la cadena era la excepción y no la norma.
#
# Lo que se gana no es elegancia: es que añadir una plantilla ya no obliga a editar una función
# que sirve a las otras doce. Cada alta se lee, se prueba y se cambia por separado, y una plantilla
# sin alta registrada falla al arrancar en lugar de al importar el archivo.
#
# Cada ayudante recibe siempre los mismos tres argumentos —aunque no use todos— para que el
# registro pueda invocarlos sin saber cuál es cuál.
# ─────────────────────────────────────────────────────────────────────────────


# Lo que se escribe en la celda y el nivel interno que significa. Se admiten variantes porque
# quien llena la plantilla puede escribir «lectura» o «Solo lectura», y rechazar una fila por eso
# sería pedantería: el sentido es inequívoco.
NIVELES_ESCRITOS = {
    "": "ninguno", "sin acceso": "ninguno", "ninguno": "ninguno", "no": "ninguno",
    "solo lectura": "lectura", "lectura": "lectura", "consulta": "lectura",
    "registro": "registro", "registrar": "registro",
    "lectura y escritura": "escritura", "escritura": "escritura", "edicion": "escritura",
    "edición": "escritura", "total": "escritura",
}


def _alta_perfil_pantalla(db: Session, datos: dict, autor: Usuario):
    """
    Fija el nivel de un perfil sobre una pantalla de un aplicativo.

    La pantalla se resuelve **dentro del aplicativo** y no por el registro genérico de
    referencias, porque su nombre solo es único ahí: dos aplicativos pueden tener una pantalla
    llamada «Parámetros» y no son la misma cosa. Resolverla globalmente encontraría la del
    aplicativo equivocado sin que nada avisara.
    """
    from app.domain.models import PantallaAplicativo
    from app.modules.accesos import service as accesos

    aplicativo_id = datos["aplicativo"]
    nombre = (datos.get("pantalla") or "").strip()

    pantalla = db.execute(
        select(PantallaAplicativo).where(
            PantallaAplicativo.aplicativo_id == aplicativo_id,
            func.lower(PantallaAplicativo.nombre) == nombre.lower(),
        )
    ).scalar_one_or_none()

    if pantalla is None:
        # El aviso lista las pantallas que sí existen: un nombre mal escrito se detecta al
        # instante viéndolas, mientras que decir solo «no existe» obliga a ir a buscarlas.
        existentes = db.execute(
            select(PantallaAplicativo.nombre)
            .where(PantallaAplicativo.aplicativo_id == aplicativo_id)
            .order_by(PantallaAplicativo.nombre)
        ).scalars().all()
        pista = (
            "Ese aplicativo tiene: " + ", ".join(f"«{x}»" for x in existentes[:6])
            + ("…" if len(existentes) > 6 else ".")
            if existentes
            else "Ese aplicativo no tiene ninguna pantalla registrada todavía: cárgalas con la "
                 "plantilla «Pantallas de aplicativos»."
        )
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"No existe la pantalla «{nombre}» en ese aplicativo. {pista}",
        )

    nivel = {
        "lectura": "lectura", "solo lectura": "lectura",
        "escritura": "escritura", "lectura y escritura": "escritura",
        "sin acceso": "", "": "", "ninguno": "",
    }.get(str(datos.get("nivel") or "").strip().lower())
    if nivel is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El nivel debe ser «Lectura», «Escritura» o «Sin acceso».",
        )

    fila = accesos.asignar_pantalla(
        db, datos["perfil"], pantalla.id, nivel, datos.get("observacion")
    )
    # Con «Sin acceso» no queda fila: se devuelve la pantalla para que la importación tenga algo
    # que informar como registro tocado.
    return fila or pantalla


def _alta_matriz_accesos(db: Session, datos: dict, autor: Usuario):
    """
    Fija el perfil que corresponde a un cargo en un aplicativo.

    Se reutiliza el mismo servicio que usa la pantalla, así que la carga masiva queda sometida a
    las mismas reglas que pulsar una celda: si ya había un perfil declarado, se reemplaza. Eso
    es lo que hace usable una matriz —se llena y se corrige por partes— y lo que permite volver
    a cargar la hoja corregida sin borrar nada antes.

    Con «Sin acceso» se RETIRA la celda. Es la forma de deshacer una carga equivocada sin entrar
    a la base, y sin ella una fila de más obligaría a corregirla a mano.
    """
    from app.domain.models import PerfilAcceso
    from app.modules.accesos import service as accesos

    perfil_id = datos["perfil"]
    perfil = db.get(PerfilAcceso, perfil_id) if perfil_id else None

    # «Sin acceso» es un perfil real del catálogo, pero en la matriz significa lo contrario de
    # tener uno: la celda no debe existir. Guardarlo como cualquier otro llenaría la rejilla de
    # celdas que dicen «nada» y la haría ilegible.
    if perfil is not None and perfil.nombre.strip().lower() in ("sin acceso", "ninguno"):
        accesos.quitar(db, datos["cargo"], datos["aplicativo"])
        return db.get(type(perfil), perfil_id)

    return accesos.asignar(
        db,
        cargo_id=datos["cargo"],
        aplicativo_id=datos["aplicativo"],
        perfil_id=perfil_id,
        observacion=datos.get("observacion"),
        aprobado_por=datos.get("aprobado_por"),
        fecha_aprobacion=datos.get("fecha_aprobacion"),
    )


def _alta_perfil(db: Session, datos: dict, autor: Usuario):
    """
    Crea un perfil del sistema con su alcance por pantalla.

    La fila trae una columna por pantalla, así que acá se recompone la selección que el
    constructor de roles produce en la pantalla de administración, y se reutiliza el mismo
    servicio: la importación queda sometida a las mismas reglas que el formulario.
    """
    from app.core import security
    from app.domain.models import Rol

    nombre = (datos.get("nombre") or "").strip()
    existente = db.execute(
        select(Rol).where(func.lower(Rol.nombre) == nombre.lower())
    ).scalar_one_or_none()
    if existente is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Ya existe un perfil llamado «{existente.nombre}». La plantilla crea perfiles; "
            "para cambiar el alcance de uno que ya existe, edítalo en Roles y accesos.",
        )

    claves = {p["clave"] for p in security.PANTALLAS}
    seleccion: dict[str, str] = {}
    for campo, valor in datos.items():
        if not campo.startswith("pantalla_"):
            continue
        clave = campo[len("pantalla_"):]
        if clave not in claves:
            continue
        escrito = str(valor or "").strip().lower()
        nivel = NIVELES_ESCRITOS.get(escrito)
        if nivel is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"«{escrito}» no es un nivel de acceso. Escribe «Sin acceso», «Solo lectura», "
                "«Registro» o «Lectura y escritura».",
            )
        if nivel != "ninguno":
            seleccion[clave] = nivel

    if not seleccion:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"El perfil «{nombre}» no concede acceso a ninguna pantalla. Un perfil sin acceso a "
            "nada no sirve para asignárselo a alguien.",
        )

    rol = Rol(
        nombre=nombre,
        descripcion=datos.get("descripcion"),
        permisos=security.permisos_de_pantallas(seleccion),
        del_sistema=False,
    )
    db.add(rol)
    db.flush()
    return rol


def _alta_area(db: Session, datos: dict, autor: Usuario):
    area = Area(**datos)
    db.add(area)
    db.flush()
    return area


def _alta_proceso(db: Session, datos: dict, autor: Usuario):
    proceso = Proceso(**datos)
    db.add(proceso)
    db.flush()
    return proceso


def _alta_subproceso(db: Session, datos: dict, autor: Usuario):
    """
    Crea el subproceso y pone al día la criticidad de su proceso.

    El recálculo va acá y no solo en la API porque una carga masiva es justo el momento en que
    más subprocesos cambian de golpe: sin esto, la lista de procesos mostraría «Bajo» en todos
    hasta que alguien editara un subproceso a mano.
    """
    from app.modules.catalogos.router import recalcular_criticidad

    sub = Subproceso(**datos)
    db.add(sub)
    db.flush()
    recalcular_criticidad(db, sub.proceso)
    return sub


def _alta_activo(db: Session, datos: dict, autor: Usuario):
    activo = ActivoInformacion(**datos)
    db.add(activo)
    db.flush()
    return activo


def _alta_riesgo(db: Session, datos: dict, autor: Usuario):
    from app.modules.riesgos import service as riesgos

    return riesgos.crear(db, datos)


def _alta_control(db: Session, datos: dict, autor: Usuario):
    """
    Crea el control y, si la fila trae calificaciones, lo evalúa y recalcula el riesgo.

    La evaluación es opcional en la plantilla, pero si viene debe estar completa: es la validación
    metodológica que hace el formulario, y la importación se somete a la misma.
    """
    from app.modules.controles import service as controles
    from app.modules.riesgos import service as riesgos

    riesgo = db.get(Riesgo, datos.pop("riesgo_id"))
    calificaciones = {
        campo: datos.pop(campo)
        for campo in list(datos)
        if campo.startswith(("d_", "e_"))
    }
    evaluado_por = datos.pop("evaluado_por", None)
    control = controles.crear(db, riesgo, datos)
    if calificaciones:
        controles.evaluar(db, control, calificaciones, evaluado_por or autor.nombre)
        riesgos.recalcular(db, riesgo)
    return control


def _alta_plan(db: Session, datos: dict, autor: Usuario):
    from app.modules.planes import service as planes

    plan, _ = planes.crear(db, datos)
    return plan


def _alta_evento(db: Session, datos: dict, autor: Usuario):
    from app.modules.eventos import service as eventos

    evento, _ = eventos.crear(db, datos)
    return evento


def _alta_indicador(db: Session, datos: dict, autor: Usuario):
    from app.modules.kri import service as kri_svc

    return kri_svc.crear(db, datos)


def _alta_medicion(db: Session, datos: dict, autor: Usuario):
    from app.modules.kri import service as kri_svc

    kri = db.get(Kri, datos.pop("kri_id"))
    medicion, _, _ = kri_svc.registrar_medicion(
        db, kri,
        valor=datos["valor"],
        fecha=datos.get("fecha"),
        comentario=datos.get("comentario"),
        registrado_por=datos.get("registrado_por") or autor.nombre,
    )
    return medicion


def _alta_cargo(db: Session, datos: dict, autor: Usuario):
    from app.modules.accesos import service as accesos

    return accesos.crear_cargo(
        db, datos["nombre"], datos.get("area"), datos.get("descripcion")
    )


def _alta_aplicativo(db: Session, datos: dict, autor: Usuario):
    from app.modules.accesos import service as accesos

    return accesos.crear_aplicativo(
        db,
        datos["nombre"],
        descripcion=datos.get("descripcion"),
        responsable=datos.get("responsable"),
        critico=bool(datos.get("critico")),
        activo_informacion_id=datos.get("activo_informacion"),
    )


def _alta_pantalla(db: Session, datos: dict, autor: Usuario):
    from app.modules.accesos import service as accesos

    return accesos.crear_pantalla(
        db, datos["aplicativo"], datos["nombre"],
        descripcion=datos.get("descripcion"),
        orden=datos.get("orden") or 100,
        sensible=bool(datos.get("sensible")),
    )


def _alta_aprobacion_perfil(db: Session, datos: dict, autor: Usuario):
    from app.modules.perfiles import service as perfiles

    rol = db.get(Rol, datos["rol"])
    if rol is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "El perfil indicado no existe."
        )
    return perfiles.registrar_aprobacion(db, rol, datos, autor)


ALTAS: dict[str, Callable[[Session, dict, Usuario], object]] = {
    "areas": _alta_area,
    "procesos": _alta_proceso,
    "subprocesos": _alta_subproceso,
    "activos": _alta_activo,
    "riesgos": _alta_riesgo,
    "controles": _alta_control,
    "planes": _alta_plan,
    "eventos": _alta_evento,
    "indicadores": _alta_indicador,
    "mediciones": _alta_medicion,
    "cargos": _alta_cargo,
    "aplicativos": _alta_aplicativo,
    "pantallas_aplicativo": _alta_pantalla,
    "aprobaciones_perfil": _alta_aprobacion_perfil,
    "perfiles": _alta_perfil,
    "accesos_perfil_pantalla": _alta_perfil_pantalla,
    "matriz_accesos": _alta_matriz_accesos,
}


def _alta(db: Session, clave: str, datos: dict, autor: Usuario):
    """
    Da de alta un registro reutilizando el servicio del módulo correspondiente.

    Es el punto donde la importación se somete a las mismas reglas que el formulario: la
    codificación automática, la validación metodológica y el recálculo del riesgo residual.
    """
    alta = ALTAS.get(clave)
    if alta is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"No sé dar de alta «{clave}».")
    return alta(db, datos, autor)


def aplicar(db: Session, clave: str, filas: list[dict], autor: Usuario) -> dict:
    """
    Da de alta las filas en una sola transacción.

    Se vuelve a validar antes de escribir, porque entre la revisión y la aplicación pudo
    cambiar algo en el sistema. Si una fila falla, se deshace todo: media carga es peor que
    ninguna.
    """
    plantilla = obtener_plantilla(clave)
    revision = validar(db, clave, filas)

    if revision["filas_con_error"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": (
                    f"El archivo tiene {revision['filas_con_error']} fila(s) con problemas. "
                    "No se cargó nada."
                ),
                "detalles": [
                    f"Fila {f['fila']}: {f['problemas'][0]}"
                    for f in revision["detalle"] if not f["valida"]
                ][:15],
            },
        )
    if not revision["filas_leidas"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El archivo no tiene ninguna fila con datos.",
        )

    creados: list[dict] = []
    nuevos: dict[str, dict[str, int]] = {}

    try:
        for cruda in filas:
            problemas: list[str] = []
            datos: dict = {}
            for columna in plantilla.columnas:
                valor = _convertir(columna, cruda.get(columna.campo), problemas)
                if valor is None:
                    continue
                if columna.referencia and columna.campo in MULTIPLES:
                    datos[columna.campo] = _resolver_varias(
                        db, columna, valor, problemas, nuevos)
                elif columna.referencia:
                    identificador = _resolver_referencia(db, columna, valor, problemas, nuevos)
                    if identificador is not None:
                        datos[columna.campo] = identificador
                else:
                    datos[columna.campo] = valor

            if problemas:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    {
                        "error": f"La fila {cruda['_fila']} no se pudo procesar.",
                        "detalles": problemas,
                    },
                )

            registro = _alta(db, clave, datos, autor)
            codigo = getattr(registro, "codigo", None)
            if codigo:
                # Se recuerda para que las filas siguientes puedan referenciarlo
                for entidad, modelo in MODELOS.items():
                    if isinstance(registro, modelo):
                        nuevos.setdefault(entidad, {})[codigo] = registro.id
            creados.append({
                "fila": cruda["_fila"],
                "codigo": codigo,
                "resumen": _resumir(plantilla, datos, cruda),
            })
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        # El detalle del error queda en el registro del servidor, no se devuelve al cliente
        # (CWE-209): podría filtrar mensajes internos de la librería o del motor de base.
        _log.warning("La carga de importación se deshizo por un error inesperado.", exc_info=True)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "La carga se deshizo por completo por un error inesperado.",
                "detalles": ["Revisa que el archivo siga la plantilla. Si persiste, avisa al "
                             "administrador con la fecha y hora del intento."],
            },
        ) from None

    return {
        "plantilla": plantilla.clave,
        "nombre": plantilla.nombre,
        "creados": len(creados),
        "detalle": creados,
    }
