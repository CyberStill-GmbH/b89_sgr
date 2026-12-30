"""
Registro de actividad.

Anota toda operación que hace cada usuario, consultas incluidas. Es lo que permite
responder «qué hizo esta persona el martes», que la pista de auditoría no puede contestar
porque solo guarda lo que cambió.

Tres decisiones que sostienen el módulo:

*Se nombra la operación en lenguaje entendible.* Un registro que dice
`GET /api/riesgos?criticidad=Alto` obliga a interpretar rutas; uno que dice «Consultó la
matriz de riesgos» se revisa sin ser programador.

*Se descarta el ruido.* La bandeja de avisos se consulta cada dos minutos sola; anotarlo
llenaría el registro de miles de líneas idénticas y dejaría enterrado lo que importa. Se
excluye por lista, y la lista es visible.

*No se guardan los datos enviados.* Solo la ruta, los filtros de consulta y el resultado.
Guardar el cuerpo de cada petición significaría duplicar información sensible —incluidas
contraseñas— en una tabla que se conserva durante meses.
"""
from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.database import ahora
from app.domain.models import RegistroActividad

# ─────────────────────────────────────────────────────────────────────────────
# Qué no se registra
# ─────────────────────────────────────────────────────────────────────────────

# Rutas que el propio sistema consulta de forma automática y repetida. Registrarlas
# no aporta nada al control y sí impide leer el registro.
RUTAS_EXCLUIDAS: tuple[str, ...] = (
    "/api/notificaciones/contador",
    "/api/estado",
    "/api/salud",
    "/docs",
    "/redoc",
    "/openapi.json",
)

PREFIJOS_EXCLUIDOS: tuple[str, ...] = (
    "/css/", "/js/", "/img/", "/favicon",
)

# El propio registro de actividad no se registra: consultarlo generaría entradas
# que ensucian justamente lo que se está revisando.
PREFIJOS_EXCLUIDOS_API: tuple[str, ...] = (
    "/api/actividad",
)


def debe_registrarse(ruta: str) -> bool:
    if ruta in RUTAS_EXCLUIDAS:
        return False
    if any(ruta.startswith(p) for p in PREFIJOS_EXCLUIDOS):
        return False
    if any(ruta.startswith(p) for p in PREFIJOS_EXCLUIDOS_API):
        return False
    # Solo se registra la API: los archivos de la interfaz no son actividad del usuario
    return ruta.startswith("/api/")


# ─────────────────────────────────────────────────────────────────────────────
# Nombre legible de la operación
# ─────────────────────────────────────────────────────────────────────────────

