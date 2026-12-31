"""
Notificaciones y vigilancia de vencimientos.

El sistema no espera que alguien abra cada plan para descubrir que venció: un vigilante
periódico evalúa las reglas configuradas y emite avisos. Las reglas son datos, no código,
de modo que la entidad pueda ajustar antelaciones y destinatarios sin reprogramar.

Cada aviso se guarda en la bandeja del sistema. El envío por correo es opcional: si el
servidor SMTP no está configurado, el aviso queda igualmente registrado, y esa es la
diferencia entre un sistema que avisa y uno que depende de que el correo funcione.
"""
from __future__ import annotations

from typing import Callable

import logging
import smtplib
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturoAgotado
from datetime import date, timedelta
from email.message import EmailMessage

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core import cola
from app.core.config import settings
from app.core.database import SessionLocal, ahora
from app.modules.notificaciones import plantillas
from app.domain.models import Notificacion, ReglaNotificacion

log = logging.getLogger("sgr.notificaciones")

CRITICIDADES = ("Informativa", "Advertencia", "Crítica")

# ─────────────────────────────────────────────────────────────────────────────
# Reglas predefinidas
# ─────────────────────────────────────────────────────────────────────────────

REGLAS_BASE: tuple[dict, ...] = (
    {
        "codigo": "plan_por_vencer",
        "nombre": "Plan de acción por vencer",
        "descripcion": "Avisa al responsable antes de que venza el compromiso de un plan.",
        "disparador": "plan_por_vencer",
        "dias_antelacion": 15,
        "criticidad": "Advertencia",
    },
    {
        "codigo": "plan_vencido",
        "nombre": "Plan de acción vencido",
        "descripcion": "Avisa cuando un plan superó su fecha de compromiso sin cerrarse.",
        "disparador": "plan_vencido",
        "dias_antelacion": 0,
        "criticidad": "Crítica",
    },
    {
        "codigo": "proyecto_por_vencer",
        "nombre": "Proyecto por vencer",
        "descripcion": "Avisa al responsable antes de que llegue la fecha de fin prevista "
                       "de un proyecto que sigue en curso.",
        "disparador": "proyecto_por_vencer",
        "dias_antelacion": 30,
        "criticidad": "Advertencia",
    },
    {
        "codigo": "proyecto_vencido",
        "nombre": "Proyecto fuera de plazo",
        "descripcion": "Avisa cuando un proyecto superó su fecha de fin prevista sin "
                       "cerrarse ni cancelarse.",
        "disparador": "proyecto_vencido",
        "dias_antelacion": 0,
        "criticidad": "Crítica",
    },
    {
        "codigo": "proyecto_sin_avance",
        "nombre": "Proyecto en ejecución sin avance",
        "descripcion": "Avisa cuando un proyecto lleva tiempo en ejecución y su cartera de "
                       "planes no se ha movido. Es la señal temprana de un proyecto que "
                       "figura activo en el reporte y en la práctica está detenido.",
        "disparador": "proyecto_sin_avance",
        "dias_antelacion": 45,
        "criticidad": "Advertencia",
    },
    {
        "codigo": "permiso_por_vencer",
        "nombre": "Permiso temporal por vencer",
        "descripcion": "Avisa antes de que termine el plazo de un acceso concedido "
                       "temporalmente, para que se pueda retirar a tiempo.",
        "disparador": "permiso_por_vencer",
        "dias_antelacion": 7,
        "criticidad": "Advertencia",
    },
    {
        "codigo": "permiso_vencido",
        "nombre": "Permiso temporal vencido sin revocar",
        "descripcion": "Avisa cuando el plazo de un acceso temporal terminó y nadie confirmó "
                       "que se haya retirado del aplicativo. Es una de las observaciones más "
                       "frecuentes en una revisión de accesos.",
        "disparador": "permiso_vencido",
        "dias_antelacion": 0,
        "criticidad": "Crítica",
    },
    {
        "codigo": "kri_en_rojo",
        "nombre": "Indicador en umbral rojo",
        "descripcion": "Avisa cuando un indicador supera su umbral rojo.",
        "disparador": "kri_en_rojo",
        "dias_antelacion": 0,
        "criticidad": "Crítica",
    },
    {
        "codigo": "kri_sin_medir",
        "nombre": "Indicador sin medición",
        "descripcion": "Avisa cuando un indicador no se midió en la periodicidad prevista.",
        "disparador": "kri_sin_medir",
        "dias_antelacion": 0,
        "criticidad": "Advertencia",
    },
    {
        "codigo": "riesgo_reevaluacion_vencida",
        "nombre": "Riesgo con reevaluación atrasada",
        "descripcion": "Avisa cuando un riesgo superó su fecha de próxima evaluación.",
        "disparador": "riesgo_reevaluacion_vencida",
        "dias_antelacion": 30,
        "criticidad": "Advertencia",
    },
    {
        "codigo": "riesgo_sin_controles",
        "nombre": "Riesgo alto sin controles evaluados",
        "descripcion": "Avisa de riesgos altos o muy altos cuyo residual no se puede calcular.",
        "disparador": "riesgo_sin_controles",
        "dias_antelacion": 0,
        "criticidad": "Crítica",
    },
    {
        "codigo": "control_evaluacion_vencida",
        "nombre": "Control con evaluación atrasada",
        "descripcion": "Avisa cuando un control superó su fecha de próxima evaluación.",
        "disparador": "control_evaluacion_vencida",
        "dias_antelacion": 0,
        "criticidad": "Advertencia",
    },
    {
        "codigo": "perdida_sobre_apetito",
        "nombre": "Pérdida acumulada sobre el apetito",
        "descripcion": "Avisa cuando la pérdida del ejercicio supera el apetito aprobado.",
        "disparador": "perdida_sobre_apetito",
        "dias_antelacion": 0,
        "criticidad": "Crítica",
    },
    {
        "codigo": "evento_sin_causa_raiz",
        "nombre": "Evento sin análisis de causa raíz",
        "descripcion": "Avisa de eventos abiertos hace más de 30 días sin causa raíz registrada.",
        "disparador": "evento_sin_causa_raiz",
        "dias_antelacion": 30,
        "criticidad": "Advertencia",
    },
)


def sembrar_reglas(db: Session) -> int:
    """Crea las reglas predefinidas que no existan. Idempotente."""
    existentes = set(db.execute(select(ReglaNotificacion.codigo)).scalars().all())
    creadas = 0
    for definicion in REGLAS_BASE:
        if definicion["codigo"] in existentes:
            continue
        db.add(
            ReglaNotificacion(
                codigo=definicion["codigo"],
                nombre=definicion["nombre"],
                descripcion=definicion["descripcion"],
                disparador=definicion["disparador"],
                dias_antelacion=definicion["dias_antelacion"],
                destinatarios=[],
                notificar_responsable=True,
                canal="sistema",
                plantilla=definicion["criticidad"],
                activa=True,
            )
        )
        creadas += 1
    if creadas:
        db.commit()
    return creadas


