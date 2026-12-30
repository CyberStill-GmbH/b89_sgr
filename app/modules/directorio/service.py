"""
Directorio corporativo: trae del grupo de Entra ID las cuentas que deben existir en el sistema.

Las tres garantías que sostienen este módulo
────────────────────────────────────────────

**1 · Solo el grupo, nunca el inquilino.** La única consulta de personas que existe en todo el
código es la de miembros de UN grupo (`graph.miembros_del_grupo`). No hay ninguna llamada a
`/users` ni ninguna forma de enumerar el directorio completo, así que ni un error de
configuración ni un permiso concedido de más pueden hacer que entren cuentas ajenas al grupo.
Y en cada ingreso por SSO se vuelve a preguntar si la persona sigue en el grupo: sacar a
alguien del grupo en Azure le cierra la puerta en el acto, sin esperar a la próxima
sincronización.

**2 · Las cuentas locales son intocables.** La sincronización solo escribe sobre filas con
`origen = 'entra'`. La cuenta del administrador del sistema, y cualquier otra creada a mano,
quedan fuera de su alcance por construcción y no por una condición que alguien pueda olvidar:
la consulta de bajas ya filtra por origen, y el alta se niega a apropiarse de un nombre que
pertenezca a una cuenta local. Si mañana se revoca el secreto, se borra el grupo o se pierde el
inquilino, el administrador sigue entrando con su contraseña.

**3 · Nunca se queda el sistema sin administrador.** Antes de desactivar una cuenta con permiso
de administrar usuarios se comprueba que quede otra activa. Si no queda, la baja se omite y se
informa, en lugar de dejar un sistema en el que nadie puede entrar a arreglarlo.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import ahora
from app.domain.models import Configuracion, Rol, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.directorio import graph
from app.modules.directorio.graph import ErrorDirectorio

log = logging.getLogger("sgr.directorio")

GRUPO_CONFIG = "directorio"

# Valor que se guarda como hash de contraseña de una cuenta del directorio.
#
# No es una contraseña imposible de adivinar: es una cadena que NO TIENE la forma de un hash, y
# por eso `security.verificar_clave` la rechaza siempre, sin siquiera calcular nada. Una cuenta
# del directorio no tiene contraseña en este sistema, y no la tiene de una forma que se ve a
# simple vista al mirar la tabla.
SIN_CLAVE_LOCAL = "sin-clave-local"

# Caracteres admitidos en un nombre de usuario derivado del directorio.
_LIMPIEZA = re.compile(r"[^a-z0-9._-]+")


# ─────────────────────────────────────────────────────────────────────────────
# Configuración
# ─────────────────────────────────────────────────────────────────────────────

DEFECTOS: dict[str, str] = {
    "entra_habilitado": "0",
    "entra_sso": "1",
    "entra_tenant_id": "",
    "entra_client_id": "",
    "entra_grupo_id": "",
    "entra_grupo_nombre": "",
    "entra_area_id": "",
    # Qué hacer con quien sale del grupo. «desactivar» es lo correcto para un control de
    # acceso: la cuenta deja de entrar pero conserva su historial, sus riesgos asignados y su
    # rastro de auditoría. Borrarla no es una opción que este sistema ofrezca, porque
    # arrastraría registros que una entidad supervisada tiene que conservar.
    "entra_al_salir": "desactivar",
    # Si alguien del grupo que todavía no tiene cuenta puede crearla entrando por Microsoft,
    # sin esperar a la sincronización. Es cómodo y sigue siendo seguro: la pertenencia al
    # grupo se comprueba contra Graph en ese mismo instante.
    "entra_alta_en_ingreso": "1",
    # Si al sincronizar se refrescan nombre, correo, cargo y área desde el directorio.
    "entra_actualizar_datos": "1",
    # Si una cuenta del directorio con segundo factor configurado ACÁ debe presentarlo además
    # del ingreso de Microsoft. Se deja exigido por defecto: un control que el sistema tiene
    # activo no debería desaparecer sin que nadie lo decida.
    "entra_exigir_segundo_factor": "1",
    "entra_ultima_sincronizacion": "",
}


def _leer(db: Session, clave: str) -> str:
    fila = db.execute(
        select(Configuracion).where(Configuracion.clave == clave)
    ).scalar_one_or_none()
    if fila is not None and fila.valor is not None:
        return fila.valor
    return DEFECTOS.get(clave, "")


def _escribir(db: Session, clave: str, valor: str) -> None:
    fila = db.execute(
        select(Configuracion).where(Configuracion.clave == clave)
    ).scalar_one_or_none()
    if fila is None:
        fila = Configuracion(clave=clave, valor=valor, grupo=GRUPO_CONFIG)
    else:
        fila.valor = valor
        fila.grupo = GRUPO_CONFIG
    db.add(fila)


def _si(valor: str) -> bool:
    return str(valor).strip().lower() in ("1", "true", "si", "sí", "yes")


def configuracion(db: Session) -> dict:
    """
    La configuración vigente, combinando lo guardado en la base con lo del archivo .env.

    Lo guardado manda; el .env aporta los valores de partida. Así, una entidad puede dejar
    todo escrito en el .env al instalar, y aun así cambiar el grupo desde la pantalla sin
    tocar el servidor.
    """
    tenant = _leer(db, "entra_tenant_id") or settings.ENTRA_TENANT_ID
    cliente = _leer(db, "entra_client_id") or settings.ENTRA_CLIENT_ID
    grupo_id = _leer(db, "entra_grupo_id") or settings.ENTRA_GRUPO_ID

    return {
        "habilitado": _si(_leer(db, "entra_habilitado")),
        "sso": _si(_leer(db, "entra_sso")),
        "tenant_id": tenant.strip(),
        "client_id": cliente.strip(),
        "client_secret": settings.ENTRA_CLIENT_SECRET.strip(),
        "grupo_id": grupo_id.strip(),
        "grupo_nombre": _leer(db, "entra_grupo_nombre"),
        "area_id": _entero(_leer(db, "entra_area_id")),
        "al_salir": _leer(db, "entra_al_salir") or "desactivar",
        "alta_en_ingreso": _si(_leer(db, "entra_alta_en_ingreso")),
        "actualizar_datos": _si(_leer(db, "entra_actualizar_datos")),
        "exigir_segundo_factor": _si(_leer(db, "entra_exigir_segundo_factor")),
        "autoridad": settings.ENTRA_AUTORIDAD.rstrip("/"),
        "graph": settings.ENTRA_GRAPH.rstrip("/"),
        "espera": settings.ENTRA_ESPERA_SEGUNDOS,
        "redirect_uri": settings.ENTRA_REDIRECT_URI.strip(),
    }


def _entero(valor: str) -> int | None:
    try:
        return int(valor) if str(valor).strip() else None
    except (TypeError, ValueError):
        return None


CAMPOS_EDITABLES = {
    "habilitado": "entra_habilitado",
    "sso": "entra_sso",
    "tenant_id": "entra_tenant_id",
    "client_id": "entra_client_id",
    "grupo_id": "entra_grupo_id",
    "grupo_nombre": "entra_grupo_nombre",
    "area_id": "entra_area_id",
    "al_salir": "entra_al_salir",
    "alta_en_ingreso": "entra_alta_en_ingreso",
    "actualizar_datos": "entra_actualizar_datos",
    "exigir_segundo_factor": "entra_exigir_segundo_factor",
}


def guardar_configuracion(db: Session, cambios: dict, autor: Usuario) -> dict:
    """Escribe la configuración. El secreto NO pasa por acá: vive solo en el .env."""
    if "client_secret" in cambios:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "error": "El secreto de la aplicación no se guarda desde esta pantalla.",
                "detalles": [
                    "Escríbelo en el archivo .env del servidor, en ENTRA_CLIENT_SECRET, y "
                    "reinicia el sistema.",
                    "Se hace así para que el secreto no viaje en los respaldos de la base de "
                    "datos ni en las copias que se llevan a un entorno de pruebas.",
                ],
            },
        )

    antes = configuracion(db)

    if cambios.get("al_salir") not in (None, "desactivar", "conservar"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Lo que se hace con quien sale del grupo solo puede ser «desactivar» o «conservar».",
        )

    for campo, clave in CAMPOS_EDITABLES.items():
        if campo not in cambios or cambios[campo] is None:
            continue
        valor = cambios[campo]
        if isinstance(valor, bool):
            valor = "1" if valor else "0"
        _escribir(db, clave, str(valor).strip())

    # Cambiar inquilino o aplicación invalida el testigo guardado en memoria.
    graph.limpiar_cache()

    # La sesión no vuelca sola (autoflush=False): sin esto, la lectura de abajo devolvería la
    # configuración anterior y el asiento de auditoría registraría un cambio que no refleja.
    db.flush()
    despues = configuracion(db)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="configuracion",
        descripcion=(
            "Se ajustó la conexión con el directorio corporativo (Entra ID). "
            f"Grupo autorizado: {despues['grupo_nombre'] or despues['grupo_id'] or '—'}. "
            f"Sincronización: {'activa' if despues['habilitado'] else 'inactiva'}. "
            f"Ingreso con Microsoft: {'activo' if despues['sso'] else 'inactivo'}."
        ),
        antes=_sin_secreto(antes), despues=_sin_secreto(despues), confirmar=False,
    )
    db.commit()
    return despues


def _sin_secreto(cfg: dict) -> dict:
    """Copia apta para la pista de auditoría: el secreto no se escribe en ningún registro."""
    limpia = dict(cfg)
    limpia.pop("client_secret", None)
    return limpia


def estado(db: Session) -> dict:
    """Qué falta para que la conexión funcione. Es lo que pinta el semáforo de la pantalla."""
    cfg = configuracion(db)
    faltan: list[str] = []
    if not cfg["tenant_id"]:
        faltan.append("El identificador del inquilino (Directory / tenant ID).")
    if not cfg["client_id"]:
        faltan.append("El identificador de la aplicación (Application / client ID).")
    if not cfg["client_secret"]:
        faltan.append(
            "El secreto de la aplicación, en ENTRA_CLIENT_SECRET dentro del archivo .env."
        )
    if not cfg["grupo_id"]:
        faltan.append("El grupo de Entra ID cuyos miembros tendrán cuenta.")

    ultima = _leer(db, "entra_ultima_sincronizacion")
    try:
        resumen = json.loads(ultima) if ultima else None
    except json.JSONDecodeError:
        resumen = None

    cuentas = db.execute(
        select(func.count(Usuario.id)).where(Usuario.origen == "entra")
    ).scalar_one()
    activas = db.execute(
        select(func.count(Usuario.id)).where(Usuario.origen == "entra", Usuario.activo == True)
    ).scalar_one()
    locales = db.execute(
        select(func.count(Usuario.id)).where(Usuario.origen != "entra")
    ).scalar_one()

    # Cuentas creadas y activas que todavía no tienen ningún perfil. Es el pendiente que deja
    # este diseño: la cuenta existe, la persona puede entrar, y no ve nada hasta que alguien
    # le asigne un rol. Se cuenta acá para que la pantalla lo ponga delante en lugar de que
    # aparezca como una llamada al área de sistemas.
    sin_perfil = [
        u for u in db.execute(
            select(Usuario).where(Usuario.activo == True)
        ).scalars().unique().all()
        if not u.roles
    ]

    return {
        "configuracion": _sin_secreto(cfg),
        "secreto_presente": bool(cfg["client_secret"]),
        "listo": not faltan,
        "faltan": faltan,
        "permisos_requeridos": list(graph.PERMISOS_REQUERIDOS),
        "ultima_sincronizacion": resumen,
        "cuentas_del_directorio": cuentas,
        "cuentas_del_directorio_activas": activas,
        "cuentas_locales": locales,
        "cuentas_sin_perfil": [
            {
                "id": u.id, "usuario": u.usuario, "nombre": u.nombre,
                "origen": u.origen, "correo": u.correo,
            }
            for u in sin_perfil
        ],
    }


def _exigir_listo(db: Session) -> dict:
    info = estado(db)
    if not info["listo"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "La conexión con el directorio corporativo está incompleta.",
                "detalles": info["faltan"],
            },
        )
    return configuracion(db)


# ─────────────────────────────────────────────────────────────────────────────
# Correspondencia entre una persona del directorio y una cuenta del sistema
# ─────────────────────────────────────────────────────────────────────────────


def nombre_de_usuario(persona: dict) -> str:
    """
    El nombre de usuario que le tocaría a esta persona.

    Se toma la parte del UPN anterior a la arroba: «ana.torres@b89.io» → «ana.torres».
    Es lo que la persona ya reconoce como su usuario corporativo, y coincide con lo que
    escribiría por costumbre.
    """
    upn = (persona.get("userPrincipalName") or persona.get("mail") or "").strip().lower()
    base = upn.split("@")[0] if upn else ""
    base = _LIMPIEZA.sub("", base)
    if not base:
        # Sin UPN utilizable, se cae al identificador del objeto. Es feo pero unívoco, y
        # deja la cuenta creada para que un administrador la renombre.
        base = "entra-" + (persona.get("id") or secrets.token_hex(4))[:12]
    return base[:60]


def _por_oid(db: Session, oid: str) -> Usuario | None:
    return db.execute(
        select(Usuario).where(Usuario.entra_oid == oid)
    ).scalars().first()


def _por_nombre(db: Session, nombre: str) -> Usuario | None:
    return db.execute(
        select(Usuario).where(func.lower(Usuario.usuario) == nombre.lower())
    ).scalars().first()


# Resultados de comparar una cuenta local con una identidad del directorio.
ES_LA_MISMA_PERSONA = "misma"
ES_OTRA_PERSONA = "otra"
NO_SE_PUEDE_TOCAR = "protegida"


def equivalencia(local: Usuario, upn: str, correo: str | None) -> tuple[str, str]:
    """
    Decide si una cuenta local y una identidad de Entra son la misma persona.

    ## Por qué esto existe

    El flujo natural de una puesta en marcha es: el administrador crea las cuentas a mano para
    poder repartir riesgos, controles y planes **antes** de que nadie haya entrado. Cuando esas
    personas entran después con su cuenta corporativa, el sistema tiene que reconocerlas.

    La primera versión trataba toda coincidencia de nombre como conflicto y exigía vincular a
    mano. Era prudente y era inservible: dejaba a la entidad eligiendo entre no asignar trabajo
    hasta que todos hubieran entrado, o crear las cuentas y que nadie pudiera entrar.

    ## El criterio

    El **correo** es la señal fuerte. Dos cuentas con el mismo correo son la misma persona: el
    correo lo administra la entidad y no se repite. Coincidir solo de nombre es débil —dos
    personas distintas pueden llamarse igual— pero si la cuenta local no tiene correo, no hay
    con qué contradecir la coincidencia, y el caso de un homónimo creado a mano en la misma
    entidad es lo bastante raro como para preferir que la gente pueda entrar.

    Lo que **no** se vincula nunca es una cuenta local con un correo DISTINTO: ahí la
    coincidencia de nombre sí es probable que sea casualidad, y apropiarse de esa cuenta le
    daría a alguien el historial y las asignaciones de otra persona.
    """
    if local.entra_oid:
        return ES_OTRA_PERSONA, (
            f"«{local.usuario}» ya está vinculada a otra identidad de Entra ID."
        )

    if local.usuario.lower() == settings.ADMIN_USUARIO.lower():
        return NO_SE_PUEDE_TOCAR, (
            f"«{local.usuario}» es la cuenta de administración de respaldo y no se vincula al "
            "directorio: tiene que poder entrar aunque Azure no responda."
        )

    suyo = (local.correo or "").strip().lower()
    ajeno = (correo or upn or "").strip().lower()

    if suyo and ajeno and suyo == ajeno:
        return ES_LA_MISMA_PERSONA, (
            f"Coincide el correo ({local.correo}), así que es la misma persona."
        )

    if not suyo:
        # Una cuenta sin correo PERO con roles es privilegiada: adoptarla por solo coincidir el
        # nombre de usuario permitiría a un miembro del grupo de Entra con ese UPN heredar sus
        # permisos, su historial y sus asignaciones (CWE-305). Para esas se exige vinculación
        # manual; la adopción automática por nombre queda solo para cuentas sin correo y sin
        # roles (altas aún sin permisos, que es el caso que la adopción automática busca cubrir).
        if local.roles:
            return ES_OTRA_PERSONA, (
                f"La cuenta local «{local.usuario}» tiene permisos asignados y no tiene correo "
                "con que confirmar la identidad. Por seguridad no se vincula sola: revísala y "
                "vincúlala a mano si de verdad corresponde a esta persona."
            )
        return ES_LA_MISMA_PERSONA, (
            f"La cuenta local «{local.usuario}» no tiene correo registrado y el nombre de "
            "usuario coincide. Se toma como la misma persona."
        )

    return ES_OTRA_PERSONA, (
        f"«{local.usuario}» tiene registrado el correo {local.correo}, distinto de {ajeno}. "
        "Coincide el nombre de usuario pero parece otra persona: revísalo y vincula a mano si "
        "corresponde."
    )


def _queda_otro_administrador(db: Session, excepto_id: int) -> bool:
    """Si al desactivar esta cuenta seguiría habiendo alguien capaz de administrar el sistema."""
    total = db.execute(
        select(func.count(Usuario.id.distinct()))
        .select_from(Usuario)
        .join(Usuario.roles)
        .where(
            Usuario.activo == True,
            Usuario.id != excepto_id,
            Rol.permisos.contains("usuario:administrar"),
        )
    ).scalar_one()
    return bool(total)


def _plan_para(db: Session, persona: dict, cfg: dict) -> dict:
    """
    Qué habría que hacer con esta persona del directorio. No escribe nada.

    Devolver un plan antes de tocar la base es lo que permite que la pantalla muestre
    exactamente lo que va a pasar, y que quien sincroniza lo apruebe con conocimiento. Una
    sincronización que solo se puede ver después de ejecutada no es revisable.
    """
    oid = (persona.get("id") or "").strip()
    nombre_cuenta = nombre_de_usuario(persona)
    habilitada_en_azure = persona.get("accountEnabled", True) is not False

    fila = {
        "oid": oid,
        "usuario": nombre_cuenta,
        "nombre": (persona.get("displayName") or nombre_cuenta).strip()[:160],
        "correo": (persona.get("mail") or persona.get("userPrincipalName") or "")[:160] or None,
        "cargo": (persona.get("jobTitle") or "")[:160] or None,
        "upn": (persona.get("userPrincipalName") or "")[:160] or None,
        "area_directorio": (persona.get("department") or "")[:160] or None,
        "habilitada_en_azure": habilitada_en_azure,
    }

    existente = _por_oid(db, oid) if oid else None

    if existente is not None:
        fila["usuario"] = existente.usuario
        fila["usuario_id"] = existente.id
        if not habilitada_en_azure and existente.activo:
            fila["accion"] = "desactivacion"
            fila["motivo"] = "La cuenta está deshabilitada en Entra ID."
        elif habilitada_en_azure and not existente.activo:
            fila["accion"] = "reactivacion"
            fila["motivo"] = "Vuelve a estar habilitada en Entra ID y sigue en el grupo."
        elif cfg["actualizar_datos"] and _hay_cambios(existente, fila):
            fila["accion"] = "actualizacion"
            fila["motivo"] = "Cambiaron sus datos en el directorio."
        else:
            fila["accion"] = "sin_cambios"
        return fila

    # No hay cuenta atada a este identificador. ¿Está el nombre libre?
    homonimo = _por_nombre(db, nombre_cuenta)
    if homonimo is not None:
        fila["usuario_id"] = homonimo.id
        veredicto, motivo = equivalencia(homonimo, fila["upn"] or "", fila["correo"])
        if veredicto == ES_LA_MISMA_PERSONA:
            # La cuenta ya existe porque alguien la creó para poder asignarle trabajo. No es un
            # conflicto: es exactamente lo que se quería. Se adopta conservando su historial.
            fila["accion"] = "vinculacion"
            fila["motivo"] = motivo + " Se vinculará conservando sus perfiles y asignaciones."
        else:
            fila["accion"] = "conflicto"
            fila["motivo"] = motivo
        return fila

    fila["accion"] = "alta" if habilitada_en_azure else "omitida"
    if not habilitada_en_azure:
        fila["motivo"] = "Está en el grupo pero su cuenta está deshabilitada en Entra ID."
    return fila


def _hay_cambios(usuario: Usuario, fila: dict) -> bool:
    return (
        usuario.nombre != fila["nombre"]
        or (usuario.correo or None) != fila["correo"]
        or (usuario.cargo or None) != fila["cargo"]
        or (usuario.entra_upn or None) != fila["upn"]
    )


def _bajas(db: Session, oids_del_grupo: set[str]) -> list[dict]:
    """
    Cuentas del directorio que siguen activas acá pero ya no están en el grupo.

    La consulta filtra por `origen == 'entra'`: una cuenta local jamás aparece en esta lista,
    y esa es la razón por la que el administrador del sistema no puede perder el acceso por
    algo que pase en Azure.
    """
    candidatas = db.execute(
        select(Usuario).where(Usuario.origen == "entra", Usuario.activo == True)
    ).scalars().unique().all()

    salidas: list[dict] = []
    for usuario in candidatas:
        if usuario.entra_oid and usuario.entra_oid in oids_del_grupo:
            continue
        fila = {
            "usuario_id": usuario.id,
            "usuario": usuario.usuario,
            "nombre": usuario.nombre,
            "oid": usuario.entra_oid,
            "accion": "baja",
            "motivo": "Ya no pertenece al grupo autorizado.",
        }
        if usuario.puede("usuario:administrar") and not _queda_otro_administrador(db, usuario.id):
            fila["accion"] = "baja_bloqueada"
            fila["motivo"] = (
                "Es la última cuenta activa capaz de administrar el sistema. No se desactiva: "
                "hacerlo dejaría el sistema sin nadie que pudiera entrar a arreglarlo. "
                "Asigna la administración a otra cuenta y vuelve a sincronizar."
            )
        salidas.append(fila)
    return salidas


# ─────────────────────────────────────────────────────────────────────────────
# Vista previa y sincronización
# ─────────────────────────────────────────────────────────────────────────────


def vista_previa(db: Session) -> dict:
    """Lo que haría una sincronización, sin hacerlo."""
    cfg = _exigir_listo(db)
    personas = graph.miembros_del_grupo(cfg, cfg["grupo_id"])

    filas = [_plan_para(db, p, cfg) for p in personas]
    oids = {(p.get("id") or "").strip() for p in personas if p.get("id")}
    salidas = _bajas(db, oids)

    conteo: dict[str, int] = {}
    for fila in filas + salidas:
        conteo[fila["accion"]] = conteo.get(fila["accion"], 0) + 1

    return {
        "grupo": {"id": cfg["grupo_id"], "nombre": cfg["grupo_nombre"]},
        "miembros_en_el_grupo": len(personas),
        "al_salir": cfg["al_salir"],
        "resumen": conteo,
        "cambios": filas,
        "salidas": salidas,
    }


def sincronizar(db: Session, autor: Usuario | None = None, origen_ip: str | None = None) -> dict:
    """
    Aplica el plan: da de alta, actualiza, reactiva y —si así se configuró— da de baja.

    `autor` puede venir vacío cuando la ejecuta el vigilante periódico y no una persona.
    """
    cfg = _exigir_listo(db)
    personas = graph.miembros_del_grupo(cfg, cfg["grupo_id"])

    altas: list[str] = []
    vinculadas: list[str] = []
    actualizadas: list[str] = []
    reactivadas: list[str] = []
    desactivadas: list[str] = []
    conflictos: list[dict] = []
    omitidas: list[dict] = []

    for persona in personas:
        fila = _plan_para(db, persona, cfg)
        accion = fila["accion"]

        if accion == "conflicto":
            conflictos.append(fila)
            continue

        if accion == "vinculacion":
            local = db.get(Usuario, fila["usuario_id"])
            if local is not None:
                _adoptar(
                    db, local, fila["oid"], fila["upn"] or "",
                    {"name": fila["nombre"], "email": fila["correo"]}, fila["motivo"],
                )
                vinculadas.append(local.usuario)
            continue
        if accion == "omitida":
            omitidas.append(fila)
            continue
        if accion == "sin_cambios":
            usuario = _por_oid(db, fila["oid"])
            if usuario is not None:
                usuario.sincronizado_en = ahora()
                db.add(usuario)
            continue

        if accion == "alta":
            usuario = Usuario(
                usuario=fila["usuario"],
                nombre=fila["nombre"],
                correo=fila["correo"],
                cargo=fila["cargo"],
                area_id=cfg["area_id"],
                # Sin contraseña en este sistema: la credencial vive en Microsoft. El valor no
                # tiene forma de hash, así que ningún ingreso por contraseña puede validarlo.
                clave_hash=SIN_CLAVE_LOCAL,
                # No se le pide cambiar una contraseña que no tiene. Si esto quedara en cierto,
                # la cuenta entraría por Microsoft y el sistema le cerraría todas las pantallas
                # pidiéndole que cambie algo que no existe.
                debe_cambiar_clave=False,
                activo=True,
                origen="entra",
                entra_oid=fila["oid"],
                entra_upn=fila["upn"],
                sincronizado_en=ahora(),
                # ── Sin perfil, a propósito ──────────────────────────────────
                #
                # La cuenta nace sin ningún rol. Estar en un grupo de Azure prueba que la
                # persona trabaja en la entidad; no dice qué puede hacer dentro de la matriz
                # de riesgos, y esas son dos decisiones distintas que toman dos personas
                # distintas. Con un perfil por defecto, quien administra el directorio
                # otorgaría accesos al SGR sin saberlo y sin que quedara constancia de una
                # decisión: el asiento diría «sincronización», no «se le dio acceso a».
                #
                # El costo es que hay un paso manual y la persona no ve nada hasta que se lo
                # den. La pantalla de administración lo pone delante, y quien entra sin perfil
                # recibe una explicación en lugar de un sistema vacío.
                roles=[],
            )
            db.add(usuario)
            db.flush()
            altas.append(usuario.usuario)
            continue

        usuario = _por_oid(db, fila["oid"])
        if usuario is None:
            continue

        if accion == "desactivacion":
            _desactivar(db, usuario, "Su cuenta figura deshabilitada en Entra ID.")
            desactivadas.append(usuario.usuario)
        elif accion == "reactivacion":
            usuario.activo = True
            usuario.intentos_fallidos = 0
            usuario.bloqueado_hasta = None
            usuario.sincronizado_en = ahora()
            db.add(usuario)
            reactivadas.append(usuario.usuario)
        elif accion == "actualizacion":
            usuario.nombre = fila["nombre"]
            usuario.correo = fila["correo"]
            usuario.cargo = fila["cargo"]
            usuario.entra_upn = fila["upn"]
            usuario.sincronizado_en = ahora()
            db.add(usuario)
            actualizadas.append(usuario.usuario)

    # ── Salidas del grupo ────────────────────────────────────────────────────
    oids = {(p.get("id") or "").strip() for p in personas if p.get("id")}
    bloqueadas: list[dict] = []
    for fila in _bajas(db, oids):
        if fila["accion"] == "baja_bloqueada":
            bloqueadas.append(fila)
            continue
        if cfg["al_salir"] != "desactivar":
            continue
        usuario = db.get(Usuario, fila["usuario_id"])
        if usuario is None:
            continue
        _desactivar(db, usuario, "Dejó de pertenecer al grupo autorizado en Entra ID.")
        desactivadas.append(usuario.usuario)

    resumen = {
        "momento": ahora().isoformat(timespec="seconds"),
        "grupo": cfg["grupo_nombre"] or cfg["grupo_id"],
        "miembros_en_el_grupo": len(personas),
        "altas": altas,
        "vinculadas": vinculadas,
        "actualizadas": actualizadas,
        "reactivadas": reactivadas,
        "desactivadas": desactivadas,
        "conflictos": conflictos,
        "omitidas": omitidas,
        "sin_perfil": altas,
        "bajas_bloqueadas": bloqueadas,
        "ejecutada_por": autor.usuario if autor else "vigilante automático",
    }

    _escribir(db, "entra_ultima_sincronizacion", json.dumps(resumen, ensure_ascii=False))

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="usuario",
        descripcion=(
            "Sincronización con el directorio corporativo. Grupo "
            f"«{cfg['grupo_nombre'] or cfg['grupo_id']}»: {len(personas)} miembro(s). "
            f"Altas: {len(altas)}. Cuentas existentes vinculadas: {len(vinculadas)}. "
            f"Actualizaciones: {len(actualizadas)}. "
            f"Reactivaciones: {len(reactivadas)}. Desactivaciones: {len(desactivadas)}. "
            f"Conflictos sin aplicar: {len(conflictos)}. Las cuentas nuevas quedan sin perfil "
            "hasta que un administrador se lo asigne."
        ),
        despues=resumen, origen_ip=origen_ip, confirmar=False,
    )
    db.commit()

    log.info(
        "Directorio sincronizado: %s alta(s), %s actualización(es), %s baja(s), %s conflicto(s).",
        len(altas), len(actualizadas), len(desactivadas), len(conflictos),
    )
    return resumen


def _desactivar(db: Session, usuario: Usuario, motivo: str) -> None:
    """
    Desactiva una cuenta del directorio y cierra sus sesiones abiertas.

    Cerrar las sesiones es la mitad del trabajo. Sin eso, quien salió del grupo esta mañana
    seguiría dentro del sistema hasta que su sesión venciera por su cuenta, con la cuenta ya
    marcada como inactiva en la tabla: el control se vería aplicado y no lo estaría.
    """
    if usuario.origen != "entra":
        # Barrera redundante a propósito. Las consultas de arriba ya filtran por origen; esta
        # está para que ningún cambio futuro pueda saltarse la garantía por descuido.
        log.warning(
            "Se intentó desactivar la cuenta local «%s» desde el directorio. Se omitió.",
            usuario.usuario,
        )
        return

    from app.modules.auth import service as auth_svc

    usuario.activo = False
    usuario.sincronizado_en = ahora()
    db.add(usuario)
    db.flush()
    auth_svc.revocar_sesiones(db, usuario.id)
    log.info("Cuenta «%s» desactivada por el directorio: %s", usuario.usuario, motivo)


# ─────────────────────────────────────────────────────────────────────────────
# Ingreso por SSO
# ─────────────────────────────────────────────────────────────────────────────


class Pendientes:
    """
    Los ingresos con Microsoft que están a medio camino.

    Entre que el navegador se va a Microsoft y vuelve con el código hay un estado que hay que
    conservar: el `state` que ata la vuelta con la ida —sin él, cualquiera podría hacer que un
    navegador ajeno complete un ingreso—, el `nonce` que ata el testigo con esta petición
    concreta, y el verificador de PKCE.

    Vive en memoria y dura tres minutos, por la misma razón que los pendientes del segundo
    factor: no necesita sobrevivir a un reinicio, y dejar constancia en la base de ingresos a
    medio validar no aporta nada y sí conserva algo que no conviene conservar.
    """

    VIDA_SEGUNDOS = 300

    def __init__(self) -> None:
        self._datos: dict[str, tuple[dict, float]] = {}
        self._candado = threading.Lock()

    def abrir(self, contenido: dict) -> str:
        estado_ = secrets.token_urlsafe(32)
        with self._candado:
            self._purgar()
            self._datos[estado_] = (contenido, time.monotonic() + self.VIDA_SEGUNDOS)
        return estado_

    def consumir(self, estado_: str) -> dict | None:
        """Devuelve el contenido y lo borra: un `state` sirve para un solo ingreso."""
        with self._candado:
            self._purgar()
            registro = self._datos.pop(estado_ or "", None)
        return registro[0] if registro else None

    def _purgar(self) -> None:
        ahora_mono = time.monotonic()
        for clave in [k for k, (_, v) in self._datos.items() if v <= ahora_mono]:
            del self._datos[clave]


PENDIENTES = Pendientes()


def validar_reclamos(cfg: dict, reclamos: dict, nonce: str) -> None:
    """
    Las cuatro comprobaciones que hacen que un id_token legítimo sirva SOLO acá.

    Sin ellas, un testigo emitido para otra aplicación —o para otro inquilino— tendría una
    firma perfectamente válida y podría presentarse en este sistema.
    """
    emisor = str(reclamos.get("iss") or "")
    if cfg["tenant_id"] not in emisor:
        raise ErrorDirectorio(
            "El testigo de identidad no lo emitió el inquilino configurado.",
            ["Alguien intentó entrar con una cuenta de otro inquilino de Microsoft."],
        )

    destinatario = reclamos.get("aud")
    destinatarios = destinatario if isinstance(destinatario, list) else [destinatario]
    if cfg["client_id"] not in [str(d) for d in destinatarios]:
        raise ErrorDirectorio(
            "El testigo de identidad estaba dirigido a otra aplicación.",
            ["No se admite un testigo emitido para una aplicación distinta de esta."],
        )

    if str(reclamos.get("nonce") or "") != nonce:
        raise ErrorDirectorio(
            "El testigo de identidad no corresponde a este intento de ingreso.",
            ["Vuelve a pulsar «Entrar con Microsoft» y no reutilices una pestaña anterior."],
        )

    vence = reclamos.get("exp")
    try:
        if vence is not None and float(vence) < time.time() - 120:
            raise ErrorDirectorio(
                "El testigo de identidad ya venció.",
                ["Vuelve a intentar el ingreso.",
                 "Si se repite, revisa que la hora del servidor esté sincronizada."],
            )
    except (TypeError, ValueError):
        pass


def _adoptar(
    db: Session, local: Usuario, oid: str, upn: str, reclamos: dict, motivo: str
) -> Usuario:
    """
    Convierte una cuenta local en la cuenta de esta persona del directorio.

    Conserva TODO lo que ya tenía: sus riesgos, sus planes, sus perfiles, su historial. Es el
    sentido de haberla creado antes. Lo único que pierde es la contraseña local, y no es un
    efecto colateral: mientras la conserve, sacarla del grupo en Azure no le cerraría el
    acceso, y el control de acceso dejaría de estar donde la entidad cree que está.
    """
    antes = auditoria.instantanea(local)
    local.origen = "entra"
    local.entra_oid = oid
    local.entra_upn = upn or None
    local.clave_hash = SIN_CLAVE_LOCAL
    local.debe_cambiar_clave = False
    if not local.correo:
        local.correo = (str(reclamos.get("email") or upn) or None)
    nombre_nuevo = str(reclamos.get("name") or "").strip()[:160]
    if nombre_nuevo:
        local.nombre = nombre_nuevo
    local.sincronizado_en = ahora()
    db.add(local)
    db.flush()

    auditoria.registrar(
        db, usuario=local, accion="editar", entidad="usuario", entidad_id=local.id,
        descripcion=(
            f"La cuenta «{local.usuario}», creada en el sistema, se vinculó automáticamente a "
            f"la identidad corporativa {upn} al entrar esta persona por primera vez con "
            f"Microsoft. {motivo} Conserva sus perfiles, asignaciones e historial; su "
            "contraseña local queda anulada."
        ),
        antes=antes, despues=auditoria.instantanea(local), confirmar=False,
    )
    db.commit()
    db.refresh(local)
    log.info("Cuenta local «%s» adoptada por el directorio (%s).", local.usuario, upn)
    return local


def resolver_usuario(db: Session, cfg: dict, reclamos: dict) -> Usuario:
    """
    De una identidad de Entra ya validada, la cuenta del sistema con la que se abre sesión.

    Es el punto donde se decide quién entra, y por eso concentra los cuatro rechazos:
    no estar en el grupo, no tener cuenta cuando el alta automática está apagada, tener la
    cuenta desactivada, y toparse con un nombre ya ocupado por una cuenta local.
    """
    # ── Solo «oid». Nunca «sub» ──────────────────────────────────────────────
    #
    # Los dos parecen intercambiables y no lo son. `oid` es el identificador del objeto en el
    # directorio: el mismo número que devuelve Graph y con el que se comprueba la pertenencia
    # al grupo. `sub` es un seudónimo que Entra calcula POR APLICACIÓN y por persona: sirve
    # para reconocer a alguien que vuelve, y no corresponde a ningún objeto consultable.
    #
    # Antes acá había un `or reclamos.get("sub")` como red de seguridad. No era una red: si
    # `oid` faltaba, el sistema seguía adelante con un identificador que Graph no reconoce, la
    # comprobación de pertenencia daba negativo para TODO el mundo, y el mensaje resultante
    # decía «no estás en el grupo autorizado» a personas que sí lo estaban. Un respaldo que
    # convierte un fallo ruidoso en uno silencioso y engañoso es peor que no tener respaldo.
    oid = str(reclamos.get("oid") or "").strip()
    upn = str(reclamos.get("preferred_username") or reclamos.get("upn") or "").strip().lower()

    if not oid:
        raise ErrorDirectorio(
            "Microsoft no indicó el identificador de directorio de la cuenta.",
            [
                "El testigo llegó sin el reclamo «oid», que es el que ata esta identidad con "
                "el objeto del directorio.",
                "Suele pasar cuando se entra con una cuenta personal de Microsoft en lugar de "
                "una cuenta de la entidad, o cuando la aplicación está registrada para "
                "«cuentas de cualquier directorio organizativo y cuentas personales».",
                "En el portal, la aplicación debe estar registrada para «Solo cuentas de este "
                "directorio organizativo».",
            ],
        )

    # La pertenencia al grupo se comprueba SIEMPRE, en cada ingreso y contra Graph. Es lo que
    # convierte el grupo en un control de acceso vivo y no en una lista de altas: sacar a
    # alguien del grupo en Azure le cierra la puerta en el siguiente intento.
    if not graph.pertenece_al_grupo(cfg, oid, cfg["grupo_id"]):
        raise ErrorDirectorio(
            "Tu cuenta corporativa no está en el grupo autorizado para este sistema.",
            [
                "El acceso está limitado a los miembros de un grupo concreto de la entidad, "
                "no a todo el directorio.",
                "Si necesitas entrar, pide que te incorporen a ese grupo.",
            ],
        )

    usuario = _por_oid(db, oid)

    if usuario is None:
        # ¿Hay una cuenta creada a mano esperando a esta persona? Es el caso normal en una
        # puesta en marcha: el administrador las crea antes para poder repartir el trabajo.
        homonimo = _por_nombre(db, nombre_de_usuario({"userPrincipalName": upn}))
        if homonimo is not None:
            veredicto, motivo = equivalencia(
                homonimo, upn, str(reclamos.get("email") or "").strip().lower()
            )
            if veredicto == ES_LA_MISMA_PERSONA:
                return _adoptar(db, homonimo, oid, upn, reclamos, motivo)
            raise ErrorDirectorio(
                "Tu cuenta corporativa no está vinculada, y el nombre de usuario ya está "
                "ocupado en el sistema.",
                [motivo, "Un administrador puede resolverlo desde Administración → "
                         "Directorio corporativo."],
            )
        if not cfg["alta_en_ingreso"]:
            raise ErrorDirectorio(
                "Tu cuenta corporativa todavía no tiene acceso a este sistema.",
                [
                    "Estás en el grupo, pero la creación automática de cuentas está apagada.",
                    "Pide a un administrador que sincronice el directorio.",
                ],
            )

        usuario = Usuario(
            usuario=nombre_de_usuario({"userPrincipalName": upn}),
            nombre=str(reclamos.get("name") or upn or "Cuenta corporativa")[:160],
            correo=(str(reclamos.get("email") or upn) or None)[:160] or None,
            area_id=cfg["area_id"],
            clave_hash=SIN_CLAVE_LOCAL,
            debe_cambiar_clave=False,
            activo=True,
            origen="entra",
            entra_oid=oid,
            entra_upn=upn or None,
            sincronizado_en=ahora(),
            # Sin perfil: la cuenta existe para que un administrador le asigne uno. Ver el
            # comentario extenso en `sincronizar`.
            roles=[],
        )
        db.add(usuario)
        db.flush()
        auditoria.registrar(
            db, usuario=usuario, accion="crear", entidad="usuario", entidad_id=usuario.id,
            descripcion=(
                f"Alta automática de «{usuario.usuario}» al entrar con su cuenta corporativa. "
                "Se comprobó su pertenencia al grupo autorizado. La cuenta queda SIN PERFIL: "
                "no ve ninguna pantalla hasta que un administrador le asigne uno."
            ),
            confirmar=False,
        )
        db.commit()
        db.refresh(usuario)
        return usuario

    if not usuario.activo:
        raise ErrorDirectorio(
            "Tu cuenta en el sistema está desactivada.",
            ["Estás en el grupo de Azure, pero un administrador desactivó esta cuenta acá."],
        )

    # Los datos se refrescan en cada ingreso: es gratis y evita que el sistema muestre el
    # nombre o el cargo que la persona tenía hace seis meses.
    if cfg["actualizar_datos"]:
        nombre_nuevo = str(reclamos.get("name") or "").strip()[:160]
        if nombre_nuevo and nombre_nuevo != usuario.nombre:
            usuario.nombre = nombre_nuevo
        if upn and upn != (usuario.entra_upn or ""):
            usuario.entra_upn = upn
    usuario.sincronizado_en = ahora()
    db.add(usuario)
    db.commit()
    return usuario


# ─────────────────────────────────────────────────────────────────────────────
# Vínculo manual, para resolver los conflictos
# ─────────────────────────────────────────────────────────────────────────────


def vincular(db: Session, usuario_id: int, oid: str, autor: Usuario) -> Usuario:
    """
    Ata una cuenta existente a una identidad de Entra ID.

    Es la salida para el caso más común de una puesta en marcha: la entidad ya tenía cuentas
    creadas a mano con los mismos nombres que el directorio. En vez de duplicarlas, se vinculan.

    Convertir una cuenta local en una del directorio **le quita la contraseña local**. Es
    intencionado: dejar las dos vías abiertas sobre la misma cuenta significaría que sacar a
    la persona del grupo en Azure no le cierra el acceso, porque todavía tendría contraseña.
    """
    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el usuario indicado.")

    oid = (oid or "").strip()
    if not oid:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Falta el identificador de "
                                                                 "Entra ID.")

    ocupado = _por_oid(db, oid)
    if ocupado is not None and ocupado.id != usuario.id:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Esa identidad de Entra ID ya está vinculada a la cuenta «{ocupado.usuario}».",
        )

    # La cuenta del administrador inicial no se convierte. Es la que sostiene el acceso cuando
    # Azure no responde, y vincularla la ataría a la misma dependencia que se quiere evitar.
    if usuario.usuario.lower() == settings.ADMIN_USUARIO.lower():
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "error": f"La cuenta «{usuario.usuario}» no se puede vincular al directorio.",
                "detalles": [
                    "Es la cuenta de administración de respaldo: tiene que poder entrar "
                    "aunque Azure no responda, el secreto haya vencido o el grupo ya no exista.",
                    "Para que esa persona use su cuenta corporativa, créale una cuenta aparte "
                    "y déjale esta como respaldo.",
                ],
            },
        )

    if usuario.puede("usuario:administrar") and not _queda_otro_administrador(db, usuario.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "Es la única cuenta activa capaz de administrar el sistema.",
                "detalles": [
                    "Vincularla al directorio dejaría la administración del SGR dependiendo "
                    "de que Azure responda. Deja al menos otra cuenta administradora local "
                    "antes de hacerlo.",
                ],
            },
        )

    antes = auditoria.instantanea(usuario)
    usuario.origen = "entra"
    usuario.entra_oid = oid
    usuario.clave_hash = SIN_CLAVE_LOCAL
    usuario.debe_cambiar_clave = False
    usuario.sincronizado_en = ahora()
    db.add(usuario)
    db.flush()

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="usuario", entidad_id=usuario.id,
        descripcion=(
            f"Se vinculó la cuenta «{usuario.usuario}» al directorio corporativo. Desde ahora "
            "entra con Microsoft y su contraseña local quedó anulada."
        ),
        antes=antes, despues=auditoria.instantanea(usuario), confirmar=False,
    )
    db.commit()
    db.refresh(usuario)
    return usuario


def desvincular(db: Session, usuario_id: int, clave_nueva: str, autor: Usuario) -> Usuario:
    """
    Devuelve una cuenta del directorio a la administración local, con contraseña propia.

    Se necesita cuando alguien deja de estar en el alcance del directorio pero tiene que
    seguir entrando —un contratista, un auditor externo—, y para recuperar el acceso si la
    conexión con Azure queda inutilizable.
    """
    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el usuario indicado.")
    if usuario.origen != "entra":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Esa cuenta ya es local: no hay nada que desvincular."
        )

    from app.modules.auth import service as auth_svc

    antes = auditoria.instantanea(usuario)
    usuario.origen = "local"
    usuario.entra_oid = None
    usuario.entra_upn = None
    # La contraseña queda marcada para cambio en el primer ingreso: la que fija el
    # administrador es de tránsito, y no debería seguir siendo válida una semana después.
    auth_svc.establecer_clave(db, usuario, clave_nueva, exigir_cambio=True)
    db.add(usuario)
    db.flush()

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="usuario", entidad_id=usuario.id,
        descripcion=(
            f"Se desvinculó «{usuario.usuario}» del directorio corporativo. Pasa a entrar con "
            "una contraseña local, que debe cambiar en su primer ingreso."
        ),
        antes=antes, despues=auditoria.instantanea(usuario), confirmar=False,
    )
    db.commit()
    db.refresh(usuario)
    return usuario
