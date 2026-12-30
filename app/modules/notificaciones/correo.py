"""
Configuración del servidor de correo, editable desde la pantalla.

Por qué esto vive en la base y no solo en el archivo
───────────────────────────────────────────────────

La contraseña de un buzón se rota. Si rotarla exige entrar por SSH al servidor, editar un
archivo y reiniciar el sistema, en la práctica no se rota: se queda la misma durante años, que
es justo lo que la rotación pretendía evitar. Una medida de seguridad que nadie puede ejecutar
sin ayuda del área de sistemas termina no ejecutándose.

Así que se puede configurar desde la pantalla —solo quien administra— y la contraseña se guarda
**cifrada**, con una clave derivada de `SECRET_KEY`, que sigue viviendo en el archivo. Un
respaldo de la base, por sí solo, no entrega la contraseña del buzón. Y sin eso el riesgo no
sería teórico: con esa contraseña se manda correo *como la entidad*, que es la mitad del
trabajo de una campaña de suplantación contra sus propios empleados.

El archivo es el punto de partida, no el dueño
─────────────────────────────────────────────

Lo que está en el `.env` sirve para arrancar: una instalación nueva puede dejar todo escrito ahí
y funcionar sin que nadie entre a la pantalla. Pero **en cuanto se guarda desde la interfaz,
manda lo guardado**.

Esto es un cambio respecto de la primera versión, que hacía ganar al archivo siempre. La idea
era proteger una configuración administrada por otro equipo, y el efecto real fue el contrario:
como la instalación traía las variables escritas en el `.env`, la pantalla salía entera en modo
lectura y no se podía cambiar nada sin entrar por SSH al servidor. Una pantalla de configuración
que no configura no es una salvaguarda: es una pantalla rota.

Para las entidades donde la configuración del servidor sí la administra otro equipo con su
propio control de cambios, existe `SMTP_SOLO_ARCHIVO=true`. Es explícito y hay que pedirlo: el
comportamiento por omisión es que la pantalla pueda.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import secretos
from app.core.config import RAIZ, settings
from app.domain.models import Configuracion, Usuario
from app.modules.auditoria import service as auditoria

log = logging.getLogger("sgr.correo")

GRUPO_CONFIG = "correo"

# Campos que la pantalla administra, con su clave en la tabla y su variable de entorno.
CAMPOS = {
    "habilitado": ("correo_habilitado", "SMTP_ENABLED"),
    # «smtp» o «graph». Graph reutiliza la aplicación de Entra ID que ya está configurada
    # para el directorio: sin servidor, sin puerto y sin contraseña de buzón.
    "metodo": ("correo_metodo", "CORREO_METODO"),
    "servidor": ("correo_servidor", "SMTP_HOST"),
    "puerto": ("correo_puerto", "SMTP_PORT"),
    "usuario": ("correo_usuario", "SMTP_USER"),
    "remitente": ("correo_remitente", "SMTP_FROM"),
    "tls": ("correo_tls", "SMTP_TLS"),
}
CLAVE_CONTRASENA = "correo_contrasena"


def _fijados_en_archivo() -> set[str]:
    """
    Qué variables de SMTP quedan bloqueadas por el archivo del servidor.

    Solo devuelve algo si la entidad pidió expresamente `SMTP_SOLO_ARCHIVO=true`. Sin esa
    bandera, el archivo aporta los valores de partida y la pantalla manda: es lo que se espera
    de una pantalla de configuración, y lo contrario dejaba la instalación sin forma de cambiar
    el correo salvo editando archivos en el servidor.

    Se lee el archivo en crudo en lugar de mirar `settings`, porque `settings` no distingue
    entre «lo puso el administrador» y «es el valor por omisión».
    """
    if not settings.SMTP_SOLO_ARCHIVO:
        return set()

    presentes = {v for v in os.environ if v.startswith("SMTP_")}

    archivo = Path(RAIZ) / ".env"
    if archivo.exists():
        try:
            for linea in archivo.read_text(encoding="utf-8", errors="replace").splitlines():
                limpia = linea.strip()
                if not limpia or limpia.startswith("#"):
                    continue
                nombre = re.split(r"[=:]", limpia, maxsplit=1)[0].strip()
                if nombre.startswith("SMTP_"):
                    presentes.add(nombre)
        except OSError as exc:  # pragma: no cover
            log.warning("No se pudo leer el archivo .env: %s", exc)

    return presentes


def _leer(db: Session, clave: str) -> str:
    fila = db.execute(
        select(Configuracion).where(Configuracion.clave == clave)
    ).scalar_one_or_none()
    return fila.valor if fila is not None and fila.valor is not None else ""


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
    Los valores en uso ahora mismo, con la contraseña incluida. **Nunca sale de la capa de
    servicio**: la ruta de la API devuelve `estado()`, que no la lleva.
    """
    fijados = _fijados_en_archivo()

    def valor(campo: str) -> str:
        clave, variable = CAMPOS[campo]
        if variable in fijados:
            return str(getattr(settings, variable))
        # Lo guardado desde la pantalla gana. El archivo es el valor de partida de una
        # instalación que todavía no se ha configurado desde la interfaz.
        fila = db.execute(
            select(Configuracion).where(Configuracion.clave == clave)
        ).scalar_one_or_none()
        if fila is not None and fila.valor is not None:
            return fila.valor
        return str(getattr(settings, variable))

    contrasena = ""
    if "SMTP_PASSWORD" in fijados:
        contrasena = settings.SMTP_PASSWORD
    else:
        guardado = _leer(db, CLAVE_CONTRASENA)
        if guardado == "" and _leer(db, CLAVE_CONTRASENA + "_definida") != "1":
            # Nunca se guardó nada desde la pantalla: vale la del archivo.
            contrasena = settings.SMTP_PASSWORD
        elif guardado:
            try:
                contrasena = secretos.descifrar(guardado)
            except secretos.SecretoIlegible as exc:
                log.error("Contraseña de correo ilegible: %s", exc)
                contrasena = ""

    try:
        puerto = int(valor("puerto"))
    except (TypeError, ValueError):
        puerto = settings.SMTP_PORT

    return {
        "habilitado": _si(valor("habilitado")),
        "metodo": (valor("metodo") or "smtp").strip().lower(),
        "servidor": valor("servidor").strip(),
        "puerto": puerto,
        "usuario": valor("usuario").strip(),
        "contrasena": contrasena,
        "remitente": valor("remitente").strip(),
        "tls": _si(valor("tls")),
    }