# ─────────────────────────────────────────────────────────────────────────────
# Emisión
# ─────────────────────────────────────────────────────────────────────────────


# El texto de fábrica de cada regla.
#
# Es la ÚNICA fuente del texto: los evaluadores ya no arman la frase, solo reúnen los datos.
# Antes esto era una transcripción de lo que construía cada evaluador, y dos copias de la misma
# frase acaban divergiendo: la pantalla mostraría una redacción y el correo llevaría otra.
#
# Los nombres entre llaves tienen que coincidir con los que declara `plantillas.VARIABLES`
# para ese mismo disparador. La prueba de contrato lo comprueba.
TEXTOS_DE_FABRICA: dict[str, dict[str, str]] = {
    "plan_por_vencer": {
        "asunto": "{codigo} vence en {dias} día(s)",
        "cuerpo": "El plan «{accion}» vence el {fecha} y registra {avance} % de avance. "
                  "Responsable: {responsable}.",
    },
    "plan_vencido": {
        "asunto": "{codigo} vencido hace {dias} día(s)",
        "cuerpo": "El plan «{accion}» venció el {fecha} con {avance} % de avance y sigue "
                  "abierto. Responsable: {responsable}.",
    },
    "proyecto_por_vencer": {
        "asunto": "{codigo} llega a su fecha de fin en {dias} día(s)",
        "cuerpo": "El proyecto «{accion}» tiene fin previsto el {fecha} y su cartera de "
                  "planes registra {avance} % de avance. Responsable: {responsable}.",
    },
    "proyecto_vencido": {
        "asunto": "{codigo} pasó su fecha de fin hace {dias} día(s)",
        "cuerpo": "El proyecto «{accion}» debía terminar el {fecha} y sigue abierto con "
                  "{avance} % de avance. Responsable: {responsable}. Si ya terminó, ciérralo "
                  "con su motivo; si no, replantea la fecha.",
    },
    "proyecto_sin_avance": {
        "asunto": "{codigo} lleva {dias} día(s) sin movimiento",
        "cuerpo": "El proyecto «{accion}» figura en ejecución, pero ninguno de sus planes ha "
                  "reportado avance desde el {fecha}. Sigue en {avance} %. "
                  "Responsable: {responsable}.",
    },
    "permiso_por_vencer": {
        "asunto": "El acceso temporal de {persona} vence en {dias} día(s)",
        "cuerpo": "{persona} tiene perfil «{perfil}» en «{aplicativo}» hasta el {fecha}. "
                  "Conviene coordinar el retiro antes de esa fecha y registrar la "
                  "constancia.{nota}",
    },
    "permiso_vencido": {
        "asunto": "Acceso temporal vencido sin revocar: {persona} en {aplicativo}",
        "cuerpo": "El plazo terminó el {fecha}, hace {dias} día(s), y nadie ha registrado que "
                  "el perfil «{perfil}» se haya retirado. Si ya se retiró, anótalo con su "
                  "constancia; si no, el acceso sigue vigente sin respaldo.{nota}",
    },
    "kri_en_rojo": {
        "asunto": "{codigo} en umbral rojo",
        "cuerpo": "El indicador «{nombre}» está en rojo: {valor} {unidad} en el periodo "
                  "{periodo} (umbral rojo {umbral} {unidad}). Tendencia: {tendencia}.",
    },
    "kri_sin_medir": {
        "asunto": "{codigo} sin medición del periodo",
        "cuerpo": "El indicador «{nombre}» es de frecuencia {frecuencia} y su medición vencía "
                  "el {fecha}. Responsable: {responsable}.",
    },
    "riesgo_reevaluacion_vencida": {
        "asunto": "{codigo}: reevaluación {situacion}",
        "cuerpo": "El riesgo «{nombre}» tenía prevista su reevaluación para el {fecha}. "
                  "Criticidad residual vigente: {criticidad}.",
    },
    "riesgo_sin_controles": {
        "asunto": "{codigo} sin controles evaluados",
        "cuerpo": "El riesgo «{nombre}» tiene criticidad inherente {criticidad} "
                  "(score {score}) y no tiene controles con evaluación completa, por lo que "
                  "su riesgo residual no se puede calcular.",
    },
    "control_evaluacion_vencida": {
        "asunto": "{codigo} con evaluación atrasada",
        "cuerpo": "El control «{nombre}» debía reevaluarse el {fecha}. Última solidez "
                  "registrada: {solidez} ({efectividad}).",
    },
    "perdida_sobre_apetito": {
        "asunto": "Pérdida del {ejercicio} {situacion}",
        "cuerpo": "La pérdida acumulada del ejercicio es de {perdida}, equivalente al "
                  "{consumo} % del apetito aprobado ({apetito}). {lectura}",
    },
    "evento_sin_causa_raiz": {
        "asunto": "{codigo} sin análisis de causa raíz",
        "cuerpo": "El evento «{titulo}» se descubrió hace {dias} días (pérdida neta "
                  "{perdida}) y sigue sin causa raíz registrada.",
    },
}


def texto_del_aviso(regla: ReglaNotificacion, datos: dict) -> tuple[str, str]:
    """
    El asunto y el cuerpo que se van a emitir.

    Si la regla tiene plantilla propia, manda. Si no, el texto de fábrica de esa regla, que
    vive en el código y mejora con cada versión del sistema.

    Si la plantilla falla al rellenarse —algo que la validación al guardar debería impedir,
    pero una base editada a mano puede saltarse— se cae al texto de fábrica y se anota. Un
    aviso feo llega; un aviso que reventó no llega, y el vencimiento pasa igual.
    """
    from app.core.config import settings

    fabrica = TEXTOS_DE_FABRICA.get(regla.disparador, {"asunto": regla.nombre, "cuerpo": ""})
    plantilla_asunto = regla.asunto_plantilla or fabrica["asunto"]
    plantilla_cuerpo = regla.cuerpo_plantilla or fabrica["cuerpo"]

    try:
        asunto = plantillas.rellenar(plantilla_asunto, datos, settings.ENTIDAD, regla.nombre)
        cuerpo = plantillas.rellenar(plantilla_cuerpo, datos, settings.ENTIDAD, regla.nombre)
    except Exception as exc:  # noqa: BLE001
        # Una plantilla rota no puede impedir que el aviso salga: el vencimiento pasa igual.
        log.warning(
            "La plantilla de la regla «%s» falló (%s). Se usa el texto de fábrica.",
            regla.codigo, exc,
        )
        asunto = plantillas.rellenar(fabrica["asunto"], datos, settings.ENTIDAD, regla.nombre)
        cuerpo = plantillas.rellenar(fabrica["cuerpo"], datos, settings.ENTIDAD, regla.nombre)

    return asunto[:255], cuerpo


def ya_notificado(
    db: Session, regla_codigo: str, entidad: str, entidad_id: int, dias: int = 7
) -> bool:
    """
    Indica si ya se emitió el mismo aviso hace poco.

    Sin esta verificación, un vigilante que corre cada hora generaría veinticuatro avisos
    diarios del mismo plan vencido, y la bandeja perdería toda utilidad.
    """
    desde = ahora() - timedelta(days=dias)
    existente = db.execute(
        select(Notificacion.id).where(
            Notificacion.regla_codigo == regla_codigo,
            Notificacion.entidad == entidad,
            Notificacion.entidad_id == entidad_id,
            Notificacion.creado_en >= desde,
        )
    ).first()
    return existente is not None


