"""
Seguridad de acceso: hash de contraseñas, tokens de sesión y catálogo de permisos.

No requiere dependencias externas: usa hashlib/hmac/secrets de la biblioteca estándar.
Las contraseñas se almacenan con PBKDF2-HMAC-SHA256 y sal aleatoria por usuario.
Las sesiones son tokens opacos persistidos en base de datos, lo que permite revocarlas
(cierre de sesión, bloqueo de usuario) sin esperar a que expiren.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import unicodedata

ITERACIONES = 240_000
ALGORITMO = "pbkdf2_sha256"
# Formato con pimienta del servidor. Se conserva el anterior para poder verificar los hashes
# ya almacenados y reemplazarlos por el nuevo en el siguiente ingreso correcto.
ALGORITMO_PIMENTADO = "pbkdf2_sha256_hmac"
ALGORITMOS = (ALGORITMO_PIMENTADO, ALGORITMO)


# ─────────────────────────────────────────────────────────────────────────────
# Contraseñas
# ─────────────────────────────────────────────────────────────────────────────


def _pimienta() -> bytes:
    """
    Clave del servidor que se mezcla con cada contraseña antes de derivar su hash.

    Se lee en cada llamada y no al importar el módulo, para que las pruebas puedan cambiarla
    y para no fijar un valor si la configuración se recarga.
    """
    from app.core.config import settings

    return settings.SECRET_KEY.encode()


def _amasar(clave: str) -> bytes:
    """
    Combina la contraseña con la pimienta del servidor.

    Sin esto, quien se lleve la base de datos puede intentar contraseñas contra los hashes
    a la velocidad que le permita su hardware. Con la pimienta necesita además la clave del
    servidor, que no está en la base: no se puede atacar solo con una copia del archivo.
    """
    return hmac.new(_pimienta(), clave.encode(), hashlib.sha256).digest()


def hashear_clave(clave: str) -> str:
    """Devuelve la representación almacenable de una contraseña, con pimienta."""
    sal = secrets.token_hex(16)
    derivada = hashlib.pbkdf2_hmac("sha256", _amasar(clave), bytes.fromhex(sal), ITERACIONES)
    return f"{ALGORITMO_PIMENTADO}${ITERACIONES}${sal}${derivada.hex()}"


def verificar_clave(clave: str, almacenada: str) -> bool:
    """
    Comparación en tiempo constante entre la contraseña ingresada y la almacenada.

    Admite los dos formatos: el que lleva pimienta y el anterior, para que las cuentas
    creadas antes de incorporarla sigan pudiendo ingresar. El servicio de acceso reemplaza
    el hash antiguo por el nuevo cuando la verificación resulta correcta.
    """
    try:
        algoritmo, iteraciones, sal, esperado = almacenada.split("$")
        if algoritmo not in ALGORITMOS:
            return False
        entrada = _amasar(clave) if algoritmo == ALGORITMO_PIMENTADO else clave.encode()
        derivada = hashlib.pbkdf2_hmac("sha256", entrada, bytes.fromhex(sal), int(iteraciones))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(derivada.hex(), esperado)


# Hash de una contraseña que no corresponde a ninguna cuenta. Se verifica contra él cuando el
# usuario no existe, para que esa rama cueste lo mismo que la de un usuario real y el tiempo
# de respuesta no delate qué cuentas existen (CWE-208).
#
# Se calcula la primera vez que se necesita y se guarda junto a la pimienta con que se
# obtuvo. Calcularlo al importar el módulo lo dejaba fijado a la pimienta de ese instante:
# si cambiara —al recargar la configuración, o en una prueba que la altera— el señuelo
# dejaría de igualar el costo del hash real y la fuga por temporización volvería sin que
# nada avisara.
_senuelo: tuple[bytes, str] | None = None


def hash_senuelo() -> str:
    """Hash señuelo vigente para la pimienta actual."""
    global _senuelo
    pimienta = _pimienta()
    if _senuelo is None or _senuelo[0] != pimienta:
        _senuelo = (pimienta, hashear_clave("senuelo-que-no-corresponde-a-cuenta-alguna"))
    return _senuelo[1]


def requiere_rehash(almacenada: str) -> bool:
    """Indica si el hash está en el formato anterior y conviene reemplazarlo."""
    return isinstance(almacenada, str) and almacenada.startswith(ALGORITMO + "$")


def generar_token() -> str:
    """Token de sesión opaco, criptográficamente aleatorio."""
    return secrets.token_urlsafe(48)


def huella_token(token: str) -> str:
    """Huella SHA-256 del token: es lo único que se guarda en base de datos."""
    return hashlib.sha256(token.encode()).hexdigest()


# ─────────────────────────────────────────────────────────────────────────────
# Política de contraseñas
# ─────────────────────────────────────────────────────────────────────────────

# Palabras largas: se rechazan si aparecen en cualquier parte de la contraseña.
PALABRAS_PROHIBIDAS = {
    "password", "contrasena", "qwerty", "123456", "admin", "administrador",
    "b89", "b89payments", "payments", "riesgos", "bienvenido", "abc123",
}

# Siglas cortas: se rechazan solo cuando forman una palabra completa, para que no
# generen falsos positivos al aparecer dentro de una contraseña legítima.
SIGLAS_PROHIBIDAS = {"sgr", "sbs", "sgsi", "bcp", "ti"}


def validar_politica(clave: str, minimo: int = 10, usuario: str | None = None) -> list[str]:
    """
    Verifica la contraseña contra la política institucional.
    Devuelve la lista de incumplimientos; vacía significa que la contraseña es válida.
    """
    fallas: list[str] = []
    if len(clave) < minimo:
        fallas.append(f"Debe tener al menos {minimo} caracteres.")
    if not re.search(r"[A-ZÁÉÍÓÚÑ]", clave):
        fallas.append("Debe incluir al menos una letra mayúscula.")
    if not re.search(r"[a-záéíóúñ]", clave):
        fallas.append("Debe incluir al menos una letra minúscula.")
    if not re.search(r"\d", clave):
        fallas.append("Debe incluir al menos un número.")
    if not re.search(r"[^\w\s]", clave):
        fallas.append("Debe incluir al menos un carácter especial.")
    if re.search(r"(.)\1{2,}", clave):
        fallas.append("No debe repetir el mismo carácter tres o más veces seguidas.")

    plana = _sin_acentos(clave).lower()
    if any(palabra in plana for palabra in PALABRAS_PROHIBIDAS):
        fallas.append("No debe contener palabras comunes ni el nombre de la entidad.")
    else:
        # Las siglas se evalúan como palabra completa, delimitada por separadores.
        palabras = {p for p in re.split(r"[^a-z0-9]+", plana) if p}
        if palabras & SIGLAS_PROHIBIDAS:
            fallas.append("No debe usar siglas institucionales como palabra de la contraseña.")
    if usuario and len(usuario) >= 4 and _sin_acentos(usuario).lower() in plana:
        fallas.append("No debe contener el nombre de usuario.")
    return fallas


def _sin_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Catálogo de permisos
# ─────────────────────────────────────────────────────────────────────────────

PERMISOS: dict[str, str] = {
    # Riesgos
    "riesgo:ver": "Consultar la matriz de riesgos",
    "riesgo:crear": "Registrar nuevos riesgos",
    "riesgo:editar": "Modificar riesgos existentes",
    "riesgo:desestimar": "Desestimar un riesgo con sustento y aprobación del Comité",
    "riesgo:aprobar": "Aprobar la valoración de riesgos",
    # Controles
    "control:ver": "Consultar controles",
    "control:crear": "Registrar controles",
    "control:editar": "Modificar controles",
    "control:desestimar": "Desestimar un control con sustento y aprobación del Comité",
    "control:evaluar": "Calificar diseño y ejecución de controles",
    # Tareas
    #
    # Permisos PROPIOS y no heredados del plan. Quien ejecuta tareas no es necesariamente
    # quien gestiona riesgos: un analista de TI cierra las tareas del despliegue de MFA sin
    # tener por qué poder modificar el plan de acción ni la matriz. Heredar los permisos del
    # plan obligaba a darle de más para que pudiera marcar lo suyo.
    "tarea:ver": "Consultar tareas de planes y proyectos",
    "tarea:crear": "Registrar tareas",
    "tarea:editar": "Modificar tareas, marcarlas y adjuntar su evidencia",
    # Proyectos
    "proyecto:ver": "Consultar proyectos",
    "proyecto:crear": "Registrar proyectos",
    "proyecto:editar": "Modificar proyectos y su cartera de planes",
    # Fuera de todos los perfiles salvo Administrador, a propósito: la vía normal de retirar
    # un proyecto es «Cancelado», que conserva el registro y su motivo. Esto borra de verdad,
    # y sólo tiene sentido para un proyecto creado por error.
    "proyecto:eliminar": "Eliminar definitivamente un proyecto creado por error",
    # Planes de acción
    "plan:ver": "Consultar planes de acción",
    "plan:crear": "Registrar planes de acción",
    "plan:editar": "Modificar planes de acción",
    "plan:desestimar": "Desestimar un plan con sustento y aprobación del Comité",
    "evento:desestimar": "Descartar un evento de pérdida con sustento y aprobación",
    "kri:desestimar": "Desestimar un indicador con sustento y aprobación del Comité",
    # Reportar el avance de un plan es registrar información, no modificar el plan. Estaban
    # bajo el mismo permiso, así que para decir «cómo va mi plan» había que poder también
    # cambiarle el alcance y las fechas. Son cosas distintas y ahora tienen permisos distintos.
    "plan:avanzar": "Reportar el avance de un plan de acción, sin poder modificarlo",
    "acceso:ver": "Consultar la matriz de accesos y los permisos temporales",
    "acceso:administrar":
        "Mantener la matriz de accesos, los cargos, los aplicativos y los permisos temporales",
    "registro:eliminar":
        "Eliminar definitivamente un registro creado por error, liberando su código. "
        "Solo administración",
    "plan:validar": "Validar y cerrar planes de acción",
    # Eventos de pérdida
    "evento:ver": "Consultar la base de eventos de pérdida",
    "evento:crear": "Registrar eventos de pérdida",
    "evento:editar": "Modificar eventos de pérdida",
    "evento:cerrar": "Cerrar eventos de pérdida",
    # KRI
    "kri:ver": "Consultar indicadores clave de riesgo",
    "kri:crear": "Definir indicadores",
    "kri:editar": "Modificar indicadores",
    "kri:medir": "Registrar mediciones de indicadores",
    # Seguimiento
    "seguimiento:ver": "Consultar seguimientos",
    "seguimiento:registrar": "Registrar seguimientos y revisiones",
    # Catálogos
    "catalogo:ver": "Consultar catálogos institucionales",
    "catalogo:administrar": "Administrar áreas, procesos y activos",
    # Reportes
    "reporte:ver": "Consultar reportes y tableros",
    "reporte:exportar": "Exportar información a Excel y CSV",
    # Administración
    "usuario:ver": "Consultar usuarios",
    "usuario:administrar": "Crear, editar y bloquear usuarios",
    "auditoria:ver": "Consultar la pista de auditoría",
    "config:administrar": "Ajustar parámetros metodológicos del sistema",
}

# ─────────────────────────────────────────────────────────────────────────────
# Roles predefinidos (el administrador puede crear otros desde el sistema)
# ─────────────────────────────────────────────────────────────────────────────

TODOS = tuple(PERMISOS)

SOLO_LECTURA = (
    "riesgo:ver", "control:ver", "plan:ver", "proyecto:ver", "tarea:ver", "evento:ver",
    "kri:ver", "seguimiento:ver", "catalogo:ver", "reporte:ver",
)

ROLES_BASE: dict[str, dict] = {
    "Administrador": {
        "descripcion": "Control total del sistema, incluida la gestión de usuarios y parámetros.",
        "permisos": list(TODOS),
    },
    "Gestor de Riesgos": {
        "descripcion": (
            "Segunda línea de defensa: administra la matriz, evalúa controles y "
            "hace seguimiento de los planes de acción."
        ),
        "permisos": [
            "acceso:ver",
            "acceso:administrar",
            *SOLO_LECTURA,
            "riesgo:crear", "riesgo:editar", "riesgo:desestimar",
            "control:crear", "control:editar", "control:desestimar", "control:evaluar",
            "plan:crear", "plan:editar", "plan:desestimar",
            "proyecto:crear", "proyecto:editar",
            "tarea:crear", "tarea:editar",
            "evento:crear", "evento:editar", "evento:cerrar",
            "kri:crear", "kri:editar", "kri:medir",
            "seguimiento:registrar", "catalogo:administrar", "reporte:exportar",
        ],
    },
    "Responsable de Proceso": {
        "descripcion": (
            "Primera línea de defensa: registra riesgos y eventos de su ámbito y "
            "reporta el avance de sus planes de acción."
        ),
        "permisos": [
            *SOLO_LECTURA,
            "riesgo:crear", "riesgo:editar",
            "control:crear", "control:editar",
            "plan:crear", "plan:editar",
            "evento:crear", "evento:editar",
            "kri:medir", "seguimiento:registrar",
        ],
    },
    "Auditoría Interna": {
        "descripcion": "Tercera línea de defensa: acceso de lectura y a la pista de auditoría.",
        "permisos": [
            *SOLO_LECTURA, "auditoria:ver", "reporte:exportar", "acceso:ver",
            # Revisar el alcance de los perfiles y quién los tiene es función de la tercera
            # línea: sin esto, auditoría no podría verificar los privilegios del sistema.
            "usuario:ver",
        ],
    },
    "Alta Dirección": {
        "descripcion": "Consulta de tableros, reportes y perfil de riesgo de la entidad.",
        "permisos": [
            *SOLO_LECTURA, "reporte:exportar", "riesgo:aprobar", "plan:validar",
            "acceso:ver",
        ],
    },
    "Consulta": {
        "descripcion": "Acceso de solo lectura al sistema.",
        "permisos": list(SOLO_LECTURA),
    },
}


# ═════════════════════════════════════════════════════════════════════════════
# Mapa de pantallas
#
# El catálogo de permisos es granular, pero nadie piensa en «riesgo:crear»: piensa
# en «que este perfil pueda trabajar la matriz». Este mapa traduce las dos cosas,
# para que armar un rol consista en decidir, pantalla por pantalla, si el perfil
# solo consulta o también modifica.
#
# La escritura siempre implica la lectura: no tiene sentido poder registrar un
# riesgo sin poder verlo. Esa regla se aplica al guardar el rol.
# ═════════════════════════════════════════════════════════════════════════════

PANTALLAS: tuple[dict, ...] = (
    {
        "clave": "tablero",
        "nombre": "Tablero",
        "descripcion": "Perfil de riesgo, mapa de calor y cifras de atención.",
        "lectura": ("riesgo:ver",),
        "escritura": (),
    },
    {
        "clave": "agenda",
        "nombre": "Agenda y seguimiento",
        "descripcion": "Pendientes vencidos y revisiones periódicas de los riesgos.",
        "lectura": ("seguimiento:ver",),
        "registro": ("seguimiento:registrar",),
        "escritura": ("seguimiento:registrar",),
    },
    {
        "clave": "riesgos",
        "nombre": "Riesgos",
        "descripcion": "Matriz de riesgos y la ficha de cada uno.",
        "lectura": ("riesgo:ver",),
        "registro": ("riesgo:crear",),
        "escritura": ("riesgo:crear", "riesgo:editar", "riesgo:desestimar"),
    },
    {
        "clave": "aprobacion",
        "nombre": "Aprobación de valoraciones",
        "descripcion": "Dar el visto bueno a la valoración de un riesgo. Propio del Comité.",
        "lectura": ("riesgo:ver",),
        "escritura": ("riesgo:aprobar",),
    },
    {
        "clave": "controles",
        "nombre": "Controles",
        "descripcion": "Inventario de controles y su evaluación de nueve variables.",
        "lectura": ("control:ver",),
        "registro": ("control:crear", "control:evaluar",),
        "escritura": ("control:crear", "control:editar", "control:evaluar",
                      "control:desestimar"),
    },
    {
        "clave": "proyectos",
        "nombre": "Proyectos",
        "descripcion": "Iniciativas bajo las que se ejecutan planes de acción, con su cartera y sus tareas sueltas. Eliminar un proyecto NO está aquí: es propio de administración y figura en «Eliminación de registros».",
        "lectura": ("proyecto:ver",),
        "escritura": ("proyecto:crear", "proyecto:editar"),
    },
    {
        "clave": "tareas",
        "nombre": "Tareas",
        "descripcion": "Unidades de ejecución de un plan de acción o de un proyecto. Quien "
                       "las tiene a su cargo puede marcarlas y sustentarlas sin poder tocar "
                       "el plan ni la matriz, que es lo que permite repartir la ejecución "
                       "sin repartir la gestión del riesgo.",
        "lectura": ("tarea:ver",),
        "escritura": ("tarea:crear", "tarea:editar"),
    },
    {
        "clave": "planes",
        "nombre": "Planes de acción",
        "descripcion": "Tratamiento comprometido, avances y reprogramaciones. Incluye las TAREAS de cada plan: quien puede trabajar un plan puede añadir, marcar y sustentar sus tareas, porque son la forma en que ese plan avanza.",
        "lectura": ("plan:ver",),
        "registro": ("plan:crear", "plan:avanzar",),
        "escritura": ("plan:crear", "plan:editar", "plan:desestimar"),
    },
    {
        "clave": "validacion_planes",
        "nombre": "Cierre de planes",
        "descripcion": "Validar el resultado de un plan y cerrarlo. Suele ser de otra área.",
        "lectura": ("plan:ver",),
        "escritura": ("plan:validar",),
    },
    {
        "clave": "eventos",
        "nombre": "Eventos de pérdida",
        "descripcion": "Base de eventos materializados y su causa raíz.",
        "lectura": ("evento:ver",),
        "registro": ("evento:crear",),
        "escritura": ("evento:crear", "evento:editar", "evento:cerrar",
                      "evento:desestimar"),
    },
    {
        "clave": "indicadores",
        "nombre": "Indicadores (KRI)",
        "descripcion": "Umbrales, mediciones y semáforo de los indicadores.",
        "lectura": ("kri:ver",),
        "registro": ("kri:crear", "kri:medir",),
        "escritura": ("kri:crear", "kri:editar", "kri:medir", "kri:desestimar"),
    },
    {
        "clave": "reportes",
        "nombre": "Reportes",
        "descripcion": "Informe del Comité y descargas en Excel y CSV.",
        "lectura": ("reporte:ver",),
        "escritura": ("reporte:exportar",),
    },
    {
        "clave": "auditoria",
        "nombre": "Auditoría y actividad",
        "descripcion": "Pista de auditoría, bitácora de accesos y registro de actividad.",
        "lectura": ("auditoria:ver",),
        "escritura": (),
    },
    {
        "clave": "catalogos",
        "nombre": "Catálogos institucionales",
        "descripcion": "Áreas, procesos, activos de información y metodología.",
        "lectura": ("catalogo:ver",),
        "escritura": ("catalogo:administrar",),
    },
    {
        "clave": "accesos",
        "nombre": "Matriz de accesos",
        "descripcion": "Qué perfil corresponde a cada cargo en cada aplicativo, y los permisos "
                       "temporales concedidos fuera de esa matriz. Es un instrumento de "
                       "revisión de accesos, distinto de los permisos del propio SGR.",
        "lectura": ("acceso:ver",),
        "escritura": ("acceso:administrar",),
    },
    {
        "clave": "eliminacion",
        "nombre": "Eliminación de registros",
        "descripcion": "Eliminar definitivamente un registro creado por error, liberando su "
                       "código para volver a usarse. Es distinto de desestimar: aquí el "
                       "registro desaparece. Propio de administración.",
        "lectura": (),
        "escritura": ("registro:eliminar", "proyecto:eliminar"),
    },
    {
        "clave": "usuarios",
        "nombre": "Usuarios y roles",
        "descripcion": "Crear cuentas, asignar perfiles y definir roles propios.",
        "lectura": ("usuario:ver",),
        "escritura": ("usuario:administrar",),
    },
    {
        "clave": "configuracion",
        "nombre": "Parámetros y apetito",
        "descripcion": "Calibración metodológica, apetito de pérdida y reglas de vigilancia.",
        "lectura": ("catalogo:ver",),
        "escritura": ("config:administrar",),
    },
)


def es_rol_de_administracion(permisos: list[str]) -> bool:
    """
    Indica si un rol es el que sostiene la administración del sistema.

    No se identifica por su nombre, que alguien puede cambiar, sino por lo que hace: es el
    rol que permite administrar usuarios y roles. Ese es el único que no se puede editar,
    porque romperlo dejaría al sistema sin nadie capaz de arreglarlo, y no hay forma de
    recuperarse salvo borrando la base de datos.
    """
    return "usuario:administrar" in (permisos or [])


def permisos_de_pantallas(seleccion: dict[str, str]) -> list[str]:
    """
    Traduce una selección por pantalla al conjunto de permisos que implica.

    `seleccion` asocia la clave de cada pantalla con uno de cuatro niveles:

    · **ninguno** — no la ve
    · **lectura** — solo consulta
    · **registro** — añade información sin alterar lo registrado: reporta el avance de su plan,
      registra la medición de su indicador, informa un evento de pérdida
    · **escritura** — además modifica lo que ya está

    Cada nivel arrastra los de abajo: la escritura incluye el registro y la lectura, porque un
    perfil que puede modificar y no puede consultar no serviría para nada. Al contrario no, que es
    exactamente la razón de existir del nivel de registro.
    """
    resultado: set[str] = set()
    por_clave = {p["clave"]: p for p in PANTALLAS}

    for clave, nivel in (seleccion or {}).items():
        pantalla = por_clave.get(clave)
        if pantalla is None or nivel in (None, "", "ninguno"):
            continue
        resultado.update(pantalla["lectura"])
        if nivel == "registro":
            resultado.update(pantalla.get("registro", ()))
        elif nivel == "escritura":
            # La escritura arrastra el registro: quien puede modificar un plan también puede
            # reportar su avance. Al contrario no, que es la razón de existir del nivel.
            resultado.update(pantalla.get("registro", ()))
            resultado.update(pantalla["escritura"])
    return sorted(resultado)


def pantallas_de_permisos(permisos: list[str]) -> dict[str, str]:
    """
    Operación inversa: qué nivel tiene cada pantalla dado un conjunto de permisos.

    Permite abrir un rol existente en el mismo formulario con que se creó, incluso
    si sus permisos se definieron uno por uno.
    """
    tenidos = set(permisos or [])
    niveles: dict[str, str] = {}

    for pantalla in PANTALLAS:
        lectura = set(pantalla["lectura"])
        registro = set(pantalla.get("registro", ()))
        escritura = set(pantalla["escritura"])

        # El orden importa: se comprueba de mayor a menor privilegio. «Registro» son los permisos
        # que añaden información —reportar un avance, registrar una medición, informar un evento—
        # y «escritura» los que alteran lo ya registrado. Un permiso de escritura que NO esté en
        # registro es lo que distingue un nivel del otro; si se comprobara al revés, quien puede
        # editar aparecería como si solo pudiera registrar.
        solo_escritura = escritura - registro
        if solo_escritura and solo_escritura & tenidos:
            niveles[pantalla["clave"]] = "escritura"
        elif registro and registro & tenidos:
            niveles[pantalla["clave"]] = "registro"
        elif escritura and escritura & tenidos:
            niveles[pantalla["clave"]] = "escritura"
        elif lectura and lectura <= tenidos:
            niveles[pantalla["clave"]] = "lectura"
        else:
            niveles[pantalla["clave"]] = "ninguno"
    return niveles


def resumen_pantallas(permisos: list[str]) -> dict:
    """Descripción legible del alcance de un rol, para mostrarla sin abrir el detalle."""
    niveles = pantallas_de_permisos(permisos)
    por_clave = {p["clave"]: p["nombre"] for p in PANTALLAS}
    return {
        "escritura": [por_clave[c] for c, n in niveles.items() if n == "escritura"],
        "registro": [por_clave[c] for c, n in niveles.items() if n == "registro"],
        "lectura": [por_clave[c] for c, n in niveles.items() if n == "lectura"],
        "sin_acceso": [por_clave[c] for c, n in niveles.items() if n == "ninguno"],
    }
