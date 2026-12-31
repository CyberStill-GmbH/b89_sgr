"""
SGR — Sistema de Gestión de Riesgos.

Aplicación FastAPI modular: cada dominio expone su propio router y su propio servicio,
de modo que las fases siguientes se incorporen sin tocar los módulos ya cerrados.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import fechas
from app.core.config import settings
from app.core.database import SessionLocal, init_db

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s  %(levelname)-7s %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("sgr")

ESTATICOS = Path(__file__).parent / "static"


class EstaticosRevalidados(StaticFiles):
    """
    Sirve la interfaz pidiendo al navegador que revalide antes de usar su copia.

    Sin una cabecera de caché explícita, el navegador aplica su propia heurística y puede
    servir un archivo guardado sin preguntar al servidor. Para un archivo de código eso es un
    problema de corrección, no de rendimiento: tras actualizar el sistema, la persona sigue
    ejecutando la versión anterior de la interfaz contra la API nueva.

    El síntoma es desconcertante porque no parece un problema de caché. Una pantalla que
    todavía no existía en el archivo guardado aparece vacía; una pestaña nueva no está; una
    ruta nueva «no existe». Y como el armazón HTML y los módulos se guardan por separado,
    puede ocurrir con unos y no con otros, así que la interfaz queda a medio actualizar.

    `no-cache` no significa «no guardes»: significa «pregunta antes de usar lo guardado». Con
    la marca de versión que ya envía el servidor, la respuesta habitual es un 304 sin cuerpo.
    En una instalación local eso no cuesta nada, y garantiza que lo que se ejecuta es lo que
    está en el disco.
    """

    async def get_response(self, path: str, scope):  # noqa: D102
        respuesta = await super().get_response(path, scope)
        respuesta.headers["Cache-Control"] = "no-cache"
        return respuesta

# Etiquetas legibles para campos que el usuario ve en formularios. Sin esto, un
# rechazo de Pydantic diría «clave_nueva: String should have at least 8 characters».
_ETIQUETAS_CAMPO = {
    "clave": "Contraseña",
    "clave_actual": "Contraseña actual",
    "clave_nueva": "Contraseña nueva",
    "usuario": "Usuario",
    "correo": "Correo",
    "nombre": "Nombre",
}


def _detalle_validacion(campo: str, error: dict) -> str:
    """Traduce un fallo de Pydantic a una frase que la persona entiende."""
    etiqueta = _ETIQUETAS_CAMPO.get(campo, campo or "Dato")
    tipo = error.get("type", "")
    ctx = error.get("ctx") or {}
    if tipo == "string_too_short":
        minimo = ctx.get("min_length")
        if minimo:
            return f"{etiqueta}: debe tener al menos {minimo} caracteres."
        return f"{etiqueta}: es demasiado corta."
    if tipo == "string_too_long":
        maximo = ctx.get("max_length")
        if maximo:
            return f"{etiqueta}: no puede superar {maximo} caracteres."
        return f"{etiqueta}: es demasiado larga."
    if tipo == "missing":
        return f"{etiqueta}: este dato es obligatorio."
    if tipo in {"value_error.email", "value_error"}:
        return f"{etiqueta}: el formato no es válido."
    # Último recurso: mensaje del validador, sin el prefijo técnico del campo si ya
    # viene redactado en español por un validador propio.
    mensaje = error.get("msg") or "valor no admitido"
    if campo and not mensaje.lower().startswith(campo.lower()):
        return f"{etiqueta}: {mensaje}"
    return mensaje


@asynccontextmanager
async def ciclo_vida(_: FastAPI):
    """Prepara el esquema, siembra catálogos y deja lista la cuenta administradora."""
    from app.core import cola, scheduler
    from app.modules.asignaciones import service as asignaciones
    from app.modules.catalogos import service as catalogos
    from app.modules.notificaciones import service as notificaciones
    from scripts.seed import asegurar_administrador

    # El vínculo entre un responsable y su cuenta se crea desde un enganche del ORM, así que se
    # registra antes de que nada escriba: si se instalara después, las escrituras del propio
    # arranque quedarían sin vincular.
    asignaciones.instalar_enganche()

    # La pimienta del hash de contraseñas no puede quedarse con el valor de ejemplo: viaja
    # dentro del paquete, así que cualquiera que lo tenga la conoce y el hash pierde su
    # protección frente a una copia robada de la base de datos.
    if "cambia-esta-clave" in settings.SECRET_KEY or len(settings.SECRET_KEY) < 32:
        log.warning(
            "SECRET_KEY conserva el valor de ejemplo o es demasiado corta. Es la pimienta "
            "del hash de contraseñas: cámbiala en el archivo .env por una cadena larga y "
            "aleatoria ANTES de registrar usuarios reales. Si la cambias después, las "
            "contraseñas existentes dejarán de verificarse y habrá que restablecerlas."
        )

    init_db()
    db = SessionLocal()
    try:
        creados = catalogos.sembrar(db)
        reglas = notificaciones.sembrar_reglas(db)
        if creados["roles"] or creados["parametros"] or reglas:
            log.info(
                "Siembra inicial: %s rol(es), %s parámetro(s), %s regla(s) de vigilancia.",
                creados["roles"], creados["parametros"], reglas,
            )
        asegurar_administrador(db)
    finally:
        db.close()

    # Antes que el vigilante: su primera pasada ya puede dejar correos en la cola.
    notificaciones.instalar_cola()
    cola.iniciar()
    scheduler.iniciar()

    log.info("%s v%s — %s", settings.APP_NAME, settings.VERSION, settings.ENTIDAD)
    log.info("Interfaz   http://%s:%s", settings.HOST, settings.PORT)
    log.info("API docs   http://%s:%s/docs", settings.HOST, settings.PORT)
    yield
    scheduler.detener()
    cola.detener()
    log.info("SGR detenido.")


def _metodologia_vigente() -> str:
    """
    Nombre de la metodología que la entidad configuró.

    Si la base no está disponible todavía se devuelve el valor del archivo de configuración:
    el estado del servicio debe poder responder incluso antes de la primera siembra.
    """
    try:
        from app.core.database import SessionLocal
        from app.modules.catalogos import service as catalogos

        with SessionLocal() as sesion:
            return catalogos.leer(sesion, "metodologia", settings.METODOLOGIA)
    except Exception:  # noqa: BLE001
        return settings.METODOLOGIA


def crear_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.VERSION,
        description=(
            f"Sistema de gestión de riesgos de {settings.ENTIDAD}.\n\n"
            f"**Metodología:** {settings.METODOLOGIA}\n\n"
            "Cubre riesgos de **Seguridad de la Información (SI)**, "
            "**Continuidad del Negocio (CN)** y **Riesgo Operacional (RO)**: registro, "
            "controles, planes de acción, eventos de pérdida, indicadores, notificaciones, "
            "seguimiento y pista de auditoría."
        ),
        lifespan=ciclo_vida,
        # Con DOCS_HABILITADAS=false las tres rutas devuelven 404: no queda un mapa de la
        # API disponible para cualquiera que alcance el servidor.
        docs_url="/docs" if settings.DOCS_HABILITADAS else None,
        redoc_url="/redoc" if settings.DOCS_HABILITADAS else None,
        openapi_url="/openapi.json" if settings.DOCS_HABILITADAS else None,
    )

    # ── Registro de módulos ─────────────────────────────────────────────────
    from app.modules.actividad.router import router as actividad
    from app.modules.apariencia.router import router as apariencia
    from app.modules.apetito.router import router as apetito
    from app.modules.accesos.router import router as accesos
    from app.modules.asignaciones.router import router as asignaciones
    from app.modules.mfa.router import router as mfa
    from app.modules.perfiles.router import router as perfiles
    from app.modules.recuperacion.router import router as recuperacion
    from app.modules.registros.router import router as registros
    from app.modules.auditoria.router import router as auditoria
    from app.modules.auth.router import admin as usuarios, router as auth
    from app.modules.catalogos.router import (
        activos_router, areas_router, procesos_router, router as catalogos,
    )
    from app.modules.controles.router import anidado as controles_del_riesgo, router as controles
    from app.modules.directorio.router import acceso as acceso_entra, router as directorio
    from app.modules.evidencias.router import router as evidencias
    from app.modules.eventos.router import router as eventos
    from app.modules.importacion.router import router as importacion
    from app.modules.kri.router import router as kris
    from app.modules.notificaciones.router import router as notificaciones_router
    from app.modules.planes.router import anidado as planes_del_control, router as planes
    from app.modules.proyectos.router import router as proyectos
    from app.modules.tareas.router import router as tareas
    from app.modules.reportes.router import router as reportes
    from app.modules.riesgos.router import router as riesgos
    from app.modules.seguimiento.router import router as seguimiento

    # El registro de actividad envuelve toda la API. Se añade antes de los routers para
    # que también capture las peticiones que fallan por falta de permiso.
    from app.core.cabeceras import CabecerasDeSeguridad
    from app.core.red import OrigenReal
    from app.modules.actividad.middleware import RegistroDeActividad

    app.add_middleware(RegistroDeActividad)
    app.add_middleware(CabecerasDeSeguridad)
    # El último añadido es el primero en ejecutarse: el resto ya ve la dirección correcta.
    app.add_middleware(OrigenReal)

    for enrutador in (
        auth, usuarios,
        catalogos, areas_router, procesos_router, activos_router,
        riesgos, controles_del_riesgo, controles, planes_del_control, planes, proyectos,
        tareas,
        eventos, kris, seguimiento, notificaciones_router, auditoria, reportes,
        evidencias, apetito, actividad, importacion, apariencia, registros, mfa, recuperacion, accesos, perfiles, asignaciones,
        directorio, acceso_entra,
    ):
        app.include_router(enrutador)

    # ── Manejo uniforme de errores ──────────────────────────────────────────
    @app.exception_handler(StarletteHTTPException)
    async def error_http(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api"):
            return JSONResponse(
                {"error": exc.detail, "codigo": exc.status_code},
                status_code=exc.status_code,
                # Se conservan las cabeceras de la excepción: sin esto, un 429 pierde su
                # «Retry-After» y el cliente no sabe cuánto esperar, y un 401 pierde su
                # «WWW-Authenticate».
                headers=exc.headers,
            )
        if exc.status_code == 404 and (ESTATICOS / "index.html").exists():
            return FileResponse(ESTATICOS / "index.html")
        return JSONResponse(
            {"error": exc.detail}, status_code=exc.status_code, headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def error_validacion(_: Request, exc: RequestValidationError):
        detalles = []
        for e in exc.errors():
            campo = " → ".join(str(x) for x in e["loc"] if x not in ("body", "query"))
            detalles.append(_detalle_validacion(campo, e))
        return JSONResponse(
            {"error": "Revisa los datos enviados.", "detalles": detalles}, status_code=422
        )

    # ── Estado del servicio ─────────────────────────────────────────────────
    @app.get("/api/estado", tags=["Sistema"], summary="Verificar que el servicio responde")
    def estado() -> dict:
        return {
            "servicio": settings.APP_NAME,
            "version": settings.VERSION,
            "entidad": settings.ENTIDAD,
            # Se lee del parámetro editable y no del archivo de configuración: es lo que
            # la entidad definió en Administración, y es lo que muestra el membrete.
            "metodologia": _metodologia_vigente(),
            # La interfaz necesita saber en qué zona mostrar las horas: las marcas de
            # tiempo de la API son UTC, y sin esto cada equipo las interpretaría con su
            # propio reloj.
            "zona_horaria": settings.ZONA_HORARIA,
            "desplazamiento_utc": fechas.desplazamiento_horas(),
            "estado": "operativo",
        }

    # ── Interfaz web (se incorpora en la fase de front-end) ─────────────────
    if (ESTATICOS / "index.html").exists():
        app.mount("/", EstaticosRevalidados(directory=ESTATICOS, html=True), name="interfaz")

    return app


app = crear_app()