def emitir(
    db: Session,
    *,
    titulo: str,
    mensaje: str,
    criticidad: str = "Informativa",
    entidad: str | None = None,
    entidad_id: int | None = None,
    usuario_id: int | None = None,
    correo: str | None = None,
    regla_codigo: str | None = None,
    confirmar: bool = False,
) -> Notificacion:
    """Registra un aviso en la bandeja y, si el correo está habilitado, lo envía."""
    notificacion = Notificacion(
        titulo=titulo,
        mensaje=mensaje,
        criticidad=criticidad if criticidad in CRITICIDADES else "Informativa",
        entidad=entidad,
        entidad_id=entidad_id,
        usuario_id=usuario_id,
        destinatario_correo=correo,
        regla_codigo=regla_codigo,
    )
    db.add(notificacion)
    db.flush()

    if correo and _correo_habilitado(db):
        if cola.activa():
            # Se encola al confirmar la transacción, no ahora: antes, la cola buscaría un aviso
            # que todavía no existe, y si la operación se deshace no debe salir ningún correo.
            notificacion.error_envio = EN_COLA
            db.info.setdefault(_POR_ENCOLAR, []).append(notificacion.id)
        else:
            enviado, error = enviar_correo(correo, titulo, mensaje, db=db)
            notificacion.enviada_correo = enviado
            notificacion.error_envio = error
        db.add(notificacion)

    if confirmar:
        db.commit()
    return notificacion


# ── Envío en segundo plano ───────────────────────────────────────────────────

EN_COLA = "En cola de envío."
_POR_ENCOLAR = "avisos_por_encolar"


def _enviar_aviso(datos: dict, ultimo: bool) -> str | None:
    """Trabajo de la cola: envía por correo un aviso de la bandeja y anota el resultado."""
    with SessionLocal() as db:
        aviso = db.get(Notificacion, datos["id"])
        if aviso is None or aviso.enviada_correo or not aviso.destinatario_correo:
            return None
        enviado, error = enviar_correo(
            aviso.destinatario_correo, aviso.titulo, aviso.mensaje, db=db
        )
        aviso.enviada_correo = enviado
        aviso.error_envio = error if enviado or ultimo else f"{error} Se reintentará."[:500]
        db.commit()
        return None if enviado else (error or "sin detalle")


def _enviar_suelto(datos: dict, _ultimo: bool) -> str | None:
    """Trabajo de la cola: un correo que no corresponde a ningún aviso de la bandeja."""
    with SessionLocal() as db:
        enviado, error = enviar_correo(datos["destino"], datos["asunto"], datos["cuerpo"], db=db)
    return None if enviado else (error or "sin detalle")


def encolar_correo(destino: str, asunto: str, cuerpo: str, vigencia: int) -> bool:
    """Deja un correo en la cola. False si no hay cola: entonces hay que enviarlo en el momento."""
    return cola.encolar(
        "correo", {"destino": destino, "asunto": asunto, "cuerpo": cuerpo}, vigencia
    )


def _al_confirmar(sesion: Session) -> None:
    if sesion.in_nested_transaction():
        return  # Un punto de guardado no es la confirmación definitiva.
    for identificador in sesion.info.pop(_POR_ENCOLAR, []):
        if not cola.encolar("aviso", {"id": identificador}):
            # Redis cayó justo ahora. Se envía en un hilo, porque en este punto la sesión ya no
            # admite consultas; no hay reintentos, así que es el último.
            threading.Thread(
                target=_enviar_aviso, args=({"id": identificador}, True), daemon=True
            ).start()


def _al_deshacer(sesion: Session) -> None:
    if not sesion.in_nested_transaction():
        sesion.info.pop(_POR_ENCOLAR, None)


def reencolar_olvidados(db: Session) -> int:
    """
    Vuelve a encolar los avisos que llevan más de una hora esperando.

    Redis puede perder su contenido —el nodo se reemplaza, alguien lo vacía—, y un aviso que
    dijera «en cola» para siempre sería un aviso perdido en silencio. Si resultara estar dos
    veces, el segundo intento ve que ya se envió y no hace nada.
    """
    if not cola.activa():
        return 0
    olvidados = db.execute(
        select(Notificacion.id).where(
            Notificacion.enviada_correo.is_(False),
            Notificacion.error_envio == EN_COLA,
            Notificacion.creado_en < ahora() - timedelta(hours=1),
        )
    ).scalars().all()
    return sum(cola.encolar("aviso", {"id": i}) for i in olvidados)


def instalar_cola() -> None:
    """Conecta los avisos con la cola. Repetirlo no tiene efecto."""
    cola.registrar("aviso", _enviar_aviso)
    cola.registrar("correo", _enviar_suelto)
    for nombre, enganche in (("after_commit", _al_confirmar), ("after_rollback", _al_deshacer)):
        if not event.contains(Session, nombre, enganche):
            event.listen(Session, nombre, enganche)


def _enviar_por_graph(
    destino: str, asunto: str, cuerpo: str, cfg: dict
) -> tuple[bool, str | None]:
    """
    Envía por Microsoft Graph con la aplicación del directorio.

    No abre ninguna sesión de base de datos: la configuración de Entra llega ya resuelta
    dentro de `cfg`, porque esto puede correr en un hilo aparte —el del plazo máximo— y una
    sesión de SQLAlchemy no se comparte entre hilos.
    """
    from app.modules.directorio import graph
    from app.modules.directorio.graph import ErrorDirectorio

    entra = cfg.get("entra") or {}
    if not (entra.get("tenant_id") and entra.get("client_id") and entra.get("client_secret")):
        return False, (
            "El envío por Graph usa la aplicación de Entra ID, y esa conexión está "
            "incompleta. Configúrala en Administración → Directorio corporativo."
        )
    try:
        graph.enviar_correo(entra, cfg["remitente"], destino, asunto, cuerpo)
        return True, None
    except ErrorDirectorio as exc:
        detalle = exc.mensaje + (" " + " ".join(exc.detalles) if exc.detalles else "")
        log.warning("No se pudo enviar el aviso a %s por Graph: %s", destino, detalle)
        return False, detalle[:500]
    except Exception as exc:  # noqa: BLE001
        log.warning("No se pudo enviar el aviso a %s por Graph: %s", destino, exc)
        return False, str(exc)[:500]


