"""
Prueba del contrato entre la interfaz y la API.

Es la clase de defecto que no aparece en ninguna otra prueba y que solo se manifiesta al abrir
el navegador: la interfaz llama a una ruta que no existe, envía un campo con otro nombre, o
pasa a un ayudante una opción que no reconoce. El servidor está bien y las pruebas de la API
pasan, pero la pantalla no funciona.

Se escribió después de encontrar exactamente eso: el diálogo de desestimación pasaba
«contenido» y «etiqueta» a un ayudante que espera «campos» y «etiquetaGuardar», así que el
formulario habría salido vacío y con el botón mal rotulado. Todas las pruebas de la API
pasaban.

No sustituye a abrir la interfaz —nada lo hace— pero cubre los errores mecánicos, que son la
mayoría.

Uso:  PYTHONPATH=. python scripts/prueba_contrato.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from app.main import app

fallos: list[str] = []
paso = 0

JS = Path("app/static/js")


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}"
          + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def opciones_que_acepta(nombre: str) -> set[str]:
    """Las claves que un ayudante desestructura de su objeto de opciones."""
    texto = (JS / "ui.js").read_text()
    m = re.search(rf"export (?:async )?function {nombre}\(\{{([^}}]*)\}}", texto)
    if not m:
        return set()
    claves = set()
    for parte in m.group(1).split(","):
        clave = parte.split("=")[0].strip()
        if clave:
            claves.add(clave)
    return claves


def opciones_que_pasa(archivo: Path, ayudante: str) -> list[set[str]]:
    """Las claves que cada llamada a ese ayudante le pasa."""
    texto = archivo.read_text()
    resultados = []
    for m in re.finditer(rf"{ayudante}\(\{{", texto):
        # Se recorre hasta cerrar la llave del objeto, contando anidamiento
        i = m.end() - 1
        profundidad, fin = 0, i
        while i < len(texto):
            if texto[i] == "{":
                profundidad += 1
            elif texto[i] == "}":
                profundidad -= 1
                if profundidad == 0:
                    fin = i
                    break
            i += 1
        cuerpo = texto[m.end():fin]
        # Solo las claves del primer nivel.
        #
        # La profundidad se mira ANTES de procesar la línea, no después: un botón anidado que
        # continúa en la línea siguiente vuelve a profundidad cero al cerrarse, y mirando el
        # final se contaba su «onClick» como si fuera una opción del diálogo. Ese falso positivo
        # apareció en cuanto una llamada tuvo un botón de dos líneas.
        claves, profundidad = set(), 0
        for linea in cuerpo.splitlines():
            if profundidad == 0:
                k = re.match(r"\s*([a-zA-Z_]\w*)\s*:", linea)
                if k:
                    claves.add(k.group(1))
            for c in linea:
                if c in "{[(":
                    profundidad += 1
                elif c in "}])":
                    profundidad -= 1
        resultados.append(claves)
    return resultados


def sin_comentarios_js(texto: str) -> str:
    """Quita comentarios de bloque y de línea, conservando el número de líneas."""
    resultado, i, n, dentro = [], 0, len(texto), False
    while i < n:
        if dentro:
            if texto.startswith("*/", i):
                dentro, i = False, i + 2
            else:
                resultado.append("\n" if texto[i] == "\n" else " ")
                i += 1
        elif texto.startswith("/*", i):
            dentro, i = True, i + 2
        elif texto.startswith("//", i):
            while i < n and texto[i] != "\n":
                resultado.append(" ")
                i += 1
        else:
            resultado.append(texto[i])
            i += 1
    return "".join(resultado)


from app.main import app as _App


def main() -> int:
    esquema = app.openapi()["paths"]
    rutas = {(m.upper(), p) for p, ops in esquema.items() for m in ops}

    print("\n── Las rutas que llama la interfaz existen en la API ────────────────")

    def normaliza(u: str) -> str:
        u = u.replace("${entidad}", "{entidad}")
        u = re.sub(r"\$\{[^}]+\}", "{id}", u)
        return u

    # La comparación es segmento a segmento, y los comodines van en las DOS direcciones:
    #
    # · un parámetro de la ruta admite cualquier segmento de la interfaz, porque esta puede pasar
    #   ahí un literal —«/api/auditoria/riesgo/5» encaja en «/api/auditoria/{entidad}/{id}»—
    # · una interpolación de la interfaz admite cualquier segmento de la ruta, porque el valor
    #   puede ser el nombre de la colección —«/api/accesos/${coleccion}/…» encaja en
    #   «/api/accesos/cargos/{cargo_id}/…»—
    #
    # Sin la segunda dirección, una función que sirve a dos colecciones parecía llamar a una ruta
    # inexistente.
    def encaja(url_js: str, ruta: str) -> bool:
        a = url_js.strip("/").split("/")
        b = ruta.strip("/").split("/")
        if len(a) != len(b):
            return False
        for izquierda, derecha in zip(a, b):
            if izquierda == "\x00" or derecha.startswith("{"):
                continue
            if izquierda != derecha:
                return False
        return True

    esperadas = [(m, p) for m, p in rutas]
    inexistentes: list[str] = []
    total = 0
    for archivo in sorted(JS.rglob("*.js")):
        texto = archivo.read_text()
        for metodo, patron_js in (
            ("GET", r"api\.obtener\([`'\"]([^`'\"]+)[`'\"]"),
            ("POST", r"api\.crear\([`'\"]([^`'\"]+)[`'\"]"),
            ("PATCH", r"api\.ajustar\([`'\"]([^`'\"]+)[`'\"]"),
            ("PUT", r"api\.poner\([`'\"]([^`'\"]+)[`'\"]"),
            ("DELETE", r"api\.borrar\([`'\"]([^`'\"]+)[`'\"]"),
        ):
            for url in re.findall(patron_js, texto):
                if not url.startswith("/api"):
                    continue
                url = url.split("?")[0]
                total += 1
                # Cada interpolación se marca con un carácter que no puede aparecer en una
                # dirección, para reconocerla al comparar segmento a segmento.
                concreta = re.sub(r"\$\{[^}]+\}", "\x00", url)
                if concreta.endswith("/"):
                    concreta += "\x00"
                if not any(m == metodo and encaja(concreta, p) for m, p in esperadas):
                    inexistentes.append(f"{archivo.name}: {metodo} {url}")

    verificar(
        "Toda ruta que la interfaz invoca está declarada en la API",
        not inexistentes,
        f"{total} llamadas revisadas" if not inexistentes else "; ".join(inexistentes[:3]),
    )

    print("\n── Los ayudantes reciben opciones que reconocen ─────────────────────")

    for ayudante in ("dialogoForma", "confirmar", "dialogo"):
        admitidas = opciones_que_acepta(ayudante)
        if not admitidas:
            verificar(f"Se localiza la firma de {ayudante}", False)
            continue
        desconocidas: list[str] = []
        llamadas = 0
        for archivo in sorted(JS.rglob("*.js")):
            for claves in opciones_que_pasa(archivo, ayudante):
                llamadas += 1
                sobran = claves - admitidas
                if sobran:
                    desconocidas.append(f"{archivo.name}: {sorted(sobran)}")
        verificar(
            f"Ninguna llamada a {ayudante} pasa una opción que el ayudante ignore",
            not desconocidas,
            f"{llamadas} llamadas · admite {sorted(admitidas)}" if not desconocidas
            else "; ".join(desconocidas[:3]),
        )

    print("\n── Los formularios envían los campos que la API espera ──────────────")

    from app.modules.registros.service import DesestimacionEntrada

    bloque = (JS / "vistas/retiro.js").read_text()
    inicio = bloque.index("dialogoDesestimar")
    enviados = set(re.findall(r"(?:entrada|area|lista)\('(\w+)'",
                              bloque[inicio:bloque.index("/* ── Eliminar")]))
    campos = set(DesestimacionEntrada.model_fields)
    obligatorios = {k for k, v in DesestimacionEntrada.model_fields.items() if v.is_required()}

    verificar(
        "El formulario de desestimación no envía campos que la API no conozca",
        not (enviados - campos),
        f"envía {sorted(enviados)}" if not (enviados - campos)
        else f"sobran {sorted(enviados - campos)}",
    )
    verificar(
        "Y cubre todos los campos obligatorios del esquema",
        not (obligatorios - enviados),
        f"obligatorios: {sorted(obligatorios)}" if not (obligatorios - enviados)
        else f"faltan {sorted(obligatorios - enviados)}",
    )

    print("\n── Los módulos de la interfaz resuelven entre sí ────────────────────")

    exportado: dict[str, set[str]] = {}
    for archivo in sorted(JS.rglob("*.js")):
        texto = archivo.read_text()
        exportado[archivo.as_posix()] = (
            set(re.findall(r"^export\s+(?:async\s+)?function\s+(\w+)", texto, re.M))
            | set(re.findall(r"^export\s+(?:const|let|var|class)\s+(\w+)", texto, re.M))
        )

    sin_resolver: list[str] = []
    importados = 0
    for archivo in sorted(JS.rglob("*.js")):
        for grupo, origen in re.findall(
            r"import\s*\{([^}]*)\}\s*from\s*['\"]([^'\"]+)['\"]", archivo.read_text()
        ):
            destino = (archivo.parent / origen).resolve()
            try:
                clave = destino.relative_to(JS.resolve()).as_posix()
            except ValueError:
                continue
            clave = (JS / clave).as_posix()
            for parte in grupo.split(","):
                nombre = parte.strip().split(" as ")[0].strip()
                if not nombre:
                    continue
                importados += 1
                if clave not in exportado or nombre not in exportado[clave]:
                    sin_resolver.append(f"{archivo.name}: «{nombre}» de {origen}")

    verificar(
        "Todo símbolo importado existe en el módulo que lo exporta",
        not sin_resolver,
        f"{importados} imports en {len(exportado)} módulos" if not sin_resolver
        else "; ".join(sin_resolver[:3]),
    )

    print("\n── La interfaz nunca asigna datos como HTML ─────────────────────────")

    sumideros = [
        f"{a.name}:{numero}"
        for a in sorted(JS.rglob("*.js"))
        for numero, linea in enumerate(sin_comentarios_js(a.read_text()).splitlines(), start=1)
        if "innerHTML" in linea and "clave === 'html'" not in linea
    ]
    verificar(
        "Ningún módulo de la interfaz usa innerHTML",
        not sumideros,
        "los iconos SVG se construyen con nodos" if not sumideros else str(sumideros[:4]),
    )

    print("\n── Las cifras del tablero llevan a un destino real ──────────────────")

    tablero = (JS / "vistas/tablero.js").read_text()
    apetito = (JS / "vistas/apetito.js").read_text()
    # Los destinos se escriben a menudo como un ternario —«ir: hay ? 'planes?x=1' : null»— y
    # a veces en dos líneas, así que se toma el fragmento que va desde «ir:» hasta la clave
    # siguiente y se extraen todas las cadenas que contenga.
    destinos: set[str] = set()
    for fuente in (tablero, apetito):
        for m in re.finditer(r"\bir:\s*", fuente):
            resto = fuente[m.end():m.end() + 400]
            corte = min(
                (resto.index(k) for k in ("rotuloIr:", "destino:", "tono:", "nota:")
                 if k in resto),
                default=len(resto),
            )
            for literal in re.findall(r"['\"]([^'\"]+)['\"]", resto[:corte]):
                if re.fullmatch(r"[a-z-]+(\?[^'\"]*)?", literal):
                    destinos.add(literal)
    destinos = sorted(destinos)

    # Las secciones que declara el enrutador
    rutas_ui = set(re.findall(r"ruta: '([a-z-]+)'", (JS / "app.js").read_text()))

    malos = [d for d in destinos if d.split("?")[0] not in rutas_ui]
    verificar(
        "Cada cifra del tablero apunta a una sección que el enrutador conoce",
        not malos,
        ", ".join(destinos) if not malos else f"desconocidas: {malos}",
    )

    # Y los filtros que pasan deben ser parámetros que la API acepte
    parametros_api: dict[str, set[str]] = {}
    for ruta, ops in esquema.items():
        get = ops.get("get")
        if get:
            parametros_api[ruta] = {p["name"] for p in get.get("parameters", [])}

    equivalencia = {
        "riesgos": "/api/riesgos", "planes": "/api/planes",
        "indicadores": "/api/kris", "eventos": "/api/eventos", "admin": None,
    }
    invalidos = []
    for destino in destinos:
        if "?" not in destino:
            continue
        seccion, consulta = destino.split("?", 1)
        ruta_api = equivalencia.get(seccion)
        if not ruta_api:
            continue
        for par in consulta.split("&"):
            nombre = par.split("=")[0]
            if nombre not in parametros_api.get(ruta_api, set()):
                invalidos.append(f"{seccion}: {nombre}")
    verificar(
        "Y los filtros que le pasa son parámetros que la API acepta",
        not invalidos,
        f"{len([d for d in destinos if '?' in d])} destinos con filtro"
        if not invalidos else f"no aceptados: {invalidos}",
    )

    verificar(
        "El enrutador sabe separar los filtros de la dirección",
        "new URLSearchParams" in (JS / "app.js").read_text()
        and "corte === -1" in (JS / "app.js").read_text(),
        "«#/riesgos?valoracion=Inaceptable» llega a la pantalla como un objeto",
    )

    for vista, funcion in (("riesgos.js", "vistaRiesgos"),
                           ("tratamiento.js", "vistaPlanes"),
                           ("vigilancia.js", "vistaIndicadores")):
        texto = (JS / "vistas" / vista).read_text()
        verificar(
            f"{funcion} acepta filtros iniciales y avisa de que la lista llega acotada",
            f"function {funcion}(inicial" in texto and "avisoFiltrado" in texto,
        )

    print("\n── Un formulario a medio llenar no se pierde por un clic ───────────")

    codigo_ui = sin_comentarios_js((JS / "ui.js").read_text())

    verificar(
        "El diálogo NO se cierra al pulsar fuera",
        "if (e.target === velo) cerrarDialogo()" not in codigo_ui
        and "clase: 'velo' }" in codigo_ui,
        "era la forma más fácil de perder un formulario a medio llenar",
    )
    verificar(
        "Cerrar un formulario con cambios pide confirmación",
        all(x in codigo_ui for x in (
            "alIntentarCerrar", "hayCambios", "Descartar y salir", "Seguir editando",
        )),
        "y la pregunta va en el pie del propio diálogo, no en otro encima",
    )
    verificar(
        "Se compara el contenido y no un indicador de «se tecleó algo»",
        "new FormData(forma)" in codigo_ui and "JSON.stringify" in codigo_ui,
        "quien escribe y borra no perdió nada: preguntarle sería ruido",
    )
    verificar(
        "Y guardar con éxito cierra sin preguntar",
        "cerrarDialogo({ forzar: true })" in codigo_ui,
        "no hay nada que confirmar cuando ya se guardó",
    )

    print("\n── Los campos numéricos no imponen precisiones inventadas ──────────")

    porcentajes = []
    for archivo in sorted(JS.rglob("*.js")):
        texto = sin_comentarios_js(archivo.read_text())
        for m in re.finditer(r"entrada\('(\w*(?:pct|porcentaje|umbral)\w*)'[^)]*?paso: '([^']+)'",
                             texto, re.S):
            if m.group(2) != "any":
                porcentajes.append(f"{archivo.name}: {m.group(1)} con paso {m.group(2)}")
    verificar(
        "Los campos de porcentaje admiten cualquier decimal",
        not porcentajes,
        "un paso de 0.01 rechaza 0.065, y sobre decenas de millones eso son miles de soles"
        if not porcentajes else "; ".join(porcentajes),
    )

    print("\n── Cada plantilla de importación tiene su alta ─────────────────────")

    # Esta comprobación es posible porque el alta se resuelve por un registro y no por una cadena
    # de «if»: con la cadena, una plantilla sin alta solo se descubría al intentar importar el
    # archivo, y el mensaje llegaba a quien cargaba los datos en lugar de a quien la añadió.
    from app.modules.importacion.lector import ALTAS
    from app.modules.importacion.plantillas import PLANTILLAS as _PLANTILLAS

    sin_alta = sorted(set(_PLANTILLAS) - set(ALTAS))
    sin_plantilla = sorted(set(ALTAS) - set(_PLANTILLAS))
    verificar(
        "Toda plantilla declarada sabe cómo dar de alta sus filas",
        not sin_alta and not sin_plantilla,
        f"{len(ALTAS)} altas para {len(_PLANTILLAS)} plantillas"
        if not sin_alta and not sin_plantilla
        else f"sin alta: {sin_alta} · sin plantilla: {sin_plantilla}",
    )

    print("\n── Cada regla de vigilancia tiene su evaluador ─────────────────────")

    # Igual que con las plantillas: con la cadena de «elif», una regla cuyo disparador nadie
    # evaluara se sembraba, aparecía activa en la pantalla, y el vigilante la recorría cada hora
    # sin hacer nada. Nadie se enteraba hasta la noche en que debía avisar de algo y no avisó.
    from app.modules.notificaciones.service import EVALUADORES, REGLAS_BASE as _REGLAS

    disparadores = {r["disparador"] for r in _REGLAS}
    sin_evaluador = sorted(disparadores - set(EVALUADORES))
    sin_regla = sorted(set(EVALUADORES) - disparadores)
    verificar(
        "Toda regla sembrada tiene quién la evalúe",
        not sin_evaluador and not sin_regla,
        f"{len(EVALUADORES)} evaluadores para {len(disparadores)} disparadores"
        if not sin_evaluador and not sin_regla
        else f"sin evaluador: {sin_evaluador} · sin regla: {sin_regla}",
    )

    print("\n── Nada definido queda sin conectar ────────────────────────────────")

    # Es el patrón de defecto más repetido del proyecto: una función o un control que se escribe
    # y no se cablea. Ocurrió con «requiere_clave_vigente», con «SECRET_KEY», con los botones de
    # eliminación, con la propagación al riesgo al desestimar un control, y con la purga de
    # avisos leídos, que existía desde el principio sin que nadie la llamara.
    #
    # No es un detector perfecto: FastAPI llama a las dependencias por inyección y algunos
    # módulos las invocan desde diccionarios, así que hay excepciones declaradas. Sirve para lo
    # que importa: que una función nueva no se quede sin conectar sin que nada avise.
    from pathlib import Path as _Ruta

    EXENTAS = {
        # Se invocan por inyección de dependencias, no por nombre
        "obtener_sesion", "usuario_actual", "requiere_clave_vigente",
        # Se resuelven desde diccionarios de columnas de los reportes
        "columnas_controles", "columnas_planes", "columnas_eventos", "columnas_indicadores",
        "columnas_mediciones", "columnas_apetito", "columnas_seguimiento",
        "columnas_areas", "columnas_procesos", "columnas_activos",
        "columnas_proyectos", "columnas_tareas",
        # Punto de entrada de cada guion
        "main",
    }

    fuentes = {
        f: f.read_text()
        for f in list(_Ruta("app").rglob("*.py")) + list(_Ruta("scripts").rglob("*.py"))
        if "__pycache__" not in str(f)
    }
    todo = " ".join(fuentes.values())

    sin_conectar = []
    for archivo, texto in fuentes.items():
        if archivo.name in ("router.py", "models.py", "schemas.py"):
            continue
        for m in re.finditer(r"^def ([a-z][a-z0-9_]*)\(", texto, re.M):
            nombre = m.group(1)
            if nombre in EXENTAS or nombre.startswith("_"):
                continue
            if len(re.findall(rf"\b{nombre}\s*\(", todo)) <= 1:
                sin_conectar.append(f"{archivo.name}:{nombre}")

    verificar(
        "Ninguna función pública queda definida sin que nadie la llame",
        not sin_conectar,
        f"{sum(len(re.findall(r'^def ', t, re.M)) for t in fuentes.values())} funciones revisadas"
        if not sin_conectar else "; ".join(sorted(sin_conectar)),
    )

    print("\n── Los formularios envían campos que la API acepta ─────────────────")

    # Esta comprobación existe porque el caso ocurrió dos veces seguidas: un diálogo de
    # modificación enviaba «titulo» y «descripcion» a un endpoint que espera «accion» y «origen»,
    # y además el selector de responsable viajaba en el envío como campo desconocido. Los dos
    # producían el mismo aviso —«Extra inputs are not permitted»— que le llega a quien usa el
    # sistema y no dice nada útil.
    #
    # Se comprueban los esquemas que prohíben campos extra: si el formulario nombra un campo que
    # el esquema no declara, el envío se rechaza entero.
    from app.modules.controles.router import ControlActualizar
    from app.modules.planes.router import PlanActualizar

    ESQUEMAS = {
        "dialogoModificarControl": ControlActualizar,
        "dialogoModificarPlan": PlanActualizar,
    }
    codigo_vistas = {f.name: f.read_text() for f in (JS / "vistas").glob("*.js")}
    desconocidos = []
    for funcion, esquema in ESQUEMAS.items():
        cuerpo = ""
        for texto in codigo_vistas.values():
            m = re.search(rf"function {funcion}\(.*?\n\}}\n", texto, re.S)
            if m:
                cuerpo = m.group(0)
                break
        if not cuerpo:
            desconocidos.append(f"{funcion}: no se encontró en las vistas")
            continue
        # Los nombres que el formulario declara, y los que el ayudante de responsable aporta
        nombres = set(re.findall(r"(?:entrada|area|lista)\('(\w+)'", cuerpo))
        if "camposResponsable" in cuerpo:
            nombres |= {"responsable", "correo_responsable"}
        sobran = sorted(nombres - set(esquema.model_fields))
        if sobran:
            desconocidos.append(f"{funcion} envía {sobran}, que {esquema.__name__} no acepta")

    verificar(
        "Los diálogos de modificación solo envían campos que su esquema declara",
        not desconocidos,
        "el selector de responsable no viaja en el envío: es un control, no un dato"
        if not desconocidos else "; ".join(desconocidos),
    )

    codigo_ui_resp = (JS / "ui.js").read_text()
    verificar(
        "Y el selector de cuentas se excluye del envío quitándole el nombre",
        "selector.removeAttribute('name')" in codigo_ui_resp,
        "un control de la interfaz no es un dato del formulario",
    )

    print("\n── El código no depende del motor de base de datos ─────────────────")

    # La empresa puede exigir SQL Server, PostgreSQL u otro motor. Todo pasa por SQLAlchemy, así
    # que cambiar de motor es cambiar DATABASE_URL — pero solo si nada en el código asume SQLite.
    from pathlib import Path as _R2

    fuentes_py = {
        f: f.read_text() for f in _R2("app").rglob("*.py") if "__pycache__" not in str(f)
    }
    ataduras = []
    for archivo, texto in fuentes_py.items():
        if archivo.name == "database.py":
            continue   # ahí vive el aislamiento, con su guarda «es_sqlite»
        for marca in ("PRAGMA", "sqlite3", "sqlite_master", "AUTOINCREMENT"):
            if marca in texto:
                ataduras.append(f"{archivo.name}: {marca}")

    verificar(
        "Ningún módulo usa SQL propio de SQLite",
        not ataduras,
        "lo específico del motor vive aislado en database.py, tras su guarda"
        if not ataduras else "; ".join(ataduras),
    )

    codigo_bd = (_R2("app") / "core" / "database.py").read_text()
    verificar(
        "Y lo específico de SQLite está tras una guarda, no siempre activo",
        "if es_sqlite:" in codigo_bd and "check_same_thread" in codigo_bd,
        "con otro motor esas opciones no se aplican",
    )

    from sqlalchemy import String as _S, Text as _T

    from app.domain.models import Base as _Base

    sin_longitud = [
        f"{t.name}.{c.name}"
        for t in _Base.metadata.sorted_tables for c in t.columns
        if isinstance(c.type, _S) and not isinstance(c.type, _T) and c.type.length is None
    ]
    verificar(
        "Toda columna de texto acotado declara su longitud",
        not sin_longitud,
        "SQL Server rechaza un VARCHAR sin longitud, y SQLite lo acepta sin protestar"
        if not sin_longitud else "; ".join(sin_longitud),
    )

    # El DDL para SQL Server debe salir con NVARCHAR y no con VARCHAR. Con VARCHAR, SQL Server
    # guarda un byte por carácter según la página de códigos del servidor: «Créditos» y «Ñandú»
    # se corrompen al insertarse y nada falla. Es el peor tipo de defecto — datos malos en
    # silencio— y por eso se comprueba en cada ejecución.
    from sqlalchemy.dialects import mssql as _mssql
    from sqlalchemy.schema import CreateTable as _CreateTable

    from app.core import database as _bd  # noqa: F401  (registra los ajustes de tipo)
    from app.domain.models import Base as _Modelos

    ddl = "\n".join(
        str(_CreateTable(t).compile(dialect=_mssql.dialect()))
        for t in _Modelos.metadata.sorted_tables
    )
    import re as _re3

    varchar_pelado = _re3.findall(r"(?<!N)VARCHAR", ddl)
    verificar(
        "El esquema para SQL Server usa NVARCHAR y no VARCHAR",
        not varchar_pelado,
        f"{ddl.count('NVARCHAR')} columnas de texto en Unicode"
        if not varchar_pelado
        else f"{len(varchar_pelado)} columna(s) en VARCHAR: perderían las tildes al insertarse",
    )
    verificar(
        "Y las marcas de tiempo usan DATETIME2, que conserva los microsegundos",
        "DATETIME2" in ddl and ddl.count("DATETIME2") >= 20,
        "DATETIME redondea a 3,33 ms y dos asientos del mismo instante perderían su orden",
    )

    verificar(
        "Existe el guion que lleva los datos a otro motor",
        (_R2("scripts") / "migrar_base.py").exists(),
        "cambiar el motor sin llevar lo registrado no sirve de nada",
    )
    # Comprobaciones nacidas de un fallo real en un SQL Server: el primer esquema generado no se
    # pudo ejecutar. Las claves foráneas iban en línea dentro de cada CREATE TABLE, sin nombre y
    # con acciones de borrado que SQL Server rechaza por rutas de cascada convergentes; y los «GO»
    # intermedios convertían el primer error en una cascada que lo sepultaba.
    import subprocess as _sp

    _sp.run(
        ["python3", "scripts/generar_sql.py", "--solo-esquema", "--salida", "/tmp/_ddl_prueba"],
        capture_output=True, check=False,
    )
    ddl_generado = _R2("/tmp/_ddl_prueba/01_esquema.sql")
    if ddl_generado.exists():
        texto_ddl = ddl_generado.read_text()
        cuerpo = "\n".join(
            l for l in texto_ddl.splitlines() if not l.strip().startswith("--"))

        verificar(
            "El esquema añade las claves foráneas al final, no dentro de cada CREATE TABLE",
            "ALTER TABLE" in cuerpo and "FOREIGN KEY" not in cuerpo.split("ALTER TABLE")[0],
            "en línea, una tabla creada antes que su destino da «references invalid table»",
        )
        verificar(
            "Y cada una lleva nombre propio",
            cuerpo.count("ADD CONSTRAINT [FK_") == cuerpo.count("ALTER TABLE ["),
            f"{cuerpo.count('ADD CONSTRAINT [FK_')} restricciones nombradas: sin nombre, el "
            "error no dice cuál falló",
        )
        verificar(
            "Ninguna clave foránea declara acción de borrado",
            "ON DELETE" not in cuerpo,
            "SQL Server rechaza varias rutas de cascada convergentes (error 1785), y este "
            "modelo las tiene",
        )
        verificar(
            "El esquema es un solo lote, con un único GO al final",
            cuerpo.count("\nGO") == 1 and cuerpo.rstrip().endswith("GO"),
            "con GO en medio, un error se deshace pero la ejecución sigue y sepulta la causa",
        )

    verificar(
        "Existe el diagnóstico que dice a qué base está conectado el sistema",
        (_R2("scripts") / "revisar_conexion.py").exists(),
        "«no usa la base nueva» tiene cinco causas que sin mirar dentro no se distinguen",
    )
    # run.py llama a _motor_legible para el membrete. Si la función no existiera, el sistema
    # caería al arrancar con un NameError y nadie podría entrar. Pasó al insertarla: el ancla del
    # reemplazo no coincidía, así que la llamada quedó sin su función.
    fuente_run = (_R2("run.py")).read_text()
    verificar(
        "Y run.py define las funciones que su membrete invoca",
        "def _motor_legible" in fuente_run
        and fuente_run.index("def _motor_legible") < fuente_run.index("_motor_legible(settings"),
        "una llamada sin su función haría caer el arranque con NameError",
    )

    verificar(
        "Y el que genera los scripts SQL para entregarlos al administrador de la base",
        (_R2("scripts") / "generar_sql.py").exists(),
        "en una empresa el DBA ejecuta scripts, no deja que la aplicación cree tablas",
    )

    print("\n── El detalle separa registrar de modificar ─────────────────────────")

    detalles = (JS / "vistas" / "detalles.js").read_text()

    # Cada acción del detalle debe estar condicionada al permiso que le corresponde. Lo que
    # importa es la distinción: registrar añade información y modificar cambia lo registrado, así
    # que un perfil de registro no debe ver el botón de modificar.
    ESPERADOS = {
        "control:evaluar": "evaluar un control es registrar una calificación",
        "control:editar": "modificar el control cambia lo registrado",
        "plan:avanzar": "reportar el avance es registrar",
        "plan:editar": "modificar el plan cambia su alcance",
        "evento:editar": "modificar un evento cambia lo registrado",
    }
    faltan = [p for p in ESPERADOS if f"puede('{p}')" not in detalles]
    verificar(
        "Cada acción del detalle está condicionada a su propio permiso",
        not faltan,
        f"{len(ESPERADOS)} acciones condicionadas" if not faltan
        else f"sin condición: {faltan}",
    )
    verificar(
        "Y el botón de modificar nunca depende de un permiso de registro",
        "puede('plan:avanzar') && acciones.modificar" not in detalles
        and "puede('control:evaluar') && acciones.modificar" not in detalles,
        "quien solo registra no debe poder cambiar lo que ya está",
    )
    verificar(
        "Las acciones cierran el detalle antes de abrir su diálogo",
        "function encadenar" in detalles and "cerrarDialogo({ forzar: true })" in detalles,
        "dos diálogos apilados obligan a resolver qué pasa al cerrar el de arriba",
    )

    print("\n── Las listas de importación no tienen nombres vacíos ──────────────")

    # `node --check` acepta «import { a, , b }» sin protestar, pero el navegador falla al evaluar
    # el módulo. El síntoma es desconcertante: la aplicación no arranca y el botón de ingresar se
    # queda en «Cargando…», sin nada en la pantalla que indique la causa. Pasó al limpiar unas
    # importaciones con expresiones regulares.
    listas_rotas = []
    for archivo in sorted(JS.rglob("*.js")):
        texto = archivo.read_text()
        for m in re.finditer(r"import \{([^}]*)\}", texto, re.S):
            nombres = m.group(1).replace("\n", " ").split(",")
            # El último puede estar vacío: la coma final es válida
            if any(not x.strip() for x in nombres[:-1]):
                listas_rotas.append(archivo.name)
                break
    verificar(
        "Ninguna lista de importación tiene un nombre vacío",
        not listas_rotas,
        "una coma doble no la detecta el comprobador de sintaxis, pero rompe el arranque"
        if not listas_rotas else f"con comas dobles: {sorted(set(listas_rotas))}",
    )

    print("\n── La política de contenido admite lo que la interfaz usa ──────────")

    # Esta comprobación existe porque el caso ya ocurrió: se cambió la carga del código QR a
    # «fetch» más «createObjectURL», que produce una dirección «blob:», y la política solo
    # admitía «self» y «data:». El navegador bloqueó la imagen y apareció el icono de imagen
    # rota. Nada en el servidor falla, así que ninguna prueba de la API lo veía.
    from fastapi.testclient import TestClient as _Cliente

    with _Cliente(app) as cliente_csp:
        politica = cliente_csp.get("/").headers.get("Content-Security-Policy", "")

    def admite(directiva: str, valor: str) -> bool:
        for parte in politica.split(";"):
            if parte.strip().startswith(directiva):
                return valor in parte
        return False

    esquemas = {
        "createObjectURL": ("img-src", "blob:", "las direcciones blob: de createObjectURL"),
        "URL.createObjectURL": ("img-src", "blob:", "las direcciones blob:"),
    }
    conflictos = []
    for archivo in sorted(JS.rglob("*.js")):
        texto = sin_comentarios_js(archivo.read_text())
        for marca, (directiva, valor, descripcion) in esquemas.items():
            if marca in texto and not admite(directiva, valor):
                conflictos.append(f"{archivo.name} usa {descripcion}, y {directiva} no lo admite")

    verificar(
        "La interfaz no usa ningún esquema de dirección que la política bloquee",
        not conflictos,
        f"img-src admite: {[p.strip() for p in politica.split(';') if 'img-src' in p]}"
        if not conflictos else "; ".join(conflictos),
    )

    verificar(
        "Y la política sigue siendo estrecha: sin «unsafe-inline» en los scripts",
        "script-src 'self'" in politica and "unsafe-inline" not in politica.split("style-src")[0],
        "ampliarla para resolver un problema de una pantalla la debilita para todo el sistema",
    )

    print("\n── El menú de la cuenta está bien construido ───────────────────────")

    armazon = (JS.parent / "index.html").read_text()

    # Lo que hay que impedir es que la IDENTIDAD DE LA SESIÓN vuelva al pie del menú, donde
    # ocupaba un tercio de la altura para mostrar algo que no se consulta ni una vez por
    # sesión. La regla anterior prohibía el selector «riel-pie» entero, y eso también
    # prohibía usar ese espacio para algo que no compite con nada —la marca, atenuada y sin
    # interacción—. Se comprueba la intención, no el nombre de una clase.
    import re as _re

    _pie = _re.search(
        r'<div class="riel-pie"(.*?)</div>\s*</aside>', armazon, _re.S
    )
    _contenido_pie = _pie.group(1) if _pie else ""
    verificar(
        "La identidad de la sesión vive en el membrete, no en el pie del menú lateral",
        'class="cuenta"' in armazon and 'id="cuenta-menu"' in armazon
        and "cuenta" not in _contenido_pie
        and not _re.search(r"<(button|a)\b", _contenido_pie)
        and (not _pie or 'aria-hidden="true"' in _pie.group(0)),
        "el menú lateral queda para las secciones, que son lo que se usa",
    )
    verificar(
        "El botón del círculo se anuncia como desplegable a un lector de pantalla",
        'aria-haspopup="menu"' in armazon and 'aria-expanded="false"' in armazon
        and 'role="menu"' in armazon and 'role="menuitem"' in armazon,
    )
    codigo_app = (JS / "app.js").read_text()
    verificar(
        "Y se cierra por las tres vías: pulsar fuera, Escape y elegir una opción",
        all(x in codigo_app for x in (
            "cerrarMenuCuenta", "'Escape'", "menuCuenta.contains", ".cuenta-opcion",
        )),
        "sin las tres, el menú se queda abierto estorbando o sin salida por teclado",
    )

    print("\n── La interfaz que se sirve es la que está en el disco ──────────────")

    from fastapi.testclient import TestClient

    with TestClient(app) as cliente:
        sin_revalidar = []
        for ruta in ("/", "/js/app.js", "/css/sgr.css", "/js/vistas/gobierno.js"):
            r = cliente.get(ruta)
            if r.headers.get("Cache-Control") != "no-cache":
                sin_revalidar.append(f"{ruta}: {r.headers.get('Cache-Control')}")
        verificar(
            "Los archivos de la interfaz piden revalidación antes de usarse",
            not sin_revalidar,
            "sin esto, tras actualizar el sistema el navegador sigue ejecutando la versión "
            "anterior contra la API nueva" if not sin_revalidar else str(sin_revalidar),
        )
        primero = cliente.get("/js/app.js")
        segundo = cliente.get("/js/app.js",
                              headers={"If-None-Match": primero.headers.get("etag", "")})
        verificar(
            "Y la revalidación no cuesta ancho de banda cuando no cambió nada",
            segundo.status_code == 304 and not segundo.content,
            "responde 304 sin cuerpo",
        )

    print("\n── Los permisos que la interfaz consulta existen ────────────────────")

    from app.core import security

    validos = set(security.PERMISOS)
    inventados: list[str] = []
    revisados = 0
    for archivo in sorted(JS.rglob("*.js")):
        for permiso in re.findall(r"puede\(['\"]([\w:]+)['\"]\)", archivo.read_text()):
            revisados += 1
            if permiso not in validos:
                inventados.append(f"{archivo.name}: {permiso}")
        for permiso in re.findall(r"['\"]([a-z]+:[a-z_]+)['\"]", archivo.read_text()):
            if permiso.split(":")[0] in {
                "riesgo", "control", "plan", "evento", "kri", "usuario", "catalogo",
                "config", "reporte", "auditoria", "evidencia", "apetito", "actividad",
                "registro",
            }:
                revisados += 1
                if permiso not in validos:
                    inventados.append(f"{archivo.name}: {permiso}")

    verificar(
        "Ningún permiso referenciado en la interfaz ha dejado de existir",
        not inventados,
        f"{revisados} referencias revisadas" if not inventados
        else "; ".join(sorted(set(inventados))[:4]),
    )


    print("\n── Los guiones de carga producen datos que el sistema puede servir ──")

    # Este bloque existe por un error concreto: un guion de demostración guardó «Primera» en
    # una columna de tipo entero. SQLite no aplica los tipos, así que lo aceptó, y el sistema
    # sólo reventó después, al serializar la respuesta, tumbando toda pantalla que listara
    # áreas. Comprobar los TIPOS de lo que se escribe es lo que lo habría atajado.
    import ast as _ast

    _demo = _Ruta("scripts/demo_chinchin.py")
    if _demo.exists():
        _arbol = _ast.parse(_demo.read_text())
        _textos_en_enteros = []
        from app.domain.models import Area as _Area

        _enteras = {
            c.name for c in _Area.__table__.columns
            if str(c.type).upper().startswith("INT")
        }
        for _nodo in _ast.walk(_arbol):
            if not isinstance(_nodo, _ast.keyword) or _nodo.arg not in _enteras:
                continue
            if isinstance(_nodo.value, _ast.Constant) and isinstance(_nodo.value.value, str):
                _textos_en_enteros.append(f"{_nodo.arg}={_nodo.value.value!r}")
        verificar(
            "El guion de demostración no escribe texto en columnas numéricas",
            not _textos_en_enteros,
            " · ".join(_textos_en_enteros) or "línea de defensa y demás enteros, correctos",
        )
    # (El resumen va al FINAL de la función, no acá. Estaba en este punto y cortaba la suite
    #  en seco: todo lo que se verificaba después no llegaba nunca a contarse, así que el
    #  guion podía terminar diciendo «pasaron» con errores impresos en pantalla, y el
    #  orquestador lo daba por bueno.)
    # ── Plantillas de aviso ──────────────────────────────────────────────────
    print("\n── El texto de los avisos y sus variables concuerdan ────────────────")

    import re as _re
    from app.modules.notificaciones.service import TEXTOS_DE_FABRICA
    from app.modules.notificaciones import plantillas as _pl

    huerfanas = []
    for disp, txt in TEXTOS_DE_FABRICA.items():
        admitidas = _pl.variables_de(disp)
        for cual in ("asunto", "cuerpo"):
            for v in _re.findall(r"\{([a-zA-Z_]\w*)\}", txt[cual]):
                if v not in admitidas:
                    huerfanas.append(f"{disp}.{cual}:{{{v}}}")
    verificar(
        "Ningún texto de fábrica usa una variable que la regla no ofrece",
        not huerfanas,
        ", ".join(huerfanas) or f"{len(TEXTOS_DE_FABRICA)} textos revisados",
    )

    sin_texto = set(_pl.VARIABLES) - set(TEXTOS_DE_FABRICA)
    verificar(
        "Toda regla con variables declaradas tiene su texto de fábrica",
        not sin_texto,
        ", ".join(sorted(sin_texto)) or f"{len(_pl.VARIABLES)} reglas",
    )

    from app.modules.notificaciones.service import EVALUADORES
    verificar(
        "Y todo disparador que el sistema sabe evaluar tiene texto y variables",
        set(EVALUADORES) <= set(TEXTOS_DE_FABRICA) and set(EVALUADORES) <= set(_pl.VARIABLES),
        ", ".join(sorted(set(EVALUADORES) - set(TEXTOS_DE_FABRICA))) or "los 11 disparadores",
    )

    # ── Los buscadores ───────────────────────────────────────────────────────
    print("\n── Los buscadores miran campos que la API devuelve ─────────────────")

    import re as _re2

    def _campos_de_salida(ruta: str) -> set | None:
        """
        Los campos que declara el esquema de respuesta de una ruta de listado.

        Se leen del documento OpenAPI y no recorriendo `app.routes`, porque FastAPI anida los
        enrutadores incluidos y la lista de primer nivel no los contiene. El documento es la
        descripción pública de la API: si algo no está ahí, tampoco le llega al navegador.
        """
        from app.main import app as _app

        esquema = _app.openapi()
        operacion = esquema["paths"].get(ruta, {}).get("get")
        if not operacion:
            return None
        cuerpo = operacion["responses"]["200"]["content"]["application/json"]["schema"]
        referencia = (cuerpo.get("items") or cuerpo).get("$ref", "")
        nombre = referencia.rsplit("/", 1)[-1]
        definicion = esquema["components"]["schemas"].get(nombre)
        return set(definicion["properties"]) if definicion else None

    # Cada buscador concatena varios campos de la fila. Si uno no existe, no falla nada: el
    # filtro simplemente deja de encontrar por ese dato, en silencio. Es el tipo de error que
    # nadie reporta porque parece que «no había resultados».
    BUSCADORES = [
        ("/api/controles", "app/static/js/vistas/tratamiento.js",
         "texto: c => [c.codigo, c.nombre, c.descripcion, c.naturaleza"),
        ("/api/planes", "app/static/js/vistas/tratamiento.js",
         "texto: p => [p.codigo, p.accion"),
        ("/api/eventos", "app/static/js/vistas/vigilancia.js",
         "texto: e => [e.codigo, e.titulo"),
        ("/api/kris", "app/static/js/vistas/vigilancia.js",
         "texto: k => [k.codigo, k.nombre"),
    ]

    inventados = []
    revisados = 0
    for ruta, archivo, marca_ in BUSCADORES:
        fuente = _Ruta(archivo).read_text()
        if marca_ not in fuente:
            inventados.append(f"{ruta}: no se encontró su buscador")
            continue
        i = fuente.index(marca_)
        j = fuente.index("].join(' ')", i)
        pedidos = _re2.findall(r"[a-z]\.([a-z_]+)", fuente[i:j])
        # Se compara contra el esquema de salida de la ruta, no contra una respuesta: así la
        # comprobación no depende de que haya datos cargados ni de iniciar sesión.
        campos = _campos_de_salida(ruta)
        if campos is None:
            inventados.append(f"{ruta}: no se encontró su esquema de salida")
            continue
        revisados += len(pedidos)
        inventados += [f"{ruta}.{x}" for x in pedidos if x not in campos]

    verificar(
        "Ningún buscador filtra por un campo que la API no devuelve",
        not inventados,
        ", ".join(inventados) or f"{revisados} campos revisados en {len(BUSCADORES)} pantallas",
    )

    for archivo, cuantos in (("app/static/js/vistas/gobierno.js", 4),
                             ("app/static/js/vistas/tratamiento.js", 2),
                             ("app/static/js/vistas/vigilancia.js", 2)):
        fuente = _Ruta(archivo).read_text()
        verificar(
            f"Los buscadores de {_Ruta(archivo).name} están en su sitio",
            fuente.count("buscador({") == cuantos,
            f"{fuente.count('buscador({')} de {cuantos}",
        )

    import warnings as _warn

    with _warn.catch_warnings(record=True) as avisos:
        _warn.simplefilter("always")
        _App.openapi_schema = None
        _App.openapi()
    duplicadas = [str(a.message) for a in avisos if "Duplicate Operation ID" in str(a.message)]
    verificar(
        "Ninguna ruta está registrada dos veces",
        not duplicadas,
        (duplicadas[0][:90] if duplicadas
         else "una ruta duplicada deja la segunda muerta, sin que nada falle"),
    )

    # ── Largos de texto ──────────────────────────────────────────────────────
    print("\n── Los límites de texto concuerdan en las tres capas ───────────────")

    from app.domain import models as _mod
    from app.modules.importacion.plantillas import PLANTILLAS as _PL, MODELOS as _MOD

    # El modelo, el esquema de la API y la plantilla de importación tienen que coincidir. Si la
    # plantilla admite más que el modelo, la carga entera se deshace en la base con un error de
    # ODBC que no dice qué fila arreglar. Si el esquema admite menos que el modelo, la API
    # guarda el dato y luego revienta al DEVOLVERLO, dejando el listado caído.
    # Antes de comparar largos: que los nombres de modelo del mapa existan de verdad. Uno mal
    # escrito no rompe nada visible —la plantilla simplemente se queda sin límites— y deja la
    # comprobación de largos apagada justo donde hacía falta.
    inexistentes = [
        f"{clave} → {nombre}" for clave, nombre in _MOD.items()
        if not hasattr(_mod, nombre)
    ]
    verificar(
        "Cada plantilla apunta a un modelo que existe",
        not inexistentes,
        ", ".join(inexistentes) or f"{len(_MOD)} plantillas con modelo declarado",
    )

    desajustes = []
    for clave, plantilla in _PL.items():
        nombre_modelo = _MOD.get(clave)
        if not nombre_modelo:
            continue
        tabla = getattr(getattr(_mod, nombre_modelo), "__table__", None)
        if tabla is None:
            continue
        for columna in plantilla.columnas:
            if columna.campo not in tabla.c:
                continue
            largo_base = getattr(tabla.c[columna.campo].type, "length", None)
            if largo_base and columna.largo and columna.largo > largo_base:
                desajustes.append(
                    f"{clave}.{columna.campo}: plantilla {columna.largo} > base {largo_base}"
                )

    verificar(
        "Ninguna plantilla admite más caracteres de los que acepta la base",
        not desajustes,
        ", ".join(desajustes) or f"{len(_PL)} plantillas revisadas",
    )

    from app.modules.catalogos.router import (
        ProcesoEntrada as _PE, ProcesoSalida as _PS,
        SubprocesoEntrada as _SE, SubprocesoSalida as _SS,
    )

    def _tope(esquema, campo):
        for x in esquema.model_fields[campo].metadata:
            if hasattr(x, "max_length"):
                return x.max_length
        return None

    from app.modules.riesgos.schemas import RiesgoCrear as _RC
    from app.modules.kri.router import KriCrear as _KC
    from app.modules.eventos.router import EventoCrear as _EC
    from app.modules.catalogos.router import AreaEntrada as _AE

    cortos = [
        f"{e.__name__}.{campo} = {_tope(e, campo)}"
        for e, tabla, campo in (
            (_PE, _mod.Proceso, "nombre"), (_PS, _mod.Proceso, "nombre"),
            (_SE, _mod.Subproceso, "nombre"), (_SS, _mod.Subproceso, "nombre"),
            (_RC, _mod.Riesgo, "nombre"), (_KC, _mod.Kri, "nombre"),
            (_EC, _mod.EventoRiesgo, "titulo"), (_AE, _mod.Area, "nombre"),
        )
        if (_tope(e, campo) or 0) < tabla.__table__.c[campo].type.length
    ]
    verificar(
        "Ningún esquema de la API acepta menos que su columna en la base",
        not cortos,
        ", ".join(cortos)
        or f"≤ {_mod.Riesgo.__table__.c.nombre.type.length} caracteres en los ocho esquemas",
    )

    # ── Importaciones de la interfaz ─────────────────────────────────────────
    print("\n── Cada vista importa lo que usa ───────────────────────────────────")

    # Un nombre usado y no importado NO rompe la carga del módulo: revienta cuando alguien
    # pulsa el botón que lo ejecuta, y como el fallo ocurre dentro de un `async`, la promesa
    # queda sin resolver y el botón se queda diciendo «Comprobando…» para siempre. Es
    # indistinguible de un servidor que no responde, y así se perdió una tarde persiguiendo
    # un problema de correo que era esto.
    import re as _re3

    _ui = _Ruta("app/static/js/ui.js").read_text()
    _exportados = set(_re3.findall(r"^export (?:async )?(?:function|const|let) (\w+)",
                                   _ui, _re3.M))

    _huerfanos = []
    _revisados = 0
    for _archivo in sorted(_Ruta("app/static/js").rglob("*.js")):
        if _archivo.name == "ui.js":
            continue
        _src = _archivo.read_text()
        _imp = _re3.search(r"import \{([^}]+)\} from '(?:\.\./)?ui\.js'", _src)
        if not _imp:
            continue
        _revisados += 1
        _importados = {x.strip() for x in _imp.group(1).replace("\n", " ").split(",")
                       if x.strip()}
        _cuerpo = _src[_imp.end():]
        # Lo que el propio archivo define no hace falta importarlo.
        _propios = set(_re3.findall(r"^(?:async )?function (\w+)", _cuerpo, _re3.M))
        _propios |= set(_re3.findall(r"^(?:const|let) (\w+)\s*=", _cuerpo, _re3.M))
        for _nombre in _exportados - _importados - _propios:
            if _re3.search(rf"(?<![\w.]){_re3.escape(_nombre)}\s*\(", _cuerpo):
                _huerfanos.append(f"{_archivo.name}:{_nombre}")

    verificar(
        "Ninguna vista usa algo de ui.js sin importarlo",
        not _huerfanos,
        ", ".join(_huerfanos) or f"{_revisados} vistas revisadas",
    )

    # ── Largo de los campos descriptivos ─────────────────────────────────────
    from sqlalchemy import String as _Str, Text as _Txt
    from app.core.database import Base as _Base

    # Todo texto que una persona escribe a partir de su documentación admite al menos 200.
    # Ajustar el límite a lo que se vio el día del problema —200, luego 255— hizo chocar tres
    # veces con la misma pared. Los códigos, estados y clasificaciones salen de catálogos y
    # son cortos por definición: se excluyen por nombre.
    _ACOTADOS = (
        "codigo", "usuario", "estado", "tipo", "clase", "canal", "accion", "origen_ip",
        "criticidad", "severidad", "prioridad", "frecuencia", "unidad", "moneda", "sentido",
        "naturaleza", "efectividad", "solidez", "semaforo", "entra_", "hash", "clave",
        "token", "ruta", "agente", "correo", "telefono", "nivel", "periodo", "grupo",
        "entidad", "metodo", "operacion", "sha256", "huella", "secreto", "disparador",
        "clasificacion", "factor_ro", "dimension_si", "categoria", "valoracion",
        "estrategia", "origen", "desestimado_por", "revocado_por", "nombre_original",
        "nombre_almacenado",
        # Identificadores técnicos de formato fijo que emite el estándar WebAuthn, no texto
        # que alguien escriba: ampliarlos no arreglaría nada y confundiría sobre su origen.
        "aaguid", "transportes",
    )
    _estrechos = [
        f"{tabla.name}.{c.name}={c.type.length}"
        for tabla in _Base.metadata.sorted_tables for c in tabla.columns
        if isinstance(c.type, _Str) and not isinstance(c.type, _Txt)
        and c.type.length and c.type.length < 200
        and not any(k in c.name for k in _ACOTADOS)
    ]
    verificar(
        "Ningún campo descriptivo se queda por debajo de 200 caracteres",
        not _estrechos,
        ", ".join(_estrechos) or "los nombres reales de la entidad rondan los 350",
    )

    # ── Ampliar una columna con índice encima ────────────────────────────────
    print("\n── Ampliar una columna retira y recrea su índice ───────────────────")

    from app.core.migraciones import _plan_de_ampliacion as _plan

    # SQL Server responde «The index is dependent on column» y aborta el ALTER. Hay que
    # retirar lo que depende de la columna, alterarla y volver a crearlo, EN ESE ORDEN.
    # No hay SQL Server donde probarlo, así que se verifican las sentencias.
    _p = _plan("mssql", "perfil_acceso", "nombre", 200, False,
               [{"name": "ix_perfil_acceso_nombre", "column_names": ["nombre"],
                 "unique": True}], [])
    verificar(
        "El plan retira el índice, altera y lo recrea, en ese orden",
        _p is not None and len(_p) == 3
        and _p[0].startswith("DROP INDEX") and "ON perfil_acceso" in _p[0]
        and _p[1].startswith("ALTER TABLE perfil_acceso ALTER COLUMN")
        and _p[2].startswith("CREATE UNIQUE INDEX"),
        " · ".join(x.split(" ")[0] + " " + x.split(" ")[1] for x in (_p or [])),
    )
    verificar(
        "Y conserva que el índice era ÚNICO",
        _p is not None and "UNIQUE" in _p[2],
        "recrearlo sin la unicidad admitiría duplicados sin que nada avisara",
    )

    _sin = _plan("mssql", "riesgo", "nombre", 500, False, [], [])
    verificar(
        "Una columna sin índice se altera de una sola sentencia",
        _sin is not None and len(_sin) == 1,
    )

    _raro = _plan("mssql", "control", "nombre", 500, False,
                  [{"name": "ix", "column_names": ["nombre"], "unique": False,
                    "dialect_options": {"mssql_include": ["codigo"]}}], [])
    verificar(
        "Un índice que no se puede recrear con fidelidad se omite, no se degrada",
        _raro is None,
        "recrear un índice distinto del que había, sin que nadie lo note, es peor que "
        "dejar la columna corta y decirlo",
    )


    print("\n── Un dato con el tipo equivocado no tumba una pantalla ────────────")

    # Pasó de verdad: un guion de carga guardó «Primera» en una columna INTEGER. SQLite lo
    # aceptó —no aplica tipos— y el sistema devolvía un 500 al serializar, dejando sin
    # funcionar toda pantalla que listara áreas. Dos capas lo cubren ahora.
    import sqlite3 as _sq
    import tempfile as _tmp

    from sqlalchemy import create_engine as _motor_de, text as _sql

    from app.core.migraciones import normalizar_enteros as _normalizar
    from app.modules.catalogos.router import AreaSalida as _AreaSalida

    _dir = _tmp.mkdtemp(prefix="sgr-tipos-")
    _ruta = f"{_dir}/tipos.db"
    _con = _sq.connect(_ruta)
    _con.execute(
        "CREATE TABLE area (id INTEGER PRIMARY KEY, codigo VARCHAR(20), nombre VARCHAR(200), "
        "responsable VARCHAR(160), correo_responsable VARCHAR(160), "
        "linea_defensa INTEGER NOT NULL, activo BOOLEAN, creado_en DATETIME, "
        "actualizado_en DATETIME)"
    )
    _con.execute(
        "INSERT INTO area (id, codigo, nombre, linea_defensa, activo) "
        "VALUES (1,'OPG','Operaciones','Primera',1)"
    )
    _con.commit()
    _con.close()

    _m = _motor_de(f"sqlite:///{_ruta}")
    _arreglados = _normalizar(_m)
    _valor = _m.connect().exec_driver_sql(
        "SELECT linea_defensa, typeof(linea_defensa) FROM area WHERE id=1"
    ).fetchone()
    _m.dispose()
    verificar(
        "El arranque normaliza un entero guardado como texto",
        _valor == (1, "integer") and _arreglados,
        f"«Primera» → {_valor[0]} ({_valor[1]})  ·  sin esto hay que ejecutar un guion que "
        "nadie sabe que existe",
    )

    _salida = _AreaSalida.model_validate({
        "id": 1, "codigo": "OPG", "nombre": "Operaciones",
        "linea_defensa": "Tercera", "activo": True,
    })
    verificar(
        "Y la salida tolera uno que se cuele después, sin devolver 500",
        _salida.linea_defensa == 3,
        "una fila mala debe ensuciar esa fila, no derribar la pantalla entera",
    )

    print("\n── El esquema es válido en PostgreSQL, no sólo en SQLite ───────────")

    from sqlalchemy.dialects import postgresql as _pg
    from sqlalchemy.schema import CreateIndex as _CrearIndice, CreateTable as _CrearTabla

    _dialecto = _pg.dialect()
    _incompatibles = []
    for _tabla in _Base.metadata.sorted_tables:
        try:
            str(_CrearTabla(_tabla).compile(dialect=_dialecto))
            for _indice in _tabla.indexes:
                str(_CrearIndice(_indice).compile(dialect=_dialecto))
        except Exception as _exc:  # noqa: BLE001
            _incompatibles.append(f"{_tabla.name}: {_exc}")
    verificar(
        "Las tablas del modelo se generan igual en PostgreSQL",
        not _incompatibles,
        " · ".join(_incompatibles)
        or f"{len(_Base.metadata.sorted_tables)} tablas, sin tipos atados a SQLite",
    )

    # Y que nadie meta SQL propio de SQLite fuera del módulo que se ramifica por dialecto.
    _solo_sqlite = []
    for _archivo in _Ruta("app").rglob("*.py"):
        if _archivo.name == "migraciones.py" or "__pycache__" in str(_archivo):
            continue
        _texto = _archivo.read_text()
        for _marca in ("typeof(", "rowid", "AUTOINCREMENT", "PRAGMA "):
            if _marca in _texto and "es_sqlite" not in _texto:
                _solo_sqlite.append(f"{_archivo.name}: {_marca}")
    verificar(
        "Ningún módulo usa SQL propio de SQLite fuera de las migraciones",
        not _solo_sqlite,
        " · ".join(_solo_sqlite) or "el código de la aplicación es agnóstico del motor",
    )

    print("\n── El ingreso: orden de las vías y ambiente por hora ───────────────")

    _ingreso = (JS.parent / "index.html").read_text()
    _pos_micro = _ingreso.find('id="ingreso-corporativo"')
    _pos_forma = _ingreso.find('id="forma-ingreso"')
    verificar(
        "El ingreso con Microsoft va antes que el formulario",
        0 < _pos_micro < _pos_forma,
        "es la vía que usa la entidad: buscarla debajo de campos que no va a usar es al revés",
    )
    verificar(
        "Y el formulario sigue a un clic, no escondido del todo",
        'id="mostrar-formulario"' in _ingreso,
        "es la vía que funciona cuando Azure no responde, que es cuando hace falta",
    )

    _amb = (JS / "ambiente.js").read_text()
    verificar(
        "El ambiente por hora no toca el degradado firma",
        "linear-gradient" not in _amb and "ingreso-panel" not in _amb,
        "el manual lo fija en 105° con dos stops exactos: oscurecerlo sería recolorear la marca",
    )

    print("\n── Ninguna prueba depende de una fecha escrita a mano ───────────────")

    # Una fecha fija en una suite es una bomba de relojería: pasa hasta el día en que queda
    # atrás y entonces falla sola, sin que nadie haya tocado el sistema. Pasó de verdad: una
    # prueba llevaba «2026-09-30» y empezó a fallar el 1 de octubre.
    import re as _rex

    _fijas = []
    for _guion in sorted(_Ruta("scripts").glob("prueba_*.py")):
        for _linea in _guion.read_text().splitlines():
            if _rex.search(r'"fecha_(compromiso|limite|fin_prevista|inicio)":\s*"\d{4}-', _linea):
                _fijas.append(f"{_guion.name}: {_linea.strip()[:52]}")
    verificar(
        "Las fechas de las pruebas se calculan desde hoy",
        not _fijas,
        " · ".join(_fijas[:3]) or "ninguna suite caduca con el calendario",
    )
    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones del contrato pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