# Se ordenan de lo más específico a lo más general: gana la primera que coincide.
NOMBRES: tuple[tuple[str, str, str, str], ...] = (
    # método, patrón de ruta, naturaleza, nombre
    ("POST", r"^/api/auth/ingresar$", "acceso", "Inició sesión"),
    ("POST", r"^/api/auth/salir$", "acceso", "Cerró sesión"),
    ("POST", r"^/api/auth/cambiar-clave$", "seguridad", "Cambió su contraseña"),
    ("GET", r"^/api/auth/(yo|permisos)$", "sistema", "Recuperó su sesión"),

    ("GET", r"^/api/riesgos/mapa-calor$", "lectura", "Consultó el mapa de calor de riesgos"),
    ("GET", r"^/api/riesgos/resumen$", "lectura", "Consultó el resumen de la matriz"),
    ("GET", r"^/api/riesgos/\d+$", "lectura", "Abrió la ficha de un riesgo"),
    ("GET", r"^/api/riesgos$", "lectura", "Consultó la matriz de riesgos"),
    ("POST", r"^/api/riesgos/\d+/reevaluar$", "escritura", "Reevaluó un riesgo"),
    ("POST", r"^/api/riesgos/\d+/aprobar$", "escritura", "Aprobó la valoración de un riesgo"),
    ("POST", r"^/api/riesgos/\d+/controles$", "escritura", "Agregó un control a un riesgo"),
    ("POST", r"^/api/riesgos$", "escritura", "Registró un riesgo"),
    ("PATCH", r"^/api/riesgos/\d+$", "escritura", "Modificó un riesgo"),
    ("DELETE", r"^/api/riesgos/\d+$", "escritura", "Dio de baja un riesgo"),

    ("POST", r"^/api/controles/\d+/evaluar$", "escritura", "Evaluó un control"),
    ("POST", r"^/api/controles/\d+/planes$", "escritura", "Registró un plan sobre un control"),
    ("GET", r"^/api/controles/mapa-calor$", "lectura", "Consultó el mapa de calor de controles"),
    ("GET", r"^/api/controles", "lectura", "Consultó el inventario de controles"),
    ("PATCH", r"^/api/controles/\d+$", "escritura", "Modificó un control"),
    ("DELETE", r"^/api/controles/\d+$", "escritura", "Dio de baja un control"),

    ("POST", r"^/api/planes/\d+/avance$", "escritura", "Reportó el avance de un plan"),
    ("POST", r"^/api/planes/\d+/cerrar$", "escritura", "Cerró un plan de acción"),
    ("GET", r"^/api/planes", "lectura", "Consultó los planes de acción"),
    ("POST", r"^/api/planes$", "escritura", "Registró un plan de acción"),
    ("PATCH", r"^/api/planes/\d+$", "escritura", "Modificó un plan de acción"),

    ("POST", r"^/api/eventos/\d+/cerrar$", "escritura", "Cerró un evento de pérdida"),
    ("GET", r"^/api/eventos", "lectura", "Consultó la base de eventos de pérdida"),
    ("POST", r"^/api/eventos$", "escritura", "Registró un evento de pérdida"),
    ("PATCH", r"^/api/eventos/\d+$", "escritura", "Modificó un evento de pérdida"),

    ("POST", r"^/api/kris/\d+/medicion$", "escritura", "Registró la medición de un indicador"),
    ("GET", r"^/api/kris", "lectura", "Consultó los indicadores"),
    ("POST", r"^/api/kris$", "escritura", "Definió un indicador"),
    ("PATCH", r"^/api/kris/\d+$", "escritura", "Modificó un indicador"),
    ("DELETE", r"^/api/kris/\d+$", "escritura", "Dio de baja un indicador"),

    ("GET", r"^/api/seguimiento/agenda$", "lectura", "Consultó la agenda de pendientes"),
    ("GET", r"^/api/seguimiento", "lectura", "Consultó las revisiones de seguimiento"),
    ("POST", r"^/api/seguimiento$", "escritura", "Registró una revisión de seguimiento"),

    ("GET", r"^/api/evidencias/archivo/\d+$", "descarga", "Descargó un documento de evidencia"),
    ("POST", r"^/api/evidencias/archivo/\d+/verificar$", "lectura",
     "Verificó la integridad de una evidencia"),
    ("DELETE", r"^/api/evidencias/archivo/\d+$", "escritura", "Retiró un documento de evidencia"),
    ("POST", r"^/api/evidencias/", "escritura", "Adjuntó un documento de evidencia"),
    ("GET", r"^/api/evidencias/cobertura$", "lectura", "Consultó la cobertura documental"),
    ("GET", r"^/api/evidencias/", "lectura", "Consultó la evidencia de un registro"),

    ("GET", r"^/api/reportes/consolidado\.xlsx$", "descarga", "Descargó el reporte consolidado"),
    ("GET", r"^/api/reportes/.+\.xlsx$", "descarga", "Descargó un reporte en Excel"),
    ("GET", r"^/api/reportes/.+\.csv$", "descarga", "Descargó un reporte en CSV"),
    ("GET", r"^/api/reportes/informe-comite$", "lectura", "Consultó el informe del Comité"),
    ("GET", r"^/api/reportes", "lectura", "Consultó el catálogo de reportes"),

    ("POST", r"^/api/apetito$", "escritura", "Declaró el apetito de pérdida de un ejercicio"),
    ("PATCH", r"^/api/apetito/\d+$", "escritura", "Corrigió el apetito de pérdida"),
    ("GET", r"^/api/apetito", "lectura", "Consultó el apetito de pérdida"),

    ("POST", r"^/api/catalogos/calibracion/simular$", "lectura", "Simuló un cambio de calibración"),
    ("POST", r"^/api/catalogos/calibracion$", "configuracion", "Aplicó una calibración metodológica"),
    ("PUT", r"^/api/catalogos/parametros/", "configuracion", "Cambió un parámetro del sistema"),
    ("GET", r"^/api/catalogos", "lectura", "Consultó los catálogos y la metodología"),

    ("POST", r"^/api/admin/usuarios/\d+/restablecer-clave$", "seguridad",
     "Restableció la contraseña de un usuario"),
    ("POST", r"^/api/admin/usuarios/\d+/desbloquear$", "seguridad", "Desbloqueó una cuenta"),
    ("POST", r"^/api/admin/usuarios$", "seguridad", "Creó un usuario"),
    ("PATCH", r"^/api/admin/usuarios/\d+$", "seguridad", "Modificó un usuario"),
    ("GET", r"^/api/admin/usuarios", "lectura", "Consultó la lista de usuarios"),
    ("POST", r"^/api/admin/roles$", "seguridad", "Creó un rol"),
    ("PATCH", r"^/api/admin/roles/\d+$", "seguridad", "Modificó un rol"),
    ("DELETE", r"^/api/admin/roles/\d+$", "seguridad", "Eliminó un rol"),
    ("GET", r"^/api/admin/(roles|permisos|pantallas)", "lectura", "Consultó los roles y permisos"),

    ("GET", r"^/api/importacion/plantillas\.xlsx$", "descarga",
     "Descargó el juego completo de plantillas"),
    ("GET", r"^/api/importacion/plantilla/", "descarga",
     "Descargó una plantilla de importación"),
    ("POST", r"^/api/importacion/.+/revisar$", "lectura",
     "Revisó un archivo de importación, sin cargarlo"),
    ("POST", r"^/api/importacion/.+/aplicar$", "escritura",
     "Importó registros desde un archivo"),
    ("GET", r"^/api/importacion", "lectura", "Consultó el catálogo de plantillas"),

    ("GET", r"^/api/auditoria", "lectura", "Consultó la pista de auditoría"),
    ("POST", r"^/api/notificaciones/vigilancia/ejecutar$", "sistema",
     "Ejecutó la vigilancia de vencimientos"),
    ("PATCH", r"^/api/notificaciones/reglas/\d+$", "configuracion",
     "Ajustó una regla de vigilancia"),
    ("GET", r"^/api/notificaciones", "lectura", "Consultó la bandeja de avisos"),
    ("POST", r"^/api/notificaciones", "escritura", "Marcó avisos como leídos"),

    ("GET", r"^/api/areas|^/api/procesos|^/api/activos", "lectura", "Consultó un catálogo"),
    ("POST", r"^/api/areas|^/api/procesos|^/api/activos", "escritura", "Registró un catálogo"),
    ("PATCH", r"^/api/areas|^/api/procesos|^/api/activos", "escritura", "Modificó un catálogo"),
)