def _configuracion_de_correo(db: Session | None) -> dict:
    """
    Los valores del servidor de correo: de la base si hay sesión, del archivo si no.

    El vigilante periódico y las rutas de la API siempre traen sesión. El caso sin ella es el
    de una utilidad de línea de comandos, y ahí el archivo es la única fuente posible.
    """
    if db is None:
        return {
            "habilitado": settings.SMTP_ENABLED,
            "servidor": settings.SMTP_HOST,
            "puerto": settings.SMTP_PORT,
            "usuario": settings.SMTP_USER,
            "contrasena": settings.SMTP_PASSWORD,
            "remitente": settings.SMTP_FROM,
            "tls": settings.SMTP_TLS,
        }
    from app.modules.directorio import service as directorio
    from app.modules.notificaciones import correo as cfg_correo

    cfg = cfg_correo.configuracion(db)
    # La configuración de Entra se resuelve ACÁ, con la sesión a mano, y viaja dentro del
    # diccionario: el envío puede ejecutarse en otro hilo, donde la sesión no sirve.
    if cfg.get("metodo") == "graph":
        cfg["entra"] = directorio.configuracion(db)
    return cfg


def _correo_habilitado(db: Session | None) -> bool:
    try:
        return bool(_configuracion_de_correo(db)["habilitado"])
    except Exception as exc:  # noqa: BLE001
        log.warning("No se pudo leer la configuración de correo: %s", exc)
        return False


# Plazo máximo de cualquier comprobación de correo, en segundos.
#
# El `timeout` del socket NO alcanza. `getaddrinfo` —la resolución del nombre— lo ignora: si el
# DNS de la entidad no responde, el resolutor reintenta por su cuenta y puede quedarse
# bloqueado un minuto o más. El resultado en pantalla es un botón que dice «Comprobando…» para
# siempre, que es indistinguible de un botón roto.
#
# Por eso la comprobación entera corre en un hilo aparte con un plazo duro: pase lo que pase
# ahí dentro, esta función responde.
PLAZO_COMPROBACION = 25


def _con_plazo(trabajo, segundos: int, al_agotarse):
    """
    Ejecuta `trabajo()` con un plazo máximo. Si se agota, devuelve `al_agotarse()`.

    **Ojo con `with`.** La forma natural de escribir esto —`with ThreadPoolExecutor() as p:`—
    no funciona: al salir del bloque, `__exit__` llama a `shutdown(wait=True)` y se queda
    esperando exactamente al hilo que se acaba de abandonar. El plazo se cumple, se construye
    la respuesta, y entonces la función se bloquea igual. El efecto es el que se quería evitar:
    la pantalla colgada, ahora con el agravante de que el código parece protegido.

    Por eso el ejecutor se cierra a mano con `wait=False`. El hilo queda vivo hasta que su
    propio socket se rinda —en Python no se puede matar un hilo— pero nadie lo espera.
    """
    piscina = ThreadPoolExecutor(max_workers=1)
    futuro = piscina.submit(trabajo)
    try:
        return futuro.result(timeout=segundos)
    except FuturoAgotado:
        log.warning("La comprobación de correo superó los %s segundos.", segundos)
        return al_agotarse()
    finally:
        piscina.shutdown(wait=False, cancel_futures=True)


def probar_conexion(cfg: dict) -> dict:
    """Comprueba la configuración con un plazo máximo garantizado."""
    return _con_plazo(
        lambda: _probar_conexion_ahora(cfg),
        PLAZO_COMPROBACION,
        lambda: {
            "conecta": False,
            "pasos": [{
                "paso": "Conectar con el servidor",
                "ok": False,
                "detalle": (
                    f"No hubo respuesta en {PLAZO_COMPROBACION} segundos. Las dos causas "
                    f"habituales son que el DNS de la entidad no resuelva "
                    f"«{cfg['servidor']}», o que el cortafuegos descarte en silencio la "
                    f"salida por el puerto {cfg['puerto']} —descartar tarda; rechazar es "
                    "inmediato—. Confírmalo con el área de redes."
                ),
            }],
        },
    )


def _probar_graph(cfg: dict) -> dict:
    """
    Comprueba el envío por Graph paso a paso, sin mandar ningún mensaje.

    El permiso se lee del propio testigo. Es el dato que zanja la discusión: el portal puede
    mostrar `Mail.Send` en verde y el testigo llegar sin él —porque falta el consentimiento del
    administrador— y no hay forma de distinguir las dos situaciones desde el portal.
    """
    from app.modules.directorio import graph
    from app.modules.directorio.graph import ErrorDirectorio

    pasos: list[dict] = []
    entra = cfg.get("entra") or {}

    if not (entra.get("tenant_id") and entra.get("client_id") and entra.get("client_secret")):
        pasos.append({
            "paso": "Conexión con Entra ID", "ok": False,
            "detalle": "Falta configurarla en Administración → Directorio corporativo. El "
                       "envío por Graph usa esa misma aplicación y ese mismo secreto.",
        })
        return {"conecta": False, "pasos": pasos}

    try:
        graph.limpiar_cache()
        permisos = graph.permisos_del_testigo(entra)
    except ErrorDirectorio as exc:
        pasos.append({
            "paso": "Autenticarse ante Microsoft", "ok": False,
            "detalle": exc.mensaje + " " + " ".join(exc.detalles),
        })
        return {"conecta": False, "pasos": pasos}

    pasos.append({
        "paso": "Autenticarse ante Microsoft", "ok": True,
        "detalle": f"La aplicación del directorio obtuvo un testigo del inquilino "
                   f"{entra['tenant_id']}.",
    })

    if graph.PERMISO_CORREO not in permisos:
        pasos.append({
            "paso": f"Permiso {graph.PERMISO_CORREO}", "ok": False,
            "detalle": (
                f"El testigo trae {', '.join(permisos) or 'ningún permiso'}, y falta "
                f"{graph.PERMISO_CORREO}. Agrégalo en el portal de Azure → Registros de "
                "aplicaciones → tu aplicación → Permisos de API, del tipo APLICACIÓN, y pulsa "
                "«Conceder consentimiento del administrador»."
            ),
        })
        return {"conecta": False, "pasos": pasos}

    pasos.append({
        "paso": f"Permiso {graph.PERMISO_CORREO}", "ok": True,
        "detalle": "Concedido. Acótalo con una directiva de acceso de aplicación en Exchange: "
                   "sin acotar, permite enviar como cualquier buzón del inquilino.",
    })

    # Que el buzón remitente exista de verdad. Es el fallo restante más probable: un correo
    # bien escrito que no corresponde a ningún buzón del inquilino.
    try:
        graph._graph(entra, f"/users/{cfg['remitente']}", {"$select": "id,mail,displayName"})
        pasos.append({
            "paso": f"El buzón {cfg['remitente']}", "ok": True,
            "detalle": "Existe en el inquilino y la aplicación puede verlo.",
        })
    except ErrorDirectorio as exc:
        pasos.append({
            "paso": f"El buzón {cfg['remitente']}", "ok": False,
            "detalle": exc.mensaje + " Revisa que la dirección corresponda a un buzón real "
                       "del inquilino, no a un alias ni a un grupo.",
        })
        return {"conecta": False, "pasos": pasos}

    return {"conecta": True, "pasos": pasos}


