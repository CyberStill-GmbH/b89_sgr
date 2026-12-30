"""Rutas de notificaciones y reglas de vigilancia (/api/notificaciones)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.core import scheduler
from app.core.database import ahora
from app.core.deps import DbSession, UsuarioActual, requiere
from app.domain.models import Notificacion, ReglaNotificacion, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.notificaciones import (
    correo as correo_cfg, plantillas, service as svc,
)

router = APIRouter(prefix="/api/notificaciones", tags=["Notificaciones"])


# ═════════════════════════════════════════════════════════════════════════════
# Esquemas
# ═════════════════════════════════════════════════════════════════════════════


class NotificacionSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    titulo: str
    mensaje: str
    criticidad: str
    entidad: str | None = None
    entidad_id: int | None = None
    regla_codigo: str | None = None
    leida: bool
    fecha_lectura: datetime | None = None
    enviada_correo: bool
    error_envio: str | None = None
    creado_en: datetime


class ReglaSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    nombre: str
    descripcion: str | None = None
    disparador: str
    dias_antelacion: int
    destinatarios: list[str] = []
    notificar_responsable: bool
    canal: str
    activa: bool
    # La lista necesita saber si el texto es el de fábrica o uno redactado por la entidad.
    asunto_plantilla: str | None = None
    cuerpo_plantilla: str | None = None
    ultima_ejecucion: datetime | None = None


class ReglaActualizar(BaseModel):
    asunto_plantilla: str | None = Field(default=None, max_length=255)
    cuerpo_plantilla: str | None = None
    model_config = ConfigDict(extra="forbid")

    nombre: str | None = None
    descripcion: str | None = None
    dias_antelacion: int | None = Field(default=None, ge=0, le=365)
    destinatarios: list[str] | None = None
    notificar_responsable: bool | None = None
    activa: bool | None = None


class AvisoManual(BaseModel):
    titulo: str = Field(min_length=5, max_length=255)
    mensaje: str = Field(min_length=10)
    criticidad: str = Field(default="Informativa")
    usuario_id: int | None = Field(default=None, description="Destinatario; si se omite, general")


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ═════════════════════════════════════════════════════════════════════════════
# Bandeja
# ═════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=list[NotificacionSalida], summary="Consultar la bandeja de avisos")
def listar(
    db: DbSession,
    usuario: UsuarioActual,
    solo_no_leidas: bool = False,
    criticidad: str | None = Query(None, description="Informativa, Advertencia o Crítica"),
    entidad: str | None = None,
    limite: int = Query(100, ge=1, le=1000),
) -> Any:
    """
    Avisos dirigidos al usuario en sesión, más los generales.

    Un aviso sin destinatario específico es visible para todos: los vencimientos del
    sistema interesan a cualquiera que entre a gestionar riesgos.
    """
    consulta = select(Notificacion).where(
        (Notificacion.usuario_id == usuario.id) | (Notificacion.usuario_id.is_(None))
    )
    if solo_no_leidas:
        consulta = consulta.where(Notificacion.leida == False)
    if criticidad:
        consulta = consulta.where(Notificacion.criticidad == criticidad)
    if entidad:
        consulta = consulta.where(Notificacion.entidad == entidad)
    return db.execute(
        consulta.order_by(Notificacion.creado_en.desc()).limit(limite)
    ).scalars().all()


@router.get("/contador", summary="Cantidad de avisos sin leer")
def contador(db: DbSession, usuario: UsuarioActual) -> dict:
    """Para el indicador de la campana en la interfaz."""
    base = (Notificacion.usuario_id == usuario.id) | (Notificacion.usuario_id.is_(None))
    total = db.execute(
        select(func.count(Notificacion.id)).where(base, Notificacion.leida == False)
    ).scalar_one()

    por_criticidad = {
        clave: valor
        for clave, valor in db.execute(
            select(Notificacion.criticidad, func.count(Notificacion.id))
            .where(base, Notificacion.leida == False)
            .group_by(Notificacion.criticidad)
        ).all()
    }
    return {"sin_leer": total, "por_criticidad": por_criticidad}


@router.post("/{notificacion_id}/leer", summary="Marcar un aviso como leído")
def marcar_leida(notificacion_id: int, db: DbSession, usuario: UsuarioActual) -> dict:
    notificacion = db.get(Notificacion, notificacion_id)
    if notificacion is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el aviso indicado.")
    if notificacion.usuario_id not in (None, usuario.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "El aviso corresponde a otro usuario.")
    if not notificacion.leida:
        notificacion.leida = True
        notificacion.fecha_lectura = ahora()
        db.add(notificacion)
        db.commit()
    return {"mensaje": "Aviso marcado como leído."}


@router.post("/leer-todas", summary="Marcar todos los avisos como leídos")
def marcar_todas(db: DbSession, usuario: UsuarioActual) -> dict:
    pendientes = db.execute(
        select(Notificacion).where(
            (Notificacion.usuario_id == usuario.id) | (Notificacion.usuario_id.is_(None)),
            Notificacion.leida == False,
        )
    ).scalars().all()
    for notificacion in pendientes:
        notificacion.leida = True
        notificacion.fecha_lectura = ahora()
        db.add(notificacion)
    db.commit()
    return {"mensaje": f"Se marcaron {len(pendientes)} aviso(s) como leídos."}


# ═════════════════════════════════════════════════════════════════════════════
# Vigilancia
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/vigilancia", summary="Estado del vigilante periódico")
def estado_vigilancia(
    db: DbSession, _: Usuario = Depends(requiere("reporte:ver"))
) -> dict:
    from app.core.config import settings

    reglas = db.execute(select(ReglaNotificacion)).scalars().all()
    _correo = correo_cfg.estado(db)
    return {
        "activo": scheduler.activo(),
        "habilitado_por_configuracion": settings.SCHEDULER_ENABLED,
        "intervalo_minutos": settings.SCHEDULER_INTERVAL_MIN,
        "correo_habilitado": _correo["habilitado"],
        "correo": {
            "servidor": f"{_correo['servidor']}:{_correo['puerto']}"
                        if _correo["habilitado"] else None,
            "remitente": _correo["remitente"] if _correo["habilitado"] else None,
            "tls": _correo["tls"],
            # La contraseña no sale nunca; solo si hay usuario, que es lo que hace falta saber
            # para diagnosticar un rechazo de autenticación.
            "autenticado": bool(_correo["usuario"]),
            "usuario": _correo["usuario"] or None,
        },
        "reglas_activas": sum(1 for r in reglas if r.activa),
        "reglas_totales": len(reglas),
        "ultima_ejecucion": max(
            (r.ultima_ejecucion for r in reglas if r.ultima_ejecucion), default=None
        ),
    }


@router.post("/vigilancia/ejecutar", summary="Ejecutar la vigilancia ahora")
def ejecutar_vigilancia(
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
    regla: str | None = Query(None, description="Ejecutar solo una regla, por su código"),
) -> dict:
    """
    Dispara la evaluación de reglas de inmediato, sin esperar al próximo ciclo.

    Útil para verificar la configuración de una regla recién ajustada, y para el cierre
    de mes, cuando conviene refrescar el tablero antes de generar los reportes.
    """
    resultados = svc.evaluar_reglas(db, solo=regla)
    total = sum(resultados.values())
    auditoria.registrar(
        db, usuario=autor, accion="configurar", entidad="regla_notificacion",
        descripcion=f"Vigilancia ejecutada manualmente: {total} aviso(s) emitido(s).",
        origen_ip=_ip(request),
    )
    return {
        "avisos_emitidos": total,
        "detalle_por_regla": resultados,
        "nota": (
            "Los avisos ya emitidos en los últimos días no se repiten, para no saturar "
            "la bandeja."
        ),
    }


class CorreoEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    habilitado: bool | None = None
    # «smtp» o «graph». Graph reutiliza la aplicación de Entra ID del directorio: sin
    # servidor, sin puerto y sin contraseña de buzón.
    metodo: str | None = Field(default=None, pattern="^(smtp|graph)$")
    servidor: str | None = Field(default=None, max_length=200)
    puerto: int | None = Field(default=None, ge=1, le=65535)
    usuario: str | None = Field(default=None, max_length=200)
    # `None` significa «no la toques». Cadena vacía significa «bórrala». Son cosas distintas
    # y la API tiene que poder expresar las dos.
    contrasena: str | None = Field(default=None, max_length=400)
    remitente: str | None = Field(default=None, max_length=200)
    tls: bool | None = None


@router.get("/correo", summary="Configuración del servidor de correo")
def ver_correo(db: DbSession, _: Usuario = Depends(requiere("config:administrar"))) -> dict:
    """
    Lo necesario para pintar la pantalla. **La contraseña no viaja**, ni enmascarada.

    Devolver «••••••» con el largo real ya revela cuántos caracteres tiene, y devolverla en
    claro para rellenar el campo la dejaría en el historial del navegador y en la caché del
    inspector. Se dice si está configurada y de dónde sale; para cambiarla se escribe otra.
    """
    return correo_cfg.estado(db)


@router.put("/correo", summary="Ajustar el servidor de correo")
def guardar_correo(
    datos: CorreoEntrada,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    return correo_cfg.guardar(db, datos.model_dump(exclude_unset=True), autor)


class PruebaCorreo(BaseModel):
    destino: str | None = Field(
        default=None, max_length=160,
        description="A dónde enviarlo. Vacío = al correo de quien lo pide.",
    )


@router.get("/reglas/{regla_id}/plantilla", summary="Plantilla del mensaje y sus variables")
def ver_plantilla(
    regla_id: int, db: DbSession, _: Usuario = Depends(requiere("reporte:ver")),
) -> dict:
    """
    Qué texto se envía cuando esta regla dispara, y con qué variables se puede armar.

    Devuelve también la vista previa con datos de ejemplo: es lo que permite ver cómo queda el
    aviso sin esperar a que la condición se cumpla de verdad, que en algunas reglas son meses.
    """
    from app.core.config import settings

    regla = db.get(ReglaNotificacion, regla_id)
    if regla is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la regla indicada.")

    variables = plantillas.variables_de(regla.disparador)
    defecto = svc.TEXTOS_DE_FABRICA.get(regla.disparador, {})

    return {
        "regla": {"id": regla.id, "codigo": regla.codigo, "nombre": regla.nombre,
                  "disparador": regla.disparador},
        "asunto_plantilla": regla.asunto_plantilla,
        "cuerpo_plantilla": regla.cuerpo_plantilla,
        "usa_texto_de_fabrica": not (regla.asunto_plantilla or regla.cuerpo_plantilla),
        # El texto de fábrica se muestra para poder partir de él en lugar de escribir de cero.
        "de_fabrica": defecto,
        "variables": [
            {"nombre": k, "descripcion": d, "ejemplo": e}
            for k, (d, e) in variables.items()
        ],
        "vista_previa": plantillas.vista_previa(
            regla.asunto_plantilla or defecto.get("asunto", ""),
            regla.cuerpo_plantilla or defecto.get("cuerpo", ""),
            regla.disparador, settings.ENTIDAD, regla.nombre,
        ),
    }


class PlantillaPrueba(BaseModel):
    asunto_plantilla: str | None = Field(default=None, max_length=255)
    cuerpo_plantilla: str | None = None


@router.post("/reglas/{regla_id}/plantilla/vista-previa", summary="Ver cómo quedaría el aviso")
def previsualizar_plantilla(
    regla_id: int, datos: PlantillaPrueba, db: DbSession,
    _: Usuario = Depends(requiere("reporte:ver")),
) -> dict:
    """Rellena la plantilla con datos de ejemplo, sin guardarla ni enviar nada."""
    from app.core.config import settings

    regla = db.get(ReglaNotificacion, regla_id)
    if regla is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la regla indicada.")

    for texto in (datos.asunto_plantilla, datos.cuerpo_plantilla):
        try:
            plantillas.validar(texto, regla.disparador)
        except plantillas.PlantillaInvalida as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "error": "La plantilla usa variables que esta regla no ofrece: "
                             + ", ".join(f"{{{v}}}" for v in exc.desconocidas),
                    "detalles": [
                        "Las que sí puedes usar: "
                        + ", ".join(f"{{{v}}}" for v in exc.admitidas) + ".",
                    ],
                },
            ) from exc

    defecto = svc.TEXTOS_DE_FABRICA.get(regla.disparador, {})
    return plantillas.vista_previa(
        datos.asunto_plantilla or defecto.get("asunto", ""),
        datos.cuerpo_plantilla or defecto.get("cuerpo", ""),
        regla.disparador, settings.ENTIDAD, regla.nombre,
    )


@router.post("/probar-conexion", summary="Comprobar la conexión con el servidor de correo")
def probar_conexion(
    db: DbSession, autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    """
    Valida la configuración sin mandar nada.

    Va antes del envío de prueba a propósito: si falla la conexión, el correo de prueba iba a
    fallar igual, y su mensaje de error no habría dicho en cuál de los cuatro pasos.
    """
    # `configuracion` ya adjunta la conexión con Entra cuando el método es Graph. Se usa esa
    # función y no una lectura suelta para que el envío y la comprobación miren exactamente lo
    # mismo: si divergen, la prueba dice que todo está bien y el envío falla.
    cfg = svc._configuracion_de_correo(db)

    faltan = []
    if not cfg["remitente"]:
        faltan.append("Falta el buzón desde el que se envía.")
    if cfg.get("metodo") != "graph":
        if not cfg["servidor"]:
            faltan.append("Falta el servidor de correo.")
        if cfg["usuario"] and not cfg["contrasena"]:
            faltan.append(
                f"Está configurado el usuario «{cfg['usuario']}» pero no su contraseña."
            )
    if faltan:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"error": "La configuración está incompleta.", "detalles": faltan},
        )

    resultado = svc.probar_conexion(cfg)

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="configuracion",
        descripcion=(
            f"Prueba de conexión con {cfg['servidor']}:{cfg['puerto']}: "
            + ("correcta." if resultado["conecta"] else "falló.")
        ),
        confirmar=True,
    )
    db.commit()

    resultado["resumen"] = (
        f"El servidor {cfg['servidor']} responde"
        + (f" y aceptó a «{cfg['usuario']}»." if cfg["usuario"] else " y no pide credenciales.")
        if resultado["conecta"]
        else "La conexión no se pudo completar. Revisa el paso marcado en rojo."
    )
    return resultado


@router.post("/probar-correo", summary="Enviar un correo de prueba")
def probar_correo(
    datos: PruebaCorreo,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    """
    Manda un correo real y devuelve el error EXACTO si falla.

    Sin esto, configurar el envío es a ciegas: el sistema guarda el fallo dentro de la fila del
    aviso que no pudo entregar, hay que saber que existe esa columna y hay que provocar un
    aviso para llegar a ella. El resultado práctico es que nadie descubre que el correo no sale
    hasta que alguien echa en falta una notificación, semanas después.

    Se manda el error de SMTP tal cual, sin maquillarlo. «5.7.139 Authentication unsuccessful»
    no es bonito, pero es el texto que se puede buscar y que el área de sistemas reconoce; una
    traducción amable a «no se pudo enviar» no le sirve a nadie.
    """
    cfg = svc._configuracion_de_correo(db)

    if not cfg["habilitado"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "El envío por correo está apagado en esta instalación.",
                "detalles": [
                    "Enciéndelo en Administración → Vigilancia → Servidor de correo.",
                    "Mientras esté apagado, los avisos se siguen registrando en la bandeja "
                    "del sistema: no se pierde ninguno, solo no salen por correo.",
                ],
            },
        )

    destino = (datos.destino or autor.correo or "").strip()
    if not destino:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "No hay a dónde enviar la prueba.",
                "detalles": [
                    "Tu cuenta no tiene correo registrado. Indica una dirección de destino."
                ],
            },
        )

    enviado, error = svc.enviar_correo(
        destino,
        "Prueba de configuración de correo",
        "Si estás leyendo esto, el Sistema de Gestión de Riesgos puede enviar correo "
        "correctamente.\n\n"
        + (
            f"Vía: Microsoft Graph\nRemitente: {cfg['remitente']}\n"
            f"Aplicación de Entra ID: {(cfg.get('entra') or {}).get('client_id', '—')}"
            if cfg.get("metodo") == "graph"
            else (
                f"Vía: SMTP\nServidor: {cfg['servidor']}:{cfg['puerto']}\n"
                f"Remitente: {cfg['remitente']}\n"
                f"Cifrado TLS: {'sí' if cfg['tls'] else 'no'}\n"
                f"Autenticación: "
                f"{'sí, como ' + cfg['usuario'] if cfg['usuario'] else 'no'}"
            )
        ),
        db=db,
        # Hay una persona esperando delante de la pantalla: el envío no puede tardar más de
        # lo que dura su paciencia, y si tarda, hay que decírselo en lugar de dejarla colgada.
        plazo=svc.PLAZO_COMPROBACION,
    )

    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="configuracion",
        descripcion=(
            f"Prueba de envío de correo a {destino} "
            + ("por Microsoft Graph: " if cfg.get("metodo") == "graph"
               else f"contra {cfg['servidor']}: ")
            + ("entregado al servidor." if enviado else f"falló ({error}).")
        ),
        confirmar=True,
    )

    if enviado:
        return {
            "enviado": True,
            "destino": destino,
            "mensaje": (
                (f"Microsoft Graph aceptó el mensaje para {destino}. "
                 if cfg.get("metodo") == "graph"
                 else f"El servidor {cfg['servidor']} aceptó el mensaje para {destino}. ")
                + "Que lo acepte no garantiza que llegue a la bandeja: revisa también el "
                "correo no deseado."
            ),
        }

    raise HTTPException(
        status.HTTP_502_BAD_GATEWAY,
        {
            "error": f"El servidor de correo rechazó el envío a {destino}.",
            "detalles": [
                error or "sin detalle",
                _pista_de_smtp(error or ""),
            ],
        },
    )


def _pista_de_smtp(error: str) -> str:
    """Traduce los fallos de SMTP más habituales a la acción que los resuelve."""
    e = error.lower()
    if "5.7.139" in e or "authentication unsuccessful" in e or "535" in e:
        return (
            "El usuario o la contraseña no son válidos para el servidor. Si es Microsoft 365, "
            "revisa además que la cuenta tenga habilitado el envío autenticado por SMTP "
            "(SMTP AUTH), que Microsoft trae desactivado por defecto en muchos inquilinos."
        )
    if "5.7.60" in e or "send as" in e or "denied" in e:
        return (
            "La cuenta que se autentica no tiene permiso para enviar como el remitente "
            "configurado. El usuario de SMTP_USER y la dirección de SMTP_FROM deben "
            "coincidir, o la cuenta necesita el permiso «Enviar como» sobre ese buzón."
        )
    if "timed out" in e or "timeout" in e:
        return (
            "El servidor no respondió. Suele ser el cortafuegos bloqueando el puerto de "
            "salida, o un proxy que no deja pasar SMTP."
        )
    if "certificate" in e or "ssl" in e:
        return (
            "Fallo de cifrado. Revisa SMTP_TLS y el puerto: 587 va con TLS activado, 25 "
            "normalmente sin él."
        )
    if "name or service not known" in e or "getaddrinfo" in e:
        return "El nombre del servidor no se resuelve. Revisa SMTP_HOST."
    return (
        "Revisa SMTP_HOST, SMTP_PORT, SMTP_USER y SMTP_PASSWORD en el archivo .env del "
        "servidor."
    )


@router.post("/aviso", status_code=201, summary="Emitir un aviso manual")
def aviso_manual(
    datos: AvisoManual,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> dict:
    """Comunicación puntual del administrador, por ejemplo la convocatoria a un taller."""
    destinatario = db.get(Usuario, datos.usuario_id) if datos.usuario_id else None
    if datos.usuario_id and destinatario is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el usuario destinatario.")

    notificacion = svc.emitir(
        db,
        titulo=datos.titulo,
        mensaje=datos.mensaje,
        criticidad=datos.criticidad,
        usuario_id=datos.usuario_id,
        correo=destinatario.correo if destinatario else None,
        regla_codigo="manual",
        confirmar=True,
    )
    return {
        "id": notificacion.id,
        "mensaje": (
            f"Aviso emitido a {destinatario.nombre}." if destinatario
            else "Aviso emitido a todos los usuarios."
        ),
    }


# ═════════════════════════════════════════════════════════════════════════════
# Reglas
# ═════════════════════════════════════════════════════════════════════════════


@router.get("/reglas", response_model=list[ReglaSalida], summary="Listar reglas de vigilancia")
def listar_reglas(db: DbSession, _: Usuario = Depends(requiere("reporte:ver"))) -> Any:
    return db.execute(
        select(ReglaNotificacion).order_by(ReglaNotificacion.codigo)
    ).scalars().all()


@router.patch("/reglas/{regla_id}", response_model=ReglaSalida, summary="Ajustar una regla")
def editar_regla(
    regla_id: int,
    datos: ReglaActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("config:administrar")),
) -> Any:
    """
    Ajusta antelación, destinatarios o vigencia de una regla.

    El disparador no se modifica: es la lógica que el sistema sabe evaluar. Para una
    condición distinta corresponde una regla nueva en el código.
    """
    regla = db.get(ReglaNotificacion, regla_id)
    if regla is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe la regla indicada.")
    antes = auditoria.instantanea(regla)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se indicó ningún cambio.")

    # Las variables se comprueban ACÁ, al guardar, y no al enviar. Un «{responsble}» mal
    # escrito que se descubre al enviar ya salió en el correo de una jefatura.
    for campo in ("asunto_plantilla", "cuerpo_plantilla"):
        if campo in cambios:
            try:
                plantillas.validar(cambios[campo], regla.disparador)
            except plantillas.PlantillaInvalida as exc:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    {
                        "error": "La plantilla usa variables que esta regla no ofrece: "
                                 + ", ".join(f"{{{v}}}" for v in exc.desconocidas),
                        "detalles": [
                            "Las que sí puedes usar: "
                            + ", ".join(f"{{{v}}}" for v in exc.admitidas) + ".",
                            "Deja el campo vacío para volver al texto de fábrica.",
                        ],
                    },
                ) from exc

    for campo, valor in cambios.items():
        setattr(regla, campo, valor)
    db.add(regla)
    db.flush()
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="regla_notificacion", objeto=regla, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(regla)
    return regla