def estado(db: Session) -> dict:
    """
    Lo que ve la pantalla. Sin la contraseña, ni siquiera enmascarada.

    Devolver «••••••» con el largo real ya dice cuántos caracteres tiene, y devolverla en claro
    para «rellenar el campo» la pondría en el historial del navegador, en la caché del
    inspector y en cualquier registro intermedio. Se dice si está configurada y de dónde sale;
    para cambiarla se escribe una nueva.
    """
    fijados = _fijados_en_archivo()
    cfg = configuracion(db)

    guardada = _leer(db, CLAVE_CONTRASENA)
    definida_en_pantalla = _leer(db, CLAVE_CONTRASENA + "_definida") == "1"
    if "SMTP_PASSWORD" in fijados:
        origen_clave = "archivo"
    elif guardada:
        origen_clave = "base"
    elif not definida_en_pantalla and settings.SMTP_PASSWORD:
        origen_clave = "archivo"
    else:
        origen_clave = None

    ilegible = False
    if origen_clave == "base":
        try:
            secretos.descifrar(guardada)
        except secretos.SecretoIlegible:
            ilegible = True

    faltan: list[str] = []
    if cfg["habilitado"]:
        if not cfg["remitente"]:
            faltan.append("El buzón desde el que se envía.")

        if cfg["metodo"] == "graph":
            # Graph no necesita servidor, puerto ni contraseña: usa la aplicación del
            # directorio. Lo que sí necesita es que esa conexión esté configurada.
            from app.modules.directorio import service as directorio

            entra = directorio.configuracion(db)
            if not (entra["tenant_id"] and entra["client_id"] and entra["client_secret"]):
                faltan.append(
                    "La conexión con Entra ID, en Administración → Directorio corporativo. "
                    "El envío por Graph usa esa misma aplicación."
                )
        else:
            if not cfg["servidor"]:
                faltan.append("El servidor de correo (SMTP_HOST).")
            if cfg["usuario"] and not cfg["contrasena"]:
                faltan.append(
                    f"La contraseña de «{cfg['usuario']}». Está configurado el usuario pero no "
                    "su contraseña."
                )

    return {
        "habilitado": cfg["habilitado"],
        "metodo": cfg["metodo"],
        "servidor": cfg["servidor"],
        "puerto": cfg["puerto"],
        "usuario": cfg["usuario"],
        "remitente": cfg["remitente"],
        "tls": cfg["tls"],
        "contrasena": {
            "configurada": bool(cfg["contrasena"]),
            "origen": origen_clave,
            "ilegible": ilegible,
        },
        # Qué campos vienen impuestos por el archivo del servidor. La pantalla los bloquea y
        # dice por qué, en lugar de dejar escribir algo que al guardar no tendría efecto.
        "fijados_en_archivo": sorted(
            campo for campo, (_, variable) in CAMPOS.items() if variable in fijados
        ),
        "contrasena_fijada_en_archivo": "SMTP_PASSWORD" in fijados,
        "cifrado_disponible": secretos.DISPONIBLE,
        "listo": cfg["habilitado"] and not faltan,
        "faltan": faltan,
    }