def _probar_conexion_ahora(cfg: dict) -> dict:
    """
    Comprueba la configuración paso a paso, **sin enviar ningún mensaje**.

    Enviar un correo de prueba responde «funcionó» o «no funcionó», y cuando no funciona hay
    que deducir en cuál de las cuatro cosas falló: resolver el nombre, alcanzar el puerto,
    negociar el cifrado o autenticarse. Cada una se arregla en un sitio distinto —DNS,
    cortafuegos, el puerto configurado, el buzón— y confundirlas cuesta una tarde.

    Acá cada paso se reporta por separado, y el primero que falla dice exactamente qué revisar.
    Además no deja rastro: no se manda nada, así que se puede repetir las veces que haga falta
    mientras se ajusta la configuración, sin llenar de pruebas el buzón de nadie.
    """
    if cfg.get("metodo") == "graph":
        return _probar_graph(cfg)

    pasos: list[dict] = []

    def anotar(nombre: str, ok: bool, detalle: str = "") -> None:
        pasos.append({"paso": nombre, "ok": ok, "detalle": detalle})

    servidor = None
    try:
        # ── 1 · Resolver y conectar ─────────────────────────────────────────
        try:
            servidor = smtplib.SMTP(cfg["servidor"], cfg["puerto"], timeout=12)
            anotar("Conectar con el servidor", True,
                   f"{cfg['servidor']}:{cfg['puerto']} respondió.")
        except socket.gaierror as exc:
            anotar("Conectar con el servidor", False,
                   f"El nombre «{cfg['servidor']}» no se resuelve. Revisa que esté bien "
                   f"escrito y que este equipo use el DNS de la entidad. ({exc})")
            return {"conecta": False, "pasos": pasos}
        except (TimeoutError, OSError) as exc:
            anotar("Conectar con el servidor", False,
                   f"No se pudo llegar a {cfg['servidor']}:{cfg['puerto']}. Suele ser el "
                   f"cortafuegos bloqueando la salida por ese puerto. ({exc})")
            return {"conecta": False, "pasos": pasos}

        # ── 2 · Cifrado ─────────────────────────────────────────────────────
        if cfg["tls"]:
            try:
                servidor.starttls()
                anotar("Cifrar la conexión (STARTTLS)", True, "El servidor aceptó el cifrado.")
            except smtplib.SMTPException as exc:
                anotar("Cifrar la conexión (STARTTLS)", False,
                       f"El servidor no admite STARTTLS en este puerto. Con el puerto 587 "
                       f"suele ir activado; con el 25 de un relé interno, desactivado. ({exc})")
                return {"conecta": False, "pasos": pasos}
        else:
            anotar("Cifrar la conexión (STARTTLS)", True,
                   "Desactivado en la configuración. Correcto para un relé interno; en "
                   "cualquier salida a Internet debería estar activo.")

        # ── 3 · Autenticación ───────────────────────────────────────────────
        if cfg["usuario"]:
            try:
                servidor.login(cfg["usuario"], cfg["contrasena"])
                anotar("Autenticarse", True, f"El servidor aceptó a «{cfg['usuario']}».")
            except smtplib.SMTPAuthenticationError as exc:
                anotar("Autenticarse", False,
                       f"El servidor rechazó las credenciales de «{cfg['usuario']}». "
                       + _pista_autenticacion(str(exc)))
                return {"conecta": False, "pasos": pasos}
            except smtplib.SMTPException as exc:
                anotar("Autenticarse", False, str(exc))
                return {"conecta": False, "pasos": pasos}
        else:
            anotar("Autenticarse", True,
                   "Sin usuario configurado. Correcto si el servidor es un relé interno que "
                   "no pide credenciales.")

        return {"conecta": True, "pasos": pasos}

    finally:
        if servidor is not None:
            try:
                servidor.quit()
            except Exception:  # noqa: BLE001
                pass


def _pista_autenticacion(error: str) -> str:
    e = error.lower()
    if "5.7.139" in e or "basic authentication is disabled" in e:
        return (
            "Microsoft tiene desactivado el envío autenticado por SMTP en ese buzón. Se "
            "habilita en el Centro de administración de Microsoft 365 → Usuarios → el buzón → "
            "Correo → Administrar aplicaciones de correo → SMTP autenticado."
        )
    if "authentication unsuccessful" in e or "535" in e:
        return "Revisa el usuario y la contraseña. Si el buzón es compartido, no puede " \
               "autenticarse por sí mismo: hay que usar una cuenta con licencia que tenga " \
               "permiso de «Enviar como» sobre él."
    return "Revisa el usuario y la contraseña."


def enviar_correo(
    destino: str, asunto: str, cuerpo: str, db: Session | None = None,
    plazo: int | None = None,
) -> tuple[bool, str | None]:
    """
    Envía el aviso por correo. Nunca propaga la excepción.

    Un fallo de correo no debe interrumpir la operación del sistema: el aviso ya quedó en
    la bandeja, y el error se guarda para diagnóstico.
    """
    if plazo:
        # Solo el envío de PRUEBA acota el tiempo: hay una persona esperando delante de la
        # pantalla. El envío automático del vigilante no lo necesita —nadie mira— y acotarlo
        # descartaría avisos legítimos en una red lenta.
        # La configuración se lee ACÁ, en el hilo que tiene la sesión de base de datos, y no
        # dentro del hilo de trabajo: una sesión de SQLAlchemy no se comparte entre hilos.
        cfg_previo = _configuracion_de_correo(db)
        return _con_plazo(
            lambda: _enviar_ahora(destino, asunto, cuerpo, cfg_previo),
            plazo,
            lambda: (False, f"No hubo respuesta en {plazo} segundos. Comprueba primero la "
                            "conexión con el botón «Probar conexión»."),
        )
    return _enviar_ahora(destino, asunto, cuerpo, _configuracion_de_correo(db))


def _enviar_ahora(
    destino: str, asunto: str, cuerpo: str, cfg: dict
) -> tuple[bool, str | None]:
    if cfg.get("metodo") == "graph":
        return _enviar_por_graph(destino, asunto, cuerpo, cfg)
    try:
        mensaje = EmailMessage()
        mensaje["Subject"] = f"[SGR {settings.ENTIDAD}] {asunto}"
        mensaje["From"] = cfg["remitente"]
        mensaje["To"] = destino
        mensaje.set_content(
            f"{cuerpo}\n\n"
            f"—\nSistema de Gestión de Riesgos · {settings.ENTIDAD}\n"
            f"Este es un aviso automático; no responda a este mensaje."
        )
        with smtplib.SMTP(cfg["servidor"], cfg["puerto"], timeout=20) as servidor:
            if cfg["tls"]:
                servidor.starttls()
            if cfg["usuario"]:
                servidor.login(cfg["usuario"], cfg["contrasena"])
            servidor.send_message(mensaje)
        return True, None
    except Exception as exc:
        log.warning("No se pudo enviar el aviso a %s: %s", destino, exc)
        return False, str(exc)[:500]


