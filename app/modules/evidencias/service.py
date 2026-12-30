"""
Evidencias documentales.

Adjunta archivos a los registros del sistema: el arqueo firmado que prueba que el control
se ejecutó, el acta que respalda el cierre de un plan, el informe forense de un evento.

Sin evidencia adjunta, la evaluación de un control es una afirmación sin respaldo: dice
que el control opera, pero no lo demuestra. Este módulo es lo que convierte esa afirmación
en algo verificable ante una auditoría.

Criterios de seguridad, que conviene no relajar:

*El nombre que envía el navegador nunca se usa para construir la ruta.* Se guarda para
mostrarlo y para la descarga, pero el archivo en disco se llama por un identificador que
genera el sistema. Un nombre como «../../.env» no puede escapar de la carpeta porque nunca
llega a tocar el sistema de archivos.

*Se calcula el hash SHA-256 al guardar.* Permite demostrar después que el archivo es el
mismo que se adjuntó y no una versión alterada, que es justamente lo que una auditoría
necesita comprobar de una evidencia.

*Los archivos viven fuera de la base de datos.* La base se mantiene liviana y respaldable,
pero eso obliga a respaldar las dos cosas: la base y la carpeta de evidencias.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from datetime import date
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.domain.models import (
    AccesoMatriz, AprobacionPerfil, Cargo, Control, Evidencia, EventoRiesgo, Kri,
    PermisoTemporal, PlanAccion, Proceso,
    Riesgo, Seguimiento, Tarea, Usuario,
)

# ─────────────────────────────────────────────────────────────────────────────
# Entidades que admiten evidencia
# ─────────────────────────────────────────────────────────────────────────────

# Para cada una: el modelo, cómo nombrarla, y los permisos que rigen cada operación.
# Adjuntar admite cualquiera de los permisos listados, porque en la práctica quien evalúa
# un control no siempre es quien lo edita.
ENTIDADES: dict[str, dict] = {
    "control": {
        "modelo": Control,
        "etiqueta": "control",
        "ver": ("control:ver",),
        "adjuntar": ("control:evaluar", "control:editar"),
        "eliminar": ("control:desestimar",),
    },
    "plan_accion": {
        "modelo": PlanAccion,
        "etiqueta": "plan de acción",
        "ver": ("plan:ver",),
        "adjuntar": ("plan:editar", "plan:validar"),
        "eliminar": ("plan:desestimar",),
    },
    "tarea": {
        "modelo": Tarea,
        "etiqueta": "tarea",
        # Permisos propios de la tarea: quien la ejecuta tiene que poder adjuntar el
        # respaldo que su cierre exige, sin necesitar permiso sobre el plan que la contiene.
        "ver": ("tarea:ver",),
        "adjuntar": ("tarea:editar",),
        "eliminar": ("tarea:editar",),
    },
    "evento_riesgo": {
        "modelo": EventoRiesgo,
        "etiqueta": "evento de pérdida",
        "ver": ("evento:ver",),
        "adjuntar": ("evento:editar", "evento:cerrar"),
        "eliminar": ("evento:editar",),
    },
    "riesgo": {
        "modelo": Riesgo,
        "etiqueta": "riesgo",
        "ver": ("riesgo:ver",),
        "adjuntar": ("riesgo:editar",),
        "eliminar": ("riesgo:desestimar",),
    },
    # ── Accesos ──────────────────────────────────────────────────────────────
    #
    # Tanto conceder un acceso temporal como cambiar lo que la matriz establece para un cargo
    # nacen de una autorización, que casi siempre es un correo. Sin poder adjuntarla, la
    # anotación dice qué se decidió pero no prueba que alguien lo haya autorizado, y en una
    # revisión de accesos eso es precisamente lo que se pide.
    "permiso_temporal": {
        "modelo": PermisoTemporal,
        "etiqueta": "permiso temporal de acceso",
        "ver": ("acceso:ver",),
        "adjuntar": ("acceso:administrar",),
        "eliminar": ("acceso:administrar",),
    },
    "aprobacion_perfil": {
        "modelo": AprobacionPerfil,
        "etiqueta": "aprobación de perfil",
        "ver": ("usuario:ver",),
        "adjuntar": ("usuario:administrar",),
        "eliminar": ("usuario:administrar",),
    },
    "cargo": {
        "modelo": Cargo,
        "etiqueta": "cargo",
        "ver": ("acceso:ver",),
        "adjuntar": ("acceso:administrar",),
        "eliminar": ("acceso:administrar",),
    },
    "acceso_matriz": {
        "modelo": AccesoMatriz,
        "etiqueta": "acceso de la matriz",
        "ver": ("acceso:ver",),
        "adjuntar": ("acceso:administrar",),
        "eliminar": ("acceso:administrar",),
    },
    "seguimiento": {
        "modelo": Seguimiento,
        "etiqueta": "revisión de seguimiento",
        "ver": ("seguimiento:ver",),
        "adjuntar": ("seguimiento:registrar",),
        "eliminar": ("seguimiento:registrar",),
    },
    "kri": {
        "modelo": Kri,
        "etiqueta": "indicador",
        "ver": ("kri:ver",),
        "adjuntar": ("kri:medir", "kri:editar"),
        "eliminar": ("kri:editar",),
    },
}

# ─────────────────────────────────────────────────────────────────────────────
# Tipos admitidos
# ─────────────────────────────────────────────────────────────────────────────

# Lista blanca por extensión. Se prefiere permitir poco y ampliar cuando haga falta:
# un adjunto ejecutable en un repositorio de evidencias no tiene ningún uso legítimo.
TIPOS_ADMITIDOS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".msg": "application/vnd.ms-outlook",
    ".eml": "message/rfc822",
    ".zip": "application/zip",
    ".p7s": "application/pkcs7-signature",
    ".xml": "application/xml",
}

# Firmas de archivo, para no confiar solo en la extensión
FIRMAS: tuple[tuple[bytes, tuple[str, ...]], ...] = (
    (b"%PDF-", (".pdf",)),
    (b"\x89PNG\r\n\x1a\n", (".png",)),
    (b"\xff\xd8\xff", (".jpg", ".jpeg")),
    (b"GIF87a", (".gif",)),
    (b"GIF89a", (".gif",)),
    (b"PK\x03\x04", (".docx", ".xlsx", ".pptx", ".zip")),
    (b"\xd0\xcf\x11\xe0", (".doc", ".xls", ".msg")),
)

TAMANO_MAXIMO = settings.MAX_UPLOAD_MB * 1024 * 1024
TROZO = 1024 * 1024  # se lee en bloques de 1 MB para no cargar el archivo entero en memoria


# ─────────────────────────────────────────────────────────────────────────────
# Saneamiento
# ─────────────────────────────────────────────────────────────────────────────


def sanear_nombre(nombre: str) -> str:
    """
    Limpia el nombre que envía el navegador para poder mostrarlo sin riesgo.

    Se descarta cualquier componente de ruta y se conserva solo el nombre base. Este valor
    nunca se usa para construir la ubicación en disco; sirve para mostrarlo en la lista y
    para proponerlo al descargar.
    """
    base = Path(str(nombre or "")).name
    base = unicodedata.normalize("NFC", base)
    base = base.replace("\x00", "").replace("\r", " ").replace("\n", " ")
    # Se retiran los caracteres que rompen un encabezado de descarga o un nombre en Windows
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)
    # Y se colapsan las secuencias de puntos: aunque la ubicación en disco no depende de este
    # nombre, dejar «..» en un texto que se devuelve en un encabezado de descarga y se muestra
    # en pantalla es una arista que no aporta nada.
    base = re.sub(r"\.{2,}", ".", base).strip(" .")
    if not base:
        base = "adjunto"
    return base[:200]


def extension_de(nombre: str) -> str:
    return Path(sanear_nombre(nombre)).suffix.lower()


def _validar_entidad(entidad: str) -> dict:
    if entidad not in ENTIDADES:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            {
                "error": f"No se puede adjuntar evidencia a «{entidad}».",
                "detalles": [f"Entidades admitidas: {', '.join(sorted(ENTIDADES))}."],
            },
        )
    return ENTIDADES[entidad]


def obtener_registro(db: Session, entidad: str, entidad_id: int):
    """Comprueba que el registro al que se adjunta exista de verdad."""
    definicion = _validar_entidad(entidad)
    objeto = db.get(definicion["modelo"], entidad_id)
    if objeto is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No existe el {definicion['etiqueta']} indicado.",
        )
    return objeto


def etiqueta_de(objeto) -> str:
    """Cómo referirse al registro en los mensajes y en la pista de auditoría."""
    for campo in ("codigo", "titulo", "nombre"):
        valor = getattr(objeto, campo, None)
        if valor:
            return str(valor)
    return f"#{objeto.id}"


# ─────────────────────────────────────────────────────────────────────────────
# Almacenamiento
# ─────────────────────────────────────────────────────────────────────────────


def _carpeta(entidad: str) -> Path:
    """
    Carpeta de destino, siempre dentro del directorio configurado.

    Se agrupa por entidad y por mes para que la carpeta no acumule miles de archivos en un
    solo nivel, lo que vuelve lento cualquier respaldo.
    """
    destino = settings.DIR_EVIDENCIAS / entidad / f"{date.today():%Y-%m}"
    destino.mkdir(parents=True, exist_ok=True)
    return destino


def ruta_de(evidencia: Evidencia) -> Path:
    """
    Ubicación en disco de una evidencia, verificando que no escape del directorio.

    La comprobación es redundante porque el nombre almacenado lo genera el sistema, pero
    una defensa que solo depende de que el nombre sea correcto es una defensa frágil.
    """
    base = settings.DIR_EVIDENCIAS.resolve()
    ruta = (base / evidencia.nombre_almacenado).resolve()
    if not ruta.is_relative_to(base):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "La ruta del archivo es inválida. Informa al administrador del sistema.",
        )
    return ruta


def _detectar_por_firma(cabecera: bytes) -> tuple[str, ...] | None:
    for firma, extensiones in FIRMAS:
        if cabecera.startswith(firma):
            return extensiones
    return None


async def guardar(
    db: Session,
    entidad: str,
    entidad_id: int,
    archivo: UploadFile,
    descripcion: str | None,
    subido_por: str,
) -> tuple[Evidencia, list[str]]:
    """
    Valida y almacena el archivo, devolviendo el registro y las advertencias.

    El tamaño se controla mientras se escribe y no por lo que declara el cliente: un
    encabezado de longitud puede mentir, el flujo de bytes no.
    """
    _validar_entidad(entidad)
    obtener_registro(db, entidad, entidad_id)

    nombre = sanear_nombre(archivo.filename or "")
    extension = extension_de(nombre)

    if extension not in TIPOS_ADMITIDOS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": f"No se admiten archivos «{extension or 'sin extensión'}».",
                "detalles": [
                    "Tipos admitidos: " + ", ".join(sorted(TIPOS_ADMITIDOS)) + ".",
                    "Si necesitas otro formato, pide al administrador que lo habilite.",
                ],
            },
        )

    cabecera = await archivo.read(8)
    await archivo.seek(0)
    esperadas = _detectar_por_firma(cabecera)
    advertencias: list[str] = []
    if esperadas and extension not in esperadas:
        advertencias.append(
            f"El contenido del archivo no parece corresponder a la extensión «{extension}»: "
            f"su firma es de {', '.join(esperadas)}. Se guardó igualmente, pero conviene "
            "verificar que sea el documento correcto."
        )

    destino = _carpeta(entidad)
    almacenado = f"{uuid.uuid4().hex}{extension}"
    ruta = destino / almacenado
    relativa = ruta.relative_to(settings.DIR_EVIDENCIAS).as_posix()

    resumen = hashlib.sha256()
    total = 0
    try:
        with ruta.open("wb") as salida:
            while True:
                trozo = await archivo.read(TROZO)
                if not trozo:
                    break
                total += len(trozo)
                if total > TAMANO_MAXIMO:
                    salida.close()
                    ruta.unlink(missing_ok=True)
                    raise HTTPException(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        {
                            "error": (
                                f"El archivo supera el límite de "
                                f"{settings.MAX_UPLOAD_MB} MB por adjunto."
                            ),
                            "detalles": [
                                "Si es un escaneo, reduce la resolución o divídelo en partes.",
                            ],
                        },
                    )
                resumen.update(trozo)
                salida.write(trozo)
    except HTTPException:
        raise
    except OSError as error:
        ruta.unlink(missing_ok=True)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"No se pudo guardar el archivo en disco: {error}",
        ) from error

    if total == 0:
        ruta.unlink(missing_ok=True)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El archivo está vacío. Verifica que se haya seleccionado el documento correcto.",
        )

    huella = resumen.hexdigest()

    # Un mismo documento adjuntado dos veces al mismo registro casi siempre es un descuido
    duplicado = db.execute(
        select(Evidencia).where(
            Evidencia.entidad == entidad,
            Evidencia.entidad_id == entidad_id,
            Evidencia.sha256 == huella,
        )
    ).scalars().first()
    if duplicado:
        advertencias.append(
            f"Este archivo es idéntico a «{duplicado.nombre_original}», que ya estaba "
            "adjunto en el mismo registro."
        )

    evidencia = Evidencia(
        entidad=entidad,
        entidad_id=entidad_id,
        nombre_original=nombre,
        nombre_almacenado=relativa,
        tipo_mime=archivo.content_type or TIPOS_ADMITIDOS[extension],
        tamano_bytes=total,
        sha256=huella,
        descripcion=descripcion,
        subido_por=subido_por,
    )
    db.add(evidencia)
    db.flush()
    return evidencia, advertencias


def obtener(db: Session, evidencia_id: int) -> Evidencia:
    evidencia = db.get(Evidencia, evidencia_id)
    if evidencia is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la evidencia indicada.")
    return evidencia


# ─────────────────────────────────────────────────────────────────────────────
# Ámbito de área para la descarga de archivos
#
# El permiso funcional («control:ver») dice si un perfil puede ver controles; no dice de qué
# área. La matriz de riesgos es de visibilidad global a propósito —la revisión cruzada entre
# áreas es parte del modelo—, pero el ARCHIVO de evidencia es más sensible que un puntaje: es
# el documento confidencial que lo respalda. Por eso la descarga del archivo se limita al área
# del registro, salvo para los roles de revisión global (segunda y tercera línea y dirección),
# que por su función sí revisan toda la entidad.
# ─────────────────────────────────────────────────────────────────────────────

# Un perfil con cualquiera de estos permisos revisa de forma transversal por diseño: segunda
# línea (Gestor), tercera línea (Auditoría), dirección (Alta Dirección) y Administrador. Los
# perfiles ligados a un área —Responsable de Proceso y Consulta— no tienen ninguno, y por eso
# quedan acotados al suyo.
PERMISOS_ALCANCE_GLOBAL: frozenset[str] = frozenset({
    "auditoria:ver", "riesgo:aprobar", "plan:validar", "control:evaluar", "acceso:administrar",
})


def tiene_alcance_global(usuario: Usuario) -> bool:
    """¿El perfil revisa de forma transversal, sin quedar acotado a su área?"""
    return any(usuario.puede(p) for p in PERMISOS_ALCANCE_GLOBAL)


def area_de_registro(db: Session, registro) -> int | None:
    """
    Área a la que pertenece el registro al que se adjuntó la evidencia.

    Sube por el padre más cercano que tenga área: un control la hereda de su riesgo, una tarea
    de su plan, y así. Devuelve None cuando la entidad no pertenece a un área (p. ej. un cargo
    o una celda de la matriz de accesos), en cuyo caso no hay restricción de área que aplicar.
    """
    visto: set[int] = set()
    actual = registro
    while actual is not None and id(actual) not in visto:
        visto.add(id(actual))
        area = getattr(actual, "area_id", None)
        if area:
            return area
        for atributo, modelo in (
            ("riesgo_id", Riesgo),
            ("control_id", Control),
            ("plan_id", PlanAccion),
            ("proceso_id", Proceso),
        ):
            padre_id = getattr(actual, atributo, None)
            if padre_id:
                actual = db.get(modelo, padre_id)
                break
        else:
            return None
    return None


def exigir_alcance_de_area(db: Session, usuario: Usuario, evidencia: Evidencia) -> None:
    """
    Comprueba que el perfil pueda ver el ARCHIVO según el área del registro.

    No reemplaza al permiso funcional —que se exige aparte—, lo acota: un perfil de solo lectura
    o de primera línea solo descarga los adjuntos de su propia área; los roles de revisión global
    descargan los de cualquiera. Sin esto, enumerar IDs permitía sacar el documento confidencial
    de un área ajena con el permiso de consulta.
    """
    if tiene_alcance_global(usuario):
        return
    registro = obtener_registro(db, evidencia.entidad, evidencia.entidad_id)
    area = area_de_registro(db, registro)
    if area is None or usuario.area_id == area:
        return
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        "Este documento pertenece a otra área. Tu perfil solo accede a la evidencia de la "
        "tuya; la revisión entre áreas corresponde a los roles de segunda y tercera línea.",
    )


def listar(db: Session, entidad: str, entidad_id: int) -> list[Evidencia]:
    _validar_entidad(entidad)
    return list(db.execute(
        select(Evidencia)
        .where(Evidencia.entidad == entidad, Evidencia.entidad_id == entidad_id)
        .order_by(Evidencia.creado_en.desc())
    ).scalars().all())


def eliminar(db: Session, evidencia: Evidencia) -> None:
    """
    Borra el registro y el archivo.

    El asiento de auditoría con el hash queda registrado antes de borrar, de modo que la
    pista conserve constancia de qué documento existió y quién lo retiró.
    """
    ruta = ruta_de(evidencia)
    db.delete(evidencia)
    db.flush()
    ruta.unlink(missing_ok=True)


def verificar(db: Session, evidencia: Evidencia) -> dict:
    """
    Recalcula el hash del archivo y lo compara con el registrado.

    Es la comprobación que permite afirmar ante una auditoría que la evidencia no se
    alteró desde que se adjuntó.
    """
    ruta = ruta_de(evidencia)
    if not ruta.exists():
        return {
            "integra": False,
            "motivo": "El archivo no está en la carpeta de evidencias.",
            "sha256_registrado": evidencia.sha256,
            "sha256_actual": None,
            "recomendacion": (
                "Restaura la carpeta de evidencias desde el respaldo, o vuelve a adjuntar "
                "el documento."
            ),
        }

    resumen = hashlib.sha256()
    tamano = 0
    with ruta.open("rb") as entrada:
        while trozo := entrada.read(TROZO):
            resumen.update(trozo)
            tamano += len(trozo)
    actual = resumen.hexdigest()
    integra = actual == evidencia.sha256

    return {
        "integra": integra,
        "motivo": None if integra else "El contenido del archivo cambió desde que se adjuntó.",
        "sha256_registrado": evidencia.sha256,
        "sha256_actual": actual,
        "tamano_registrado": evidencia.tamano_bytes,
        "tamano_actual": tamano,
        "recomendacion": None if integra else (
            "No uses este archivo como evidencia hasta aclarar el cambio. Queda constancia "
            "de la verificación en la pista de auditoría."
        ),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Cobertura documental
# ─────────────────────────────────────────────────────────────────────────────


def conteo_por_entidad(db: Session, entidad: str, ids: list[int]) -> dict[int, int]:
    """Cuántas evidencias tiene cada registro, para mostrarlo en los listados."""
    if not ids:
        return {}
    filas = db.execute(
        select(Evidencia.entidad_id, func.count(Evidencia.id))
        .where(Evidencia.entidad == entidad, Evidencia.entidad_id.in_(ids))
        .group_by(Evidencia.entidad_id)
    ).all()
    return {entidad_id: total for entidad_id, total in filas}


def cobertura(db: Session) -> dict:
    """
    Dónde falta respaldo documental.

    El caso que más importa es el control evaluado que declara una evidencia esperada pero
    no tiene ningún archivo adjunto: la evaluación afirma que el control opera, y no hay
    con qué demostrarlo. También se listan los planes cerrados sin acta y los eventos
    cerrados sin sustento, porque son los cierres que una auditoría revisa primero.
    """
    controles = db.execute(
        select(Control).where(Control.activo == True)
    ).scalars().unique().all()
    conteo_controles = conteo_por_entidad(db, "control", [c.id for c in controles])

    controles_sin_evidencia = [
        {
            "id": c.id,
            "codigo": c.codigo,
            "nombre": c.nombre,
            "evidencia_esperada": c.evidencia_esperada,
            "solidez": c.solidez,
            "efectividad": c.efectividad,
            "riesgo_id": c.riesgo_id,
        }
        for c in controles
        if c.solidez is not None and not conteo_controles.get(c.id)
    ]

    planes = db.execute(
        select(PlanAccion).where(PlanAccion.estado == "Cerrado")
    ).scalars().all()
    conteo_planes = conteo_por_entidad(db, "plan_accion", [p.id for p in planes])
    planes_sin_acta = [
        {
            "id": p.id, "codigo": p.codigo, "accion": p.accion,
            "fecha_cierre_real": p.fecha_cierre_real, "validado_por": p.validado_por,
        }
        for p in planes if not conteo_planes.get(p.id)
    ]

    eventos = db.execute(
        select(EventoRiesgo).where(EventoRiesgo.estado == "Cerrado")
    ).scalars().all()
    conteo_eventos = conteo_por_entidad(db, "evento_riesgo", [e.id for e in eventos])
    eventos_sin_sustento = [
        {
            "id": e.id, "codigo": e.codigo, "titulo": e.titulo,
            "perdida_neta": e.perdida_neta,
        }
        for e in eventos if not conteo_eventos.get(e.id)
    ]

    totales = db.execute(
        select(func.count(Evidencia.id), func.sum(Evidencia.tamano_bytes))
    ).one()

    controles_evaluados = sum(1 for c in controles if c.solidez is not None)
    con_respaldo = controles_evaluados - len(controles_sin_evidencia)

    return {
        "archivos": totales[0] or 0,
        "espacio_ocupado_bytes": int(totales[1] or 0),
        "limite_por_archivo_mb": settings.MAX_UPLOAD_MB,
        "controles_evaluados": controles_evaluados,
        "controles_con_respaldo": con_respaldo,
        "porcentaje_respaldo": (
            round(con_respaldo / controles_evaluados * 100, 1)
            if controles_evaluados else None
        ),
        "controles_sin_evidencia": controles_sin_evidencia,
        "planes_cerrados_sin_acta": planes_sin_acta,
        "eventos_cerrados_sin_sustento": eventos_sin_sustento,
    }