# Naturaleza por método, para lo que no coincide con ningún patrón
POR_METODO = {
    "GET": ("lectura", "Consultó información"),
    "POST": ("escritura", "Registró información"),
    "PATCH": ("escritura", "Modificó información"),
    "PUT": ("escritura", "Actualizó información"),
    "DELETE": ("escritura", "Eliminó información"),
}

NATURALEZAS = ("lectura", "escritura", "descarga", "acceso", "seguridad", "configuracion", "sistema")


def describir(metodo: str, ruta: str) -> tuple[str, str]:
    """Devuelve la naturaleza y el nombre legible de una operación."""
    for m, patron, naturaleza, nombre in NOMBRES:
        if m == metodo and re.search(patron, ruta):
            return naturaleza, nombre
    return POR_METODO.get(metodo, ("lectura", "Operación no clasificada"))


# ─────────────────────────────────────────────────────────────────────────────
# Registro
# ─────────────────────────────────────────────────────────────────────────────


def anotar(
    db: Session,
    *,
    usuario_id: int | None,
    usuario_texto: str | None,
    metodo: str,
    ruta: str,
    consulta: str | None,
    estado_http: int,
    duracion_ms: int,
    origen_ip: str | None,
    agente: str | None,
) -> RegistroActividad:
    naturaleza, operacion = describir(metodo, ruta)

    # El nombre no puede afirmar lo que no ocurrió: «Importó registros» con estado 422
    # sería tan falso como «Inició sesión» con estado 401. Toda operación fallida se
    # renombra para que la revisión no dé por hecho un cambio que se deshizo.
    if estado_http >= 400:
        if naturaleza == "acceso":
            operacion = "Intento de acceso fallido"
        elif estado_http in (401, 403):
            operacion = f"Acceso denegado: {operacion.lower()}"
        else:
            operacion = f"Intento rechazado: {operacion.lower()}"

    registro = RegistroActividad(
        usuario_id=usuario_id,
        usuario_texto=usuario_texto,
        metodo=metodo,
        ruta=ruta[:255],
        consulta=(consulta or None) and consulta[:500],
        operacion=operacion,
        naturaleza=naturaleza,
        estado_http=estado_http,
        duracion_ms=duracion_ms,
        origen_ip=origen_ip,
        agente=(agente or None) and agente[:255],
    )
    db.add(registro)
    return registro