def guardar(db: Session, cambios: dict, autor: Usuario) -> dict:
    """Escribe la configuración. Los campos fijados en el archivo se rechazan, no se ignoran."""
    fijados = _fijados_en_archivo()
    antes = estado(db)

    if cambios.get("metodo") not in (None, "smtp", "graph"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El método de envío solo puede ser «smtp» o «graph».",
        )

    conflictos = [
        campo for campo in cambios
        if campo in CAMPOS and CAMPOS[campo][1] in fijados and cambios[campo] is not None
    ]
    if conflictos:
        variables = ", ".join(CAMPOS[c][1] for c in conflictos)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "Esos valores están fijados en el archivo del servidor.",
                "detalles": [
                    f"Están escritos en el archivo .env: {variables}.",
                    "Mientras estén ahí, el archivo manda. Quítalos del .env y reinicia el "
                    "sistema si quieres administrarlos desde esta pantalla.",
                ],
            },
        )

    if cambios.get("puerto") is not None and not (1 <= int(cambios["puerto"]) <= 65535):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "El puerto tiene que estar entre 1 y 65535."
        )

    for campo, (clave, _) in CAMPOS.items():
        if campo not in cambios or cambios[campo] is None:
            continue
        valor = cambios[campo]
        if isinstance(valor, bool):
            valor = "1" if valor else "0"
        _escribir(db, clave, str(valor).strip())

    # ── La contraseña ────────────────────────────────────────────────────────
    if "contrasena" in cambios and cambios["contrasena"] is not None:
        if "SMTP_PASSWORD" in fijados:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {
                    "error": "La contraseña está fijada en el archivo del servidor.",
                    "detalles": [
                        "Quita SMTP_PASSWORD del archivo .env y reinicia el sistema para "
                        "poder administrarla desde acá.",
                    ],
                },
            )
        nueva = str(cambios["contrasena"])
        if nueva == "":
            # Cadena vacía significa «borra la contraseña guardada». Es una acción distinta
            # de «no la toques», que se expresa no mandando el campo.
            _escribir(db, CLAVE_CONTRASENA, "")
            _escribir(db, CLAVE_CONTRASENA + "_definida", "1")
        else:
            if not secretos.DISPONIBLE:
                raise HTTPException(
                    status.HTTP_501_NOT_IMPLEMENTED,
                    {
                        "error": "No se puede guardar la contraseña cifrada en esta "
                                 "instalación.",
                        "detalles": [
                            "Falta la biblioteca «cryptography». Instálala con "
                            "«pip install cryptography» y reinicia el sistema.",
                            "Mientras tanto, escribe SMTP_PASSWORD en el archivo .env: "
                            "guardar una contraseña en claro en la base sería peor, porque "
                            "viajaría en cada respaldo.",
                        ],
                    },
                )
            _escribir(db, CLAVE_CONTRASENA, secretos.cifrar(nueva))
            _escribir(db, CLAVE_CONTRASENA + "_definida", "1")

    # La sesión no vuelca sola (autoflush=False). Sin esto, `estado()` leería la base sin lo
    # que se acaba de escribir y la respuesta describiría el estado anterior: la pantalla
    # diría «sin configurar» justo después de configurarlo.
    db.flush()
    despues = estado(db)

    # En la pista de auditoría queda QUÉ cambió y quién, nunca el valor de la contraseña. Que
    # se cambió sí se anota: es el dato que interesa en una revisión de rotación de claves.
    cambio_clave = (
        antes["contrasena"]["configurada"] != despues["contrasena"]["configurada"]
        or "contrasena" in cambios
    )
    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="configuracion",
        descripcion=(
            "Se ajustó el servidor de correo. "
            f"Servidor: {despues['servidor'] or '—'}:{despues['puerto']}. "
            f"Remitente: {despues['remitente'] or '—'}. "
            f"Autenticación: {despues['usuario'] or 'sin usuario'}. "
            f"Envío: {'habilitado' if despues['habilitado'] else 'deshabilitado'}."
            + (" Se cambió la contraseña del buzón." if cambio_clave else "")
        ),
        antes=_sin_secreto(antes), despues=_sin_secreto(despues), confirmar=False,
    )
    db.commit()
    return despues


def _sin_secreto(estado_: dict) -> dict:
    """Copia apta para la auditoría: se conserva si había contraseña, nunca cuál era."""
    limpia = dict(estado_)
    clave = dict(limpia.get("contrasena") or {})
    clave.pop("valor", None)
    limpia["contrasena"] = clave
    return limpia