def destinatarios_de(regla: ReglaNotificacion, correo_responsable: str | None) -> str | None:
    """Correo al que dirigir el aviso, según la configuración de la regla."""
    if regla.notificar_responsable and correo_responsable:
        return correo_responsable
    if regla.destinatarios:
        return regla.destinatarios[0]
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Evaluación de reglas
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Un evaluador por disparador
#
# Antes era una cadena de once «elif» dentro de `evaluar_reglas`, en 336 líneas. Cada regla nueva
# obligaba a editar la función que evaluaba las otras diez, y leer una sola exigía recorrer la
# cadena hasta encontrarla.
#
# Cada evaluador recibe la regla y la criticidad, y devuelve cuántos avisos emitió. La firma es la
# misma para todos aunque alguno no use todos los datos, para que el registro pueda invocarlos sin
# saber cuál es cuál.
#
# Lo que se gana, además de poder leer y probar cada regla por separado: una regla sembrada sin
# evaluador registrado ahora se detecta en la suite, no en silencio la noche que el vigilante
# debía avisar de algo y no avisó.
# ─────────────────────────────────────────────────────────────────────────────

def _evaluar_permiso_por_vencer(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    emitidas = 0
    from app.modules.accesos import service as accesos_svc

    for permiso in accesos_svc.por_vencer(db, regla.dias_antelacion):
        if ya_notificado(db, regla.codigo, "permiso_temporal", permiso.id):
            continue
        # El aviso va a quien EJECUTA el retiro, no a quien aprobó el permiso: retirar un
        # acceso lo hace mesa de ayuda o infraestructura, y avisar a la gerencia que lo
        # autorizó no consigue que el acceso se retire.
        quien, correo = accesos_svc.correo_del_ejecutor(db, permiso)
        # La coletilla condicional se arma acá y viaja como {nota}. Una plantilla con
        # condicionales sería un lenguaje de programación en una caja de texto; así la frase
        # principal se puede redactar y la advertencia sigue apareciendo cuando toca.
        nota = (f" El retiro está a cargo de {quien}." if quien
                else " No hay nadie designado para ejecutar el retiro: conviene indicarlo "
                     "en el permiso para que el recordatorio llegue a quien lo hace.")
        asunto, cuerpo = texto_del_aviso(regla, {
            "persona": permiso.persona, "perfil": permiso.perfil.nombre,
            "aplicativo": permiso.aplicativo.nombre,
            "fecha": f"{permiso.fecha_fin:%d/%m/%Y}",
            "dias": permiso.dias_restantes,
            "responsable": quien or "sin designar", "nota": nota,
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="permiso_temporal",
            entidad_id=permiso.id,
            correo=correo,
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_permiso_vencido(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    emitidas = 0
    from app.modules.accesos import service as accesos_svc

    for permiso in accesos_svc.vencidos_sin_revocar(db):
        if ya_notificado(db, regla.codigo, "permiso_temporal", permiso.id):
            continue
        dias = (date.today() - permiso.fecha_fin).days
        quien, correo = accesos_svc.correo_del_ejecutor(db, permiso)

        # Escalamiento: pasados los días configurados, se copia al jefe directo del encargado.
        # No se escala todos los días a propósito: un aviso diario al jefe deja de leerse en una
        # semana, y entonces el escalamiento no sirve para nada.
        from app.modules.asignaciones import service as asignaciones_svc

        designado = accesos_svc.ejecutor_de(db, "permiso_temporal", permiso.id)
        persona = designado.usuario if designado and designado.tipo == "usuario" else None
        escalado = asignaciones_svc.a_quien_escalar(db, persona, dias)
        if escalado.get("escalar"):
            correo = ", ".join(x for x in (correo, escalado["correo"]) if x)
        nota = (
            (f" El retiro está a cargo de {quien}." if quien
             else " Nadie figura como encargado de ejecutar el retiro.")
            + ("" if correo
               else " Este aviso no salió por correo porque el encargado no tiene "
                    "dirección registrada.")
            + (f" Con {dias} día(s) de atraso, se copió a su jefe directo, "
               f"{escalado['jefe']}."
               if escalado.get("escalar")
               else (f" {escalado['motivo']}" if escalado.get("motivo") else ""))
        )
        asunto, cuerpo = texto_del_aviso(regla, {
            "persona": permiso.persona, "perfil": permiso.perfil.nombre,
            "aplicativo": permiso.aplicativo.nombre,
            "fecha": f"{permiso.fecha_fin:%d/%m/%Y}", "dias": dias,
            "responsable": quien or "sin designar", "nota": nota,
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="permiso_temporal",
            entidad_id=permiso.id,
            correo=correo,
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_plan_por_vencer(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    from app.modules.planes import service as planes

    emitidas = 0
    for plan in planes.por_vencer(db, regla.dias_antelacion):
        if ya_notificado(db, regla.codigo, "plan_accion", plan.id):
            continue
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": plan.codigo, "accion": plan.accion[:120],
            "responsable": plan.responsable or "sin asignar",
            "fecha": f"{plan.fecha_compromiso:%d/%m/%Y}",
            "dias": plan.dias_restantes, "avance": f"{plan.avance:g}",
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="plan_accion",
            entidad_id=plan.id,
            correo=destinatarios_de(regla, plan.correo_responsable),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_plan_vencido(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    emitidas = 0
    from app.domain.models import PlanAccion

    vencidos = db.execute(
        select(PlanAccion).where(
            PlanAccion.fecha_cierre_real.is_(None),
            PlanAccion.fecha_compromiso < date.today(),
            PlanAccion.estado.notin_(("Cerrado", "Cancelado")),
        )
    ).scalars().all()
    for plan in vencidos:
        if ya_notificado(db, regla.codigo, "plan_accion", plan.id):
            continue
        atraso = (date.today() - plan.fecha_compromiso).days
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": plan.codigo, "accion": plan.accion[:120],
            "responsable": plan.responsable or "sin asignar",
            "fecha": f"{plan.fecha_compromiso:%d/%m/%Y}",
            "dias": atraso, "avance": f"{plan.avance:g}",
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="plan_accion",
            entidad_id=plan.id,
            correo=destinatarios_de(regla, plan.correo_responsable),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_kri_en_rojo(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    from app.modules.kri import service as kri_svc

    emitidas = 0
    for kri in kri_svc.en_rojo(db):
        if ya_notificado(db, regla.codigo, "kri", kri.id):
            continue
        ultima = kri_svc.ultima_medicion(kri)
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": kri.codigo, "nombre": kri.nombre,
            "valor": f"{ultima.valor:g}", "unidad": kri.unidad,
            "periodo": ultima.periodo, "umbral": f"{kri.umbral_rojo:g}",
            "tendencia": kri_svc.tendencia(kri).lower(),
            "responsable": kri.responsable or "sin asignar",
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="kri",
            entidad_id=kri.id,
            correo=destinatarios_de(regla, kri.correo_responsable),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_kri_sin_medir(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    from app.modules.kri import service as kri_svc

    emitidas = 0
    for kri in kri_svc.sin_medir(db):
        if ya_notificado(db, regla.codigo, "kri", kri.id):
            continue
        vencia = kri_svc.proxima_medicion(kri)
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": kri.codigo, "nombre": kri.nombre,
            "frecuencia": kri.frecuencia.lower(),
            "fecha": f"{vencia:%d/%m/%Y}",
            "responsable": kri.responsable or "sin asignar",
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="kri",
            entidad_id=kri.id,
            correo=destinatarios_de(regla, kri.correo_responsable),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_riesgo_reevaluacion_vencida(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    emitidas = 0
    from app.domain.models import Riesgo

    limite = date.today() + timedelta(days=regla.dias_antelacion)
    pendientes = db.execute(
        select(Riesgo).where(
            Riesgo.activo == True,
            Riesgo.estado != "Cerrado",
            Riesgo.fecha_proxima_evaluacion.is_not(None),
            Riesgo.fecha_proxima_evaluacion <= limite,
        )
    ).scalars().unique().all()
    for riesgo in pendientes:
        if ya_notificado(db, regla.codigo, "riesgo", riesgo.id, dias=30):
            continue
        atrasado = riesgo.fecha_proxima_evaluacion < date.today()
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": riesgo.codigo, "nombre": riesgo.nombre,
            "situacion": "atrasada" if atrasado else "próxima",
            "fecha": f"{riesgo.fecha_proxima_evaluacion:%d/%m/%Y}",
            "criticidad": riesgo.criticidad_residual,
            "responsable": riesgo.responsable or "sin asignar",
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="riesgo",
            entidad_id=riesgo.id,
            correo=destinatarios_de(regla, riesgo.correo_responsable),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_riesgo_sin_controles(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    emitidas = 0
    from app.core import metodologia
    from app.domain.models import Riesgo

    criticos = db.execute(
        select(Riesgo).where(
            Riesgo.activo == True,
            Riesgo.estado != "Cerrado",
            Riesgo.solidez_controles.is_(None),
            Riesgo.criticidad_inherente.in_(
                (metodologia.NIVEL_ALTO, metodologia.NIVEL_MUY_ALTO)
            ),
        )
    ).scalars().unique().all()
    for riesgo in criticos:
        if ya_notificado(db, regla.codigo, "riesgo", riesgo.id, dias=30):
            continue
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": riesgo.codigo, "nombre": riesgo.nombre,
            "criticidad": riesgo.criticidad_inherente.lower(),
            "score": f"{riesgo.score_inherente:g}",
            "responsable": riesgo.responsable or "sin asignar",
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="riesgo",
            entidad_id=riesgo.id,
            correo=destinatarios_de(regla, riesgo.correo_responsable),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_control_evaluacion_vencida(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    emitidas = 0
    from app.domain.models import Control

    pendientes = db.execute(
        select(Control).where(
            Control.activo == True,
            Control.fecha_proxima_evaluacion.is_not(None),
            Control.fecha_proxima_evaluacion < date.today(),
        )
    ).scalars().unique().all()
    for control in pendientes:
        if ya_notificado(db, regla.codigo, "control", control.id, dias=30):
            continue
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": control.codigo, "nombre": control.nombre,
            "fecha": f"{control.fecha_proxima_evaluacion:%d/%m/%Y}",
            "solidez": control.solidez, "efectividad": control.efectividad,
            "responsable": control.responsable or "sin asignar",
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="control",
            entidad_id=control.id,
            correo=destinatarios_de(regla, control.correo_responsable),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

def _evaluar_perdida_sobre_apetito(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    emitidas = 0
    from app.modules.apetito import service as apetito_svc

    estado = apetito_svc.consumo(db)
    if estado.get("declarado") and estado["estado"] != apetito_svc.DENTRO:
        # Se deduplica por año: un solo aviso por ejercicio cada treinta días
        if not ya_notificado(db, regla.codigo, "declaracion_apetito",
                             estado["anio"], dias=30):
            asunto, cuerpo = texto_del_aviso(regla, {
                "ejercicio": estado["anio"],
                "situacion": ("sobre la tolerancia"
                              if estado["estado"] == apetito_svc.SOBRE_TOLERANCIA
                              else "sobre el apetito"),
                "perdida": f"S/ {estado['perdida_acumulada']:,.2f}",
                "consumo": f"{estado['consumo_del_apetito_pct']:g}",
                "apetito": f"S/ {estado['apetito_soles']:,.2f}",
                "lectura": estado["lectura"],
            })
            emitir(
                db,
                titulo=asunto,
                mensaje=cuerpo,
                criticidad=criticidad,
                entidad="declaracion_apetito",
                entidad_id=estado["anio"],
                regla_codigo=regla.codigo,
            )
            emitidas += 1
    return emitidas

def _evaluar_evento_sin_causa_raiz(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    emitidas = 0
    from app.domain.models import EventoRiesgo

    corte = date.today() - timedelta(days=regla.dias_antelacion)
    pendientes = db.execute(
        select(EventoRiesgo).where(
            EventoRiesgo.causa_raiz.is_(None),
            EventoRiesgo.estado != "Cerrado",
            EventoRiesgo.fecha_descubrimiento.is_not(None),
            EventoRiesgo.fecha_descubrimiento <= corte,
        )
    ).scalars().unique().all()
    for evento in pendientes:
        if ya_notificado(db, regla.codigo, "evento_riesgo", evento.id, dias=30):
            continue
        dias = (date.today() - evento.fecha_descubrimiento).days
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": evento.codigo, "titulo": evento.titulo, "dias": dias,
            "perdida": f"S/ {evento.perdida_neta:,.2f}",
            "fecha": f"{evento.fecha_descubrimiento:%d/%m/%Y}",
            "responsable": getattr(evento, "responsable", None) or "sin asignar",
        })
        emitir(
            db,
            titulo=asunto,
            mensaje=cuerpo,
            criticidad=criticidad,
            entidad="evento_riesgo",
            entidad_id=evento.id,
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas

# ── Proyectos ───────────────────────────────────────────────────────────────
#
# Los tres avisos miran la CARTERA y no un campo declarado, igual que el avance del proyecto.
# El tercero es el que más vale: un proyecto vencido se ve solo en el tablero, pero uno que
# figura «En ejecución» y lleva mes y medio sin que ninguno de sus planes se mueva parece
# sano en el reporte al Comité y no lo está.


def _destinatario_proyecto(proyecto) -> str | None:
    """El correo de la cuenta vinculada, y si no el tecleado."""
    cuenta = getattr(proyecto, "responsable_cuenta", None)
    if cuenta is not None and cuenta.correo:
        return cuenta.correo
    return proyecto.correo_responsable


def _evaluar_proyecto_por_vencer(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    from app.domain.models import Proyecto

    limite = date.today() + timedelta(days=regla.dias_antelacion or 30)
    proximos = db.execute(
        select(Proyecto).where(
            Proyecto.fecha_cierre_real.is_(None),
            Proyecto.fecha_fin_prevista.is_not(None),
            Proyecto.fecha_fin_prevista >= date.today(),
            Proyecto.fecha_fin_prevista <= limite,
            Proyecto.estado.notin_(("Cerrado", "Cancelado")),
        )
    ).scalars().all()

    emitidas = 0
    for proyecto in proximos:
        if ya_notificado(db, regla.codigo, "proyecto", proyecto.id):
            continue
        faltan = (proyecto.fecha_fin_prevista - date.today()).days
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": proyecto.codigo, "accion": proyecto.nombre[:120],
            "responsable": proyecto.responsable_nombre or "sin asignar",
            "fecha": f"{proyecto.fecha_fin_prevista:%d/%m/%Y}",
            "dias": faltan, "avance": f"{proyecto.avance:g}",
        })
        emitir(
            db, titulo=asunto, mensaje=cuerpo, criticidad=criticidad,
            entidad="proyecto", entidad_id=proyecto.id,
            correo=destinatarios_de(regla, _destinatario_proyecto(proyecto)),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas


def _evaluar_proyecto_vencido(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    from app.domain.models import Proyecto

    vencidos = db.execute(
        select(Proyecto).where(
            Proyecto.fecha_cierre_real.is_(None),
            Proyecto.fecha_fin_prevista.is_not(None),
            Proyecto.fecha_fin_prevista < date.today(),
            Proyecto.estado.notin_(("Cerrado", "Cancelado")),
        )
    ).scalars().all()

    emitidas = 0
    for proyecto in vencidos:
        if ya_notificado(db, regla.codigo, "proyecto", proyecto.id):
            continue
        atraso = (date.today() - proyecto.fecha_fin_prevista).days
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": proyecto.codigo, "accion": proyecto.nombre[:120],
            "responsable": proyecto.responsable_nombre or "sin asignar",
            "fecha": f"{proyecto.fecha_fin_prevista:%d/%m/%Y}",
            "dias": atraso, "avance": f"{proyecto.avance:g}",
        })
        emitir(
            db, titulo=asunto, mensaje=cuerpo, criticidad=criticidad,
            entidad="proyecto", entidad_id=proyecto.id,
            correo=destinatarios_de(regla, _destinatario_proyecto(proyecto)),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas


def _evaluar_proyecto_sin_avance(
    db: Session, regla: ReglaNotificacion, criticidad: str
) -> int:
    """
    Proyecto en ejecución cuya cartera no se ha movido en el plazo de la regla.

    «Moverse» es que alguno de sus planes haya reportado avance. Un proyecto SIN planes no
    cuenta como detenido: está sin arrancar, que es otra cosa y merecería otro aviso; decir
    que se detuvo sería describirlo mal.
    """
    from app.domain.models import AvancePlan, Proyecto

    corte = date.today() - timedelta(days=regla.dias_antelacion or 45)
    en_curso = db.execute(
        select(Proyecto).where(Proyecto.estado == "En ejecución")
    ).scalars().all()

    emitidas = 0
    for proyecto in en_curso:
        vivos = [p for p in proyecto.planes if p.estado != "Desestimado"]
        if not vivos:
            continue
        ultimo = db.execute(
            select(func.max(AvancePlan.fecha)).where(
                AvancePlan.plan_id.in_([p.id for p in vivos])
            )
        ).scalar_one_or_none()
        # Sin ningún reporte, se mide desde que arrancó el proyecto.
        referencia = ultimo or proyecto.fecha_inicio
        if referencia is None or referencia > corte:
            continue
        if ya_notificado(db, regla.codigo, "proyecto", proyecto.id):
            continue
        quieto = (date.today() - referencia).days
        asunto, cuerpo = texto_del_aviso(regla, {
            "codigo": proyecto.codigo, "accion": proyecto.nombre[:120],
            "responsable": proyecto.responsable_nombre or "sin asignar",
            "fecha": f"{referencia:%d/%m/%Y}",
            "dias": quieto, "avance": f"{proyecto.avance:g}",
        })
        emitir(
            db, titulo=asunto, mensaje=cuerpo, criticidad=criticidad,
            entidad="proyecto", entidad_id=proyecto.id,
            correo=destinatarios_de(regla, _destinatario_proyecto(proyecto)),
            regla_codigo=regla.codigo,
        )
        emitidas += 1
    return emitidas


EVALUADORES: dict[str, Callable[[Session, ReglaNotificacion, str], int]] = {
    "permiso_por_vencer": _evaluar_permiso_por_vencer,
    "permiso_vencido": _evaluar_permiso_vencido,
    "plan_por_vencer": _evaluar_plan_por_vencer,
    "plan_vencido": _evaluar_plan_vencido,
    "proyecto_por_vencer": _evaluar_proyecto_por_vencer,
    "proyecto_vencido": _evaluar_proyecto_vencido,
    "proyecto_sin_avance": _evaluar_proyecto_sin_avance,
    "kri_en_rojo": _evaluar_kri_en_rojo,
    "kri_sin_medir": _evaluar_kri_sin_medir,
    "riesgo_reevaluacion_vencida": _evaluar_riesgo_reevaluacion_vencida,
    "riesgo_sin_controles": _evaluar_riesgo_sin_controles,
    "control_evaluacion_vencida": _evaluar_control_evaluacion_vencida,
    "perdida_sobre_apetito": _evaluar_perdida_sobre_apetito,
    "evento_sin_causa_raiz": _evaluar_evento_sin_causa_raiz,
}


def evaluar_reglas(db: Session, solo: str | None = None) -> dict[str, int]:
    """
    Recorre las reglas activas y emite los avisos que correspondan.

    Devuelve el conteo por regla. Es la función que ejecuta el vigilante periódico y que
    también se puede disparar a mano desde la API.
    """
    from app.modules.planes import service as planes

    planes.refrescar_vencidos(db)

    reglas = db.execute(
        select(ReglaNotificacion).where(ReglaNotificacion.activa == True)
    ).scalars().all()

    resultados: dict[str, int] = {}

    for regla in reglas:
        if solo and regla.codigo != solo:
            continue
        emitidas = 0
        criticidad = regla.plantilla or "Informativa"

        evaluador = EVALUADORES.get(regla.disparador)
        if evaluador is not None:
            emitidas = evaluador(db, regla, criticidad)
        else:
            # Una regla con un disparador que nadie evalúa no debe pasar en silencio: el
            # vigilante la recorrería cada hora sin hacer nada y nadie se enteraría.
            log.warning(
                "La regla «%s» tiene el disparador «%s», que no tiene evaluador registrado. "
                "No se emitió ningún aviso por ella.",
                regla.codigo, regla.disparador,
            )

        regla.ultima_ejecucion = ahora()
        db.add(regla)
        resultados[regla.codigo] = emitidas

    db.commit()
    total = sum(resultados.values())
    if total:
        log.info("Vigilancia: %s aviso(s) emitido(s) — %s", total, resultados)
    return resultados


def purgar_leidas(db: Session, dias: int = 90) -> int:
    """Elimina notificaciones leídas con más de `dias` de antigüedad."""
    corte = ahora() - timedelta(days=dias)
    antiguas = db.execute(
        select(Notificacion).where(
            Notificacion.leida == True, Notificacion.creado_en < corte
        )
    ).scalars().all()
    for notificacion in antiguas:
        db.delete(notificacion)
    if antiguas:
        db.commit()
    return len(antiguas)
