"""
Personalización de la apariencia.

Permite cambiar los colores del cromado, la tipografía y el logotipo sin tocar la hoja de
estilos. El criterio que gobierna el módulo es que **la apariencia de fábrica no se altera**:
la hoja `sgr.css` conserva sus valores tal como están, y este módulo emite únicamente las
variables que la entidad haya modificado, en una hoja que se carga después. Si no se cambió
nada, no se emite nada y el sistema se ve exactamente igual.

Eso importa por dos razones. Una es reversibilidad: restablecer equivale a borrar el
parámetro, no a recordar cuáles eran los valores originales. La otra es que un cambio de
apariencia no puede convertirse en un cambio de significado: el verde, el ámbar y el rojo son
lenguaje regulatorio, así que se ofrecen aparte y con advertencia.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.catalogos import service as cfg

PARAMETRO = "apariencia"

HEXA = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


# ─────────────────────────────────────────────────────────────────────────────
# Qué se puede personalizar
#
# Cada entrada declara la variable de la hoja de estilos que gobierna, para qué sirve y si
# pertenece al cromado —libre— o al lenguaje de estado —con advertencia—.
# ─────────────────────────────────────────────────────────────────────────────

COLORES: tuple[dict, ...] = (
    {
        "clave": "acento", "variable": "--amarillo", "grupo": "cromado",
        "nombre": "Color de acento",
        "descripcion": "Botones principales, sección activa del menú, pestaña activa y "
                       "anillo de foco. Se usa siempre como relleno sólido con texto oscuro "
                       "encima. El rosa de B89 cumple esa condición; la tinta casi negra "
                       "va en el cromado, no acá.",
        "sobre": "texto_acento",
    },
    {
        "clave": "acento_presionado", "variable": "--amarillo-f", "grupo": "cromado",
        "nombre": "Acento al pulsar",
        "descripcion": "El mismo color cuando el cursor está encima o el botón está pulsado. "
                       "Conviene que sea una versión algo más oscura del acento.",
        "sobre": "texto_acento",
    },
    {
        "clave": "texto_acento", "variable": "--tinta", "grupo": "cromado",
        "nombre": "Color del membrete y del texto",
        "descripcion": "Fondo del membrete superior y color del texto principal. Es el color "
                       "que va encima del acento, así que el contraste entre los dos decide "
                       "si los botones se leen.",
    },
    {
        "clave": "menu", "variable": "--tinta-alta", "grupo": "cromado",
        "nombre": "Fondo del menú lateral",
        "descripcion": "La franja vertical con las secciones. Suele ser un tono cercano al "
                       "del membrete.",
    },
    {
        "clave": "lienzo", "variable": "--papel", "grupo": "cromado",
        "nombre": "Fondo de las pantallas",
        "descripcion": "El lienzo sobre el que se apoyan las tarjetas. Un tono muy claro y "
                       "poco saturado descansa la vista en jornadas largas.",
    },
    {
        "clave": "informativo", "variable": "--arena", "grupo": "cromado",
        "nombre": "Fondo de los paneles informativos",
        "descripcion": "Los recuadros de ayuda de los formularios. Deliberadamente "
                       "desaturado, para no confundirlo con un estado.",
    },
    {
        "clave": "estado_bajo", "variable": "--verde", "grupo": "estado",
        "nombre": "Criticidad baja",
        "descripcion": "Texto de los chips «Bajo» y del semáforo en verde.",
    },
    {
        "clave": "estado_moderado", "variable": "--ambar", "grupo": "estado",
        "nombre": "Criticidad moderada",
        "descripcion": "Texto de los chips «Moderado» y del semáforo en ámbar.",
    },
    {
        "clave": "estado_alto", "variable": "--rojo", "grupo": "estado",
        "nombre": "Criticidad alta",
        "descripcion": "Texto de los chips «Alto» y del semáforo en rojo.",
    },
    {
        "clave": "estado_muy_alto", "variable": "--granate", "grupo": "estado",
        "nombre": "Criticidad muy alta",
        "descripcion": "Texto de los chips «Muy alto», el nivel más severo de la matriz.",
    },
)

TIPOGRAFIAS: tuple[dict, ...] = (
    {
        "clave": "cuerpo", "variable": "--cuerpo",
        "nombre": "Tipografía del texto",
        "descripcion": "Toda la interfaz salvo las cifras.",
    },
    {
        "clave": "rotulo", "variable": "--rotulo",
        "nombre": "Tipografía de los rótulos",
        "descripcion": "Encabezados de sección y etiquetas en versalitas.",
    },
    {
        "clave": "cifra", "variable": "--cifra",
        "nombre": "Tipografía de las cifras",
        "descripcion": "Importes, códigos y scores. Conviene una monoespaciada: es lo que "
                       "hace que las columnas de números queden alineadas al compararlas.",
    },
)

# Solo tipografías presentes en Windows y macOS: el sistema debe funcionar sin conexión, así
# que descargar una familia no es una opción.
FAMILIAS_DISPONIBLES: tuple[dict, ...] = (
    {"valor": '"Satoshi", "Segoe UI Variable", "Segoe UI", -apple-system, system-ui, sans-serif',
     "nombre": "Satoshi (la familia de B89)", "tipo": "sans"},
    {"valor": '"Trebuchet MS", "Segoe UI", -apple-system, system-ui, sans-serif',
     "nombre": "Trebuchet MS", "tipo": "sans"},
    {"valor": '"Segoe UI", -apple-system, BlinkMacSystemFont, system-ui, sans-serif',
     "nombre": "Segoe UI", "tipo": "sans"},
    {"valor": 'Verdana, Geneva, sans-serif', "nombre": "Verdana", "tipo": "sans"},
    {"valor": 'Tahoma, Geneva, sans-serif', "nombre": "Tahoma", "tipo": "sans"},
    {"valor": 'Calibri, Candara, Optima, sans-serif', "nombre": "Calibri", "tipo": "sans"},
    {"valor": '"Franklin Gothic Medium", "Satoshi", Corbel, sans-serif',
     "nombre": "Franklin Gothic", "tipo": "sans"},
    {"valor": 'Arial, Helvetica, sans-serif', "nombre": "Arial", "tipo": "sans"},
    {"valor": 'Georgia, "Times New Roman", serif', "nombre": "Georgia", "tipo": "serif"},
    {"valor": '"Times New Roman", Times, serif', "nombre": "Times New Roman",
     "tipo": "serif"},
    {"valor": 'Consolas, "SF Mono", Menlo, "DejaVu Sans Mono", monospace',
     "nombre": "Consolas", "tipo": "mono"},
    {"valor": '"Courier New", Courier, monospace', "nombre": "Courier New", "tipo": "mono"},
    {"valor": '"Lucida Console", Monaco, monospace', "nombre": "Lucida Console",
     "tipo": "mono"},
)

# ─────────────────────────────────────────────────────────────────────────────
# Formatos admitidos para el logotipo
#
# Solo PNG y WEBP, por dos razones distintas:
#
# *Se excluye SVG por seguridad.* Un SVG es un documento, no una imagen: puede llevar
# scripts, manejadores de eventos —onload, onerror— y referencias a javascript: en sus
# atributos. El logotipo se muestra en todas las pantallas y se sirve sin sesión, así que
# filtrar esos vectores uno por uno es una carrera que no conviene correr. Se descarta el
# formato entero.
#
# *Se excluye JPG porque no tiene transparencia.* El membrete es negro, y un JPG sin canal
# alfa aparecería dentro de un rectángulo blanco. No es una limitación de seguridad sino de
# resultado: el logotipo se vería mal, y eso es más visible que cualquier otra cosa.
# ─────────────────────────────────────────────────────────────────────────────

EXTENSIONES_LOGO = {".png": "image/png", ".webp": "image/webp"}

# Formatos que se reconocen para poder explicar por qué no se admiten, en lugar de
# devolver un rechazo genérico que deja al usuario sin saber qué hacer.
EXTENSIONES_RECHAZADAS = {
    ".jpg": ("JPG no tiene canal de transparencia, y el logotipo va sobre el membrete "
             "oscuro: aparecería dentro de un rectángulo blanco."),
    ".jpeg": ("JPG no tiene canal de transparencia, y el logotipo va sobre el membrete "
              "oscuro: aparecería dentro de un rectángulo blanco."),
    ".svg": ("Un SVG puede contener código ejecutable, y este archivo se muestra en todas "
             "las pantallas y se sirve sin sesión."),
    ".gif": "GIF está limitado a 256 colores y su transparencia no tiene bordes suaves.",
    ".bmp": "BMP no comprime: un logotipo pesaría cientos de veces más de lo necesario.",
}

MAX_LOGO_KB = 512


def carpeta_logo() -> Path:
    ruta = Path(settings.DIR_EVIDENCIAS).parent / "apariencia"
    ruta.mkdir(parents=True, exist_ok=True)
    return ruta


# ─────────────────────────────────────────────────────────────────────────────
# Contraste
# ─────────────────────────────────────────────────────────────────────────────


def _luminancia(hexa: str) -> float:
    hexa = hexa.lstrip("#")
    if len(hexa) == 3:
        hexa = "".join(c * 2 for c in hexa)
    canales = []
    for i in (0, 2, 4):
        c = int(hexa[i:i + 2], 16) / 255
        canales.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * canales[0] + 0.7152 * canales[1] + 0.0722 * canales[2]


def contraste(a: str, b: str) -> float:
    """Relación de contraste entre dos colores, de 1 a 21."""
    la, lb = _luminancia(a), _luminancia(b)
    claro, oscuro = max(la, lb), min(la, lb)
    return round((claro + 0.05) / (oscuro + 0.05), 2)


# ─────────────────────────────────────────────────────────────────────────────
# Lectura y escritura
# ─────────────────────────────────────────────────────────────────────────────


def vigente(db: Session) -> dict:
    """Lo que la entidad haya personalizado. Vacío si no cambió nada."""
    crudo = cfg.leer(db, PARAMETRO, "")
    try:
        datos = json.loads(crudo) if crudo else {}
    except (json.JSONDecodeError, TypeError):
        datos = {}
    return datos if isinstance(datos, dict) else {}


def validar(datos: dict) -> list[str]:
    """Comprueba los valores propuestos. Devuelve los problemas encontrados."""
    problemas: list[str] = []
    claves_color = {c["clave"] for c in COLORES}
    claves_tipo = {t["clave"] for t in TIPOGRAFIAS}

    for clave, valor in (datos.get("colores") or {}).items():
        if clave not in claves_color:
            problemas.append(f"«{clave}» no es un color personalizable.")
        elif str(valor).strip() == "":
            # El vacío es la forma de decir «devuelve este color a su valor de fábrica»,
            # así que no se valida como si fuera un color.
            continue
        elif not HEXA.match(str(valor)):
            problemas.append(
                f"El valor de «{clave}» debe ser un color en notación hexadecimal, "
                f"como #1A2B3C; se recibió «{valor}»."
            )

    for clave, valor in (datos.get("tipografias") or {}).items():
        if clave not in claves_tipo:
            problemas.append(f"«{clave}» no es una tipografía personalizable.")
        elif str(valor).strip() == "":
            continue   # igual que en los colores: vacío es volver a la de fábrica
        elif len(str(valor)) > 160:
            problemas.append(f"La tipografía de «{clave}» es demasiado larga.")
        elif re.search(r"[{}<>;@]", str(valor)):
            # La cadena se emite dentro de una hoja de estilos: no puede cerrar la regla
            # ni abrir otra, porque eso permitiría inyectar declaraciones arbitrarias.
            problemas.append(
                f"La tipografía de «{clave}» contiene caracteres que no se admiten en una "
                "hoja de estilos."
            )

    texto = (datos.get("texto") or {})
    for clave, maximo in (("sigla", 10), ("sufijo", 24)):
        if clave in texto and len(str(texto[clave])) > maximo:
            problemas.append(f"El texto de «{clave}» admite hasta {maximo} caracteres.")

    return problemas


def advertencias(db: Session, datos: dict) -> list[dict]:
    """
    Revisa la legibilidad de la combinación propuesta.

    No bloquea: la entidad decide su identidad. Pero un acento claro con texto claro produce
    botones que no se leen, y eso conviene decirlo antes de guardar y no descubrirlo después.
    """
    base = {c["clave"]: None for c in COLORES}
    actuales = {**base, **(vigente(db).get("colores") or {}), **(datos.get("colores") or {})}
    # Tienen que coincidir con los valores de :root en sgr.css. Si se separan, la pantalla
    # avisaría de contrastes que no son los que el usuario está viendo.
    defectos = {
        "acento": "#ff5999", "acento_presionado": "#f5478d", "texto_acento": "#0b0b0d",
        "menu": "#17171b", "lienzo": "#f7f7f8", "informativo": "#dcefff",
        "estado_bajo": "#046b55", "estado_moderado": "#8a5a00",
        "estado_alto": "#c21f42", "estado_muy_alto": "#8e0f2c",
    }
    valor = lambda clave: actuales.get(clave) or defectos[clave]   # noqa: E731

    avisos: list[dict] = []

    def revisar(fondo: str, texto: str, donde: str, minimo: float = 4.5) -> None:
        razon = contraste(valor(fondo), valor(texto))
        if razon < minimo:
            avisos.append({
                "donde": donde,
                "contraste": razon,
                "minimo": minimo,
                "mensaje": (
                    f"{donde}: el contraste es {razon}, por debajo del mínimo recomendado de "
                    f"{minimo}. El texto costará leerse."
                ),
            })

    revisar("acento", "texto_acento", "Botones principales")
    revisar("acento_presionado", "texto_acento", "Botones al pulsar")
    revisar("texto_acento", "acento", "Sigla del membrete sobre el fondo oscuro", 3.0)
    revisar("lienzo", "texto_acento", "Texto sobre el fondo de las pantallas")

    return avisos


def guardar(db: Session, datos: dict) -> dict:
    problemas = validar(datos)
    if problemas:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": "La personalización tiene valores no admitidos.", "detalles": problemas},
        )

    actual = vigente(db)
    for grupo in ("colores", "tipografias", "texto"):
        if grupo in datos:
            fusionado = {**(actual.get(grupo) or {})}
            for clave, valor in (datos[grupo] or {}).items():
                if valor in (None, ""):
                    fusionado.pop(clave, None)   # vacío significa volver al valor de fábrica
                else:
                    fusionado[clave] = valor
            actual[grupo] = fusionado
    cfg.escribir(db, PARAMETRO, json.dumps(actual, ensure_ascii=False))
    return actual


def restablecer(db: Session) -> None:
    """
    Borra la personalización por completo.

    Se elimina el parámetro en lugar de escribir los valores de fábrica: así el sistema
    vuelve a leerlos de la hoja de estilos y no queda una copia que pueda desincronizarse.
    """
    cfg.escribir(db, PARAMETRO, "")
    for archivo in carpeta_logo().glob("logo.*"):
        archivo.unlink(missing_ok=True)


# ─────────────────────────────────────────────────────────────────────────────
# Hoja de estilos del tema
# ─────────────────────────────────────────────────────────────────────────────


def hoja_css(db: Session) -> str:
    """
    Emite solo las variables personalizadas, para cargarse después de la hoja base.

    Si no hay personalización devuelve un comentario y ninguna regla: la apariencia de
    fábrica queda intacta y no hay forma de que este módulo la altere por accidente.
    """
    datos = vigente(db)
    colores = datos.get("colores") or {}
    tipografias = datos.get("tipografias") or {}

    lineas: list[str] = []
    por_clave_color = {c["clave"]: c["variable"] for c in COLORES}
    por_clave_tipo = {t["clave"]: t["variable"] for t in TIPOGRAFIAS}

    for clave, valor in colores.items():
        if clave in por_clave_color and HEXA.match(str(valor)):
            lineas.append(f"  {por_clave_color[clave]}: {valor};")
    for clave, valor in tipografias.items():
        if clave in por_clave_tipo and not re.search(r"[{}<>;@]", str(valor)):
            lineas.append(f"  {por_clave_tipo[clave]}: {valor};")

    if not lineas:
        return (
            "/* Sin personalización: la apariencia es la de fábrica, definida en sgr.css. */\n"
        )

    return (
        "/* Personalización de la entidad. Se carga después de sgr.css y solo redefine\n"
        "   las variables que se cambiaron; el resto conserva su valor de fábrica. */\n"
        ":root {\n" + "\n".join(lineas) + "\n}\n"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Logotipo
# ─────────────────────────────────────────────────────────────────────────────


# El logotipo de B89 viaja CON el sistema, no como una personalización cargada.
#
# La diferencia importa al restablecer: «Restablecer apariencia» borra lo que la entidad
# cambió, y si la marca fuera una carga más, restablecer dejaría el sistema sin logotipo —que
# no es su estado de fábrica, sino uno que nadie eligió—. Puesto acá, restablecer devuelve la
# marca institucional, que es lo que la palabra significa.
#
# Una entidad que cargue su propio archivo lo sigue teniendo por encima: eso es lo que permite
# que la instalación de B89 Payments use una marca distinta de la de B89 S.A. si algún día
# quieren distinguirlas en pantalla.
# La versión BLANCA: el membrete y el riel van en la tinta casi negra del manual, y ahí
# el logotipo principal (negro sobre claro) desaparecería. El manual lo dice en la pág. 04:
# blanco sobre negro, degradado o color saturado.
LOGO_FABRICA = Path(__file__).resolve().parent.parent.parent / "static" / "img" / "b89-blanco.png"


def logo_cargado() -> Path | None:
    """El logotipo que la entidad cargó, o nada si no cargó ninguno."""
    for archivo in sorted(carpeta_logo().glob("logo.*")):
        if archivo.is_file():
            return archivo
    return None


def ruta_logo() -> Path | None:
    """El logotipo que se muestra: el cargado si lo hay, y si no el de fábrica."""
    cargado = logo_cargado()
    if cargado is not None:
        return cargado
    return LOGO_FABRICA if LOGO_FABRICA.is_file() else None


async def guardar_logo(archivo: UploadFile) -> dict:
    nombre = (archivo.filename or "").lower()
    extension = Path(nombre).suffix
    if extension not in EXTENSIONES_LOGO:
        detalles = [f"Formatos admitidos: {', '.join(sorted(EXTENSIONES_LOGO))}."]
        if extension in EXTENSIONES_RECHAZADAS:
            detalles.insert(0, EXTENSIONES_RECHAZADAS[extension])
            detalles.append(
                "Puedes convertirlo a PNG con fondo transparente desde cualquier editor de "
                "imágenes, o pedirle el archivo a quien maneje la identidad de la entidad: "
                "el logotipo original casi siempre existe en PNG o en vectorial."
            )
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"error": f"El formato {extension or 'del archivo'} no se admite para el "
                      "logotipo.", "detalles": detalles},
        )

    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El archivo está vacío.")
    if len(contenido) > MAX_LOGO_KB * 1024:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"El logotipo supera los {MAX_LOGO_KB} KB. Un logotipo del membrete no necesita "
            "más: conviene reducirlo antes de subirlo.",
        )

    # Comprobación por firma: la extensión la pone quien sube el archivo, así que no
    # basta. Se exige que los primeros bytes correspondan al formato declarado.
    FIRMAS = {
        ".png": (b"\x89PNG\r\n\x1a\n",),
        ".webp": (b"RIFF",),
    }
    if not any(contenido.startswith(f) for f in FIRMAS[extension]):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"El contenido del archivo no corresponde a un {extension.lstrip('.').upper()}.",
                "detalles": [
                    "Los primeros bytes no coinciden con el formato declarado en la "
                    "extensión. Puede ser otro tipo de archivo renombrado.",
                ],
            },
        )
    # El WEBP declara su tipo en los bytes 8 a 12; sin eso, un RIFF de audio pasaría
    if extension == ".webp" and contenido[8:12] != b"WEBP":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El archivo empieza como un contenedor RIFF pero no es un WEBP.",
        )

    for viejo in carpeta_logo().glob("logo.*"):
        viejo.unlink(missing_ok=True)
    destino = carpeta_logo() / f"logo{extension}"
    destino.write_bytes(contenido)

    return {
        "nombre_original": Path(nombre).name,
        "formato": extension.lstrip("."),
        "tamano_bytes": len(contenido),
    }


def quitar_logo() -> bool:
    archivo = ruta_logo()
    if archivo is None:
        return False
    archivo.unlink(missing_ok=True)
    return True