# ─────────────────────────────────────────────────────────────────────────────
# Consulta y depuración
# ─────────────────────────────────────────────────────────────────────────────


def resumen(db: Session, dias: int = 7) -> dict:
    """Actividad de los últimos días, para ver de un vistazo quién usa el sistema y cómo."""
    desde = ahora() - timedelta(days=dias)

    def agrupar(columna, limite: int = 40) -> dict[str, int]:
        filas = db.execute(
            select(columna, func.count(RegistroActividad.id))
            .where(RegistroActividad.creado_en >= desde)
            .group_by(columna)
            .order_by(func.count(RegistroActividad.id).desc())
            .limit(limite)
        ).all()
        return {(clave or "—"): total for clave, total in filas}

    total = db.execute(
        select(func.count(RegistroActividad.id)).where(RegistroActividad.creado_en >= desde)
    ).scalar_one()

    fallidas = db.execute(
        select(func.count(RegistroActividad.id)).where(
            RegistroActividad.creado_en >= desde, RegistroActividad.estado_http >= 400
        )
    ).scalar_one()

    denegadas = db.execute(
        select(func.count(RegistroActividad.id)).where(
            RegistroActividad.creado_en >= desde,
            RegistroActividad.estado_http.in_((401, 403)),
        )
    ).scalar_one()

    return {
        "dias": dias,
        "operaciones": total,
        "operaciones_fallidas": fallidas,
        "accesos_denegados": denegadas,
        "por_usuario": agrupar(RegistroActividad.usuario_texto),
        "por_naturaleza": agrupar(RegistroActividad.naturaleza),
        "por_operacion": agrupar(RegistroActividad.operacion, 20),
        # Solo las descargas que se completaron: un intento denegado no extrajo nada,
        # y contarlo como información que salió del sistema sería un dato falso.
        "descargas": db.execute(
            select(func.count(RegistroActividad.id)).where(
                RegistroActividad.creado_en >= desde,
                RegistroActividad.naturaleza == "descarga",
                RegistroActividad.estado_http < 400,
            )
        ).scalar_one(),
        "descargas_denegadas": db.execute(
            select(func.count(RegistroActividad.id)).where(
                RegistroActividad.creado_en >= desde,
                RegistroActividad.naturaleza == "descarga",
                RegistroActividad.estado_http >= 400,
            )
        ).scalar_one(),
    }


def purgar(db: Session, dias: int) -> int:
    """
    Elimina la actividad más antigua que el plazo de conservación.

    El registro crece rápido porque anota también las consultas, así que necesita un
    plazo: sin él, la tabla acaba pesando más que todo el resto del sistema.
    """
    corte = ahora() - timedelta(days=max(1, dias))
    resultado = db.execute(
        delete(RegistroActividad).where(RegistroActividad.creado_en < corte)
    )
    db.commit()
    return resultado.rowcount or 0
