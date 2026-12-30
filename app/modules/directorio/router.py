"""
Rutas del directorio corporativo.

Dos bloques con públicos distintos:

  /api/directorio/…    administración de la conexión. Exige sesión y permiso.
  /api/auth/entra/…    el ingreso con Microsoft. Sin sesión, por definición: son las rutas
                       que usa quien todavía no ha entrado.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import urllib.parse
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.deps import DbSession, requiere
from app.core.tasa import LimitePorOrigen
from app.core.red import ip_de_origen
from app.domain.models import Usuario
from app.modules.auth import service as auth_svc
from app.modules.directorio import graph, service as svc
from app.modules.directorio.graph import ErrorDirectorio

log = logging.getLogger("sgr.directorio")

router = APIRouter(prefix="/api/directorio", tags=["Directorio corporativo"])
acceso = APIRouter(prefix="/api/auth/entra", tags=["Acceso"])

# El ingreso con Microsoft es una ruta pública que dispara llamadas salientes. Sin un límite,
# alguien podría usarla para golpear a Entra desde este servidor.
LIMITE_SSO = LimitePorOrigen(maximo=40, ventana_segundos=300, nombre="sso")


def _ip(request: Request) -> str | None:
    # Dirección fiable de origen (toma el salto de confianza de X-Forwarded-For, no el
    # elemento izquierdo falsificable). Ver app/core/red.py.
    return ip_de_origen(request)


def _traducir(exc: ErrorDirectorio) -> HTTPException:
    """Un fallo del directorio, con la forma de error que la interfaz ya sabe pintar."""
    return HTTPException(
        status.HTTP_502_BAD_GATEWAY if exc.codigo >= 500 or exc.codigo == 0
        else status.HTTP_400_BAD_REQUEST,
        {"error": exc.mensaje, "detalles": exc.detalles},
    )


def _direccion_de_retorno(request: Request) -> str:
    """
    La dirección a la que Entra devuelve el navegador.

    Tiene que coincidir carácter por carácter con la registrada en el portal de Azure, así que
    se calcula en un solo sitio y se usa igual en la ida y en el canje. Si la entidad la fijó
    en el .env, manda esa: detrás de un proxy inverso, lo que este servidor cree que es su
    propia dirección no siempre es la que ve el navegador.
    """
    if settings.ENTRA_REDIRECT_URI:
        return settings.ENTRA_REDIRECT_URI

    esquema = request.url.scheme
    if settings.PROXY_CONFIABLE:
        esquema = request.headers.get("X-Forwarded-Proto", esquema).split(",")[0].strip()
    anfitrion = request.headers.get("Host") or request.url.netloc
    return f"{esquema}://{anfitrion}/api/auth/entra/retorno"


# ═════════════════════════════════════════════════════════════════════════════
# Administración de la conexión
# ═════════════════════════════════════════════════════════════════════════════


class ConfiguracionEntrada(BaseModel):
    habilitado: bool | None = None
    sso: bool | None = None
    tenant_id: str | None = Field(default=None, max_length=80)
    client_id: str | None = Field(default=None, max_length=80)
    grupo_id: str | None = Field(default=None, max_length=80)
    grupo_nombre: str | None = Field(default=None, max_length=160)
    area_id: int | None = None
    al_salir: str | None = None
    alta_en_ingreso: bool | None = None
    actualizar_datos: bool | None = None
    exigir_segundo_factor: bool | None = None
    # Se declara para poder RECHAZARLO con un mensaje que explique por qué, en lugar de que
    # Pydantic lo descarte en silencio y quien lo escribió crea que quedó guardado.
    client_secret: str | None = None


class VinculoEntrada(BaseModel):
    entra_oid: str = Field(min_length=1, max_length=64)


class DesvinculoEntrada(BaseModel):
    clave_nueva: str = Field(min_length=8, max_length=200)


@router.get("/estado", summary="Estado de la conexión con Entra ID")
def ver_estado(db: DbSession, _: Usuario = Depends(requiere("usuario:ver"))) -> dict:
    return svc.estado(db)


@router.put("/configuracion", summary="Ajustar la conexión con Entra ID")
def guardar(
    datos: ConfiguracionEntrada,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    svc.guardar_configuracion(db, datos.model_dump(exclude_unset=True), autor)
    return svc.estado(db)


@router.post("/probar", summary="Comprobar la conexión y el grupo")
def probar(
    db: DbSession, autor: Usuario = Depends(requiere("usuario:administrar"))
) -> dict:
    """
    Autentica contra Entra, lee el grupo y cuenta sus miembros. No escribe nada.

    Es el primer botón que se pulsa al configurar, y está pensado para que el diagnóstico salga
    de acá y no de un error a mitad de una sincronización.
    """
    cfg = svc.configuracion(db)
    faltan = svc.estado(db)["faltan"]
    if faltan:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"error": "Falta configuración para poder probar.", "detalles": faltan},
        )

    try:
        # Se descarta el testigo guardado antes de probar: probar con uno viejo mediría el
        # estado de hace una hora, y quien pulsa este botón casi siempre acaba de cambiar algo
        # en el portal.
        graph.limpiar_cache()
        permisos = graph.permisos_del_testigo(cfg)
        datos_grupo = graph.grupo(cfg, cfg["grupo_id"])
        personas = graph.miembros_del_grupo(cfg, cfg["grupo_id"])
    except ErrorDirectorio as exc:
        # Si falló, lo que Entra puso en el testigo es EL dato que resuelve el diagnóstico:
        # dice si el consentimiento llegó de verdad, más allá de lo que pinte el portal.
        try:
            concedidos = graph.permisos_del_testigo(cfg)
        except ErrorDirectorio:
            concedidos = []
        faltantes = [p for p in graph.PERMISOS_REQUERIDOS if p not in concedidos]
        detalle = list(exc.detalles)
        if concedidos:
            detalle.append(
                "El testigo que Entra acaba de emitir trae estos permisos: "
                + ", ".join(concedidos) + "."
            )
        else:
            detalle.append(
                "El testigo que Entra acaba de emitir NO trae ningún permiso de aplicación. "
                "El consentimiento no ha llegado, aunque el portal lo muestre concedido."
            )
        if faltantes:
            detalle.append("Falta, del tipo APLICACIÓN: " + ", ".join(faltantes) + ".")
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {"error": exc.mensaje, "detalles": detalle},
        ) from exc

    # Se anota el nombre del grupo para poder mostrarlo sin volver a preguntar a Azure. Lo
    # firma quien pulsó el botón: un asiento de auditoría sin autor no sirve para reconstruir
    # quién cambió qué.
    nombre = datos_grupo.get("displayName") or ""
    if nombre:
        svc.guardar_configuracion(db, {"grupo_nombre": nombre}, autor=autor)

    habilitadas = sum(1 for p in personas if p.get("accountEnabled") is not False)
    return {
        "conexion": "correcta",
        "permisos_del_testigo": permisos,
        "grupo": {
            "id": datos_grupo.get("id"),
            "nombre": nombre,
            "descripcion": datos_grupo.get("description"),
        },
        "miembros": len(personas),
        "miembros_habilitados": habilitadas,
        "muestra": [
            {
                "nombre": p.get("displayName"),
                "upn": p.get("userPrincipalName"),
                "usuario_propuesto": svc.nombre_de_usuario(p),
                "habilitada": p.get("accountEnabled") is not False,
            }
            for p in personas[:10]
        ],
        "aviso": (
            "Solo se leyeron los miembros de este grupo. El sistema no consulta el resto del "
            "inquilino en ningún momento."
        ),
    }


@router.get("/grupos", summary="Buscar un grupo por nombre")
def buscar_grupos(
    texto: str, db: DbSession, _: Usuario = Depends(requiere("usuario:administrar"))
) -> dict:
    """Evita tener que copiar a mano un identificador de treinta y seis caracteres."""
    cfg = svc.configuracion(db)
    if not (cfg["tenant_id"] and cfg["client_id"] and cfg["client_secret"]):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "Primero hay que configurar el inquilino, la aplicación y el secreto.",
                "detalles": ["Sin credenciales no se puede consultar el directorio."],
            },
        )
    try:
        grupos = graph.buscar_grupos(cfg, texto)
    except ErrorDirectorio as exc:
        raise _traducir(exc) from exc
    return {"grupos": grupos}


@router.get("/diagnostico", summary="Por qué una persona entra o no entra")
def diagnostico(
    cuenta: str, db: DbSession, _: Usuario = Depends(requiere("usuario:administrar"))
) -> dict:
    """
    Responde la pregunta que de verdad se hace cuando alguien no puede entrar: **por qué**.

    El mensaje que ve la persona en la pantalla de ingreso tiene que ser parco —no puede
    nombrar el grupo ni decir si esa cuenta existe, porque quien lo lee todavía no se ha
    acreditado—, y eso lo vuelve inútil para diagnosticar. Esta ruta es la contraparte: la ve
    solo un administrador con sesión, y dice todo.

    Distingue las tres causas que producen el mismo síntoma: la persona no está en el grupo,
    el grupo configurado no es el que se cree, o el grupo tiene la pertenencia oculta y
    Microsoft omite la respuesta en silencio.
    """
    cfg = svc.configuracion(db)
    faltan = svc.estado(db)["faltan"]
    if faltan:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"error": "La conexión está incompleta.", "detalles": faltan},
        )

    buscada = (cuenta or "").strip().lower()
    if not buscada:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Indica el correo o el nombre de usuario corporativo de la persona.",
        )

    try:
        datos_grupo = graph.grupo(cfg, cfg["grupo_id"])
        personas = graph.miembros_del_grupo(cfg, cfg["grupo_id"])
    except ErrorDirectorio as exc:
        raise _traducir(exc) from exc

    def coincide(p: dict) -> bool:
        campos = [
            (p.get("userPrincipalName") or "").lower(),
            (p.get("mail") or "").lower(),
            svc.nombre_de_usuario(p).lower(),
        ]
        return buscada in campos or any(c.split("@")[0] == buscada for c in campos if c)

    encontrada = next((p for p in personas if coincide(p)), None)
    oculto = str(datos_grupo.get("visibility") or "").lower() == "hiddenmembership"

    conclusiones: list[str] = []
    if encontrada is None:
        conclusiones.append(
            f"«{cuenta}» NO aparece entre los {len(personas)} miembro(s) del grupo "
            f"«{datos_grupo.get('displayName') or cfg['grupo_id']}»."
        )
        conclusiones.append(
            "Antes de agregarla al grupo, confirma que el grupo configurado sea el correcto: "
            f"el sistema está leyendo el grupo «{datos_grupo.get('displayName')}», con "
            f"identificador {cfg['grupo_id']}. Si ese no es el grupo que preparaste, el "
            "problema es la configuración y no la persona."
        )
        if len(personas) == 0:
            conclusiones.append(
                "El grupo no tiene ningún miembro. Con un grupo vacío, nadie puede entrar por "
                "Microsoft: es el síntoma habitual de haber configurado el identificador de "
                "otro grupo."
            )
    else:
        habilitada = encontrada.get("accountEnabled") is not False
        conclusiones.append(
            f"«{encontrada.get('displayName')}» SÍ está en el grupo "
            f"«{datos_grupo.get('displayName')}»."
        )
        if not habilitada:
            conclusiones.append(
                "Pero su cuenta está deshabilitada en Entra ID, así que Microsoft no la dejará "
                "acreditarse. Eso se corrige en Azure, no acá."
            )
        else:
            conclusiones.append("Debería poder entrar con «Entrar con Microsoft».")

    if oculto:
        conclusiones.append(
            "ATENCIÓN: este grupo tiene la pertenencia OCULTA. Microsoft omite esos grupos al "
            "comprobar la pertenencia de una persona, sin devolver ningún error, salvo que la "
            "aplicación tenga además el permiso de aplicación Member.Read.Hidden. Concédelo en "
            "el portal si quieres que el ingreso funcione de forma fiable."
        )

    local = None
    if encontrada is not None:
        from sqlalchemy import func as _f, select as _s
        from app.domain.models import Usuario as _U
        propuesto = svc.nombre_de_usuario(encontrada)
        fila = db.execute(
            _s(_U).where(_f.lower(_U.usuario) == propuesto.lower())
        ).scalars().first()
        if fila is not None:
            local = {
                "usuario": fila.usuario, "activo": fila.activo, "origen": fila.origen,
                "vinculada": bool(fila.entra_oid),
                "perfiles": [r.nombre for r in fila.roles],
            }
            if not fila.activo:
                conclusiones.append(
                    f"Su cuenta en el SGR («{fila.usuario}») está DESACTIVADA. Reactívala en "
                    "Usuarios o sincroniza el directorio."
                )
            elif not fila.roles:
                conclusiones.append(
                    f"Su cuenta en el SGR («{fila.usuario}») existe pero no tiene ningún "
                    "perfil: entrará y no verá ninguna pantalla hasta que le asignes uno."
                )

    return {
        "buscada": cuenta,
        "grupo": {
            "id": cfg["grupo_id"],
            "nombre": datos_grupo.get("displayName"),
            "miembros": len(personas),
            "pertenencia_oculta": oculto,
        },
        "en_el_grupo": encontrada is not None,
        "persona": {
            "nombre": encontrada.get("displayName"),
            "upn": encontrada.get("userPrincipalName"),
            "habilitada_en_azure": encontrada.get("accountEnabled") is not False,
            "usuario_propuesto": svc.nombre_de_usuario(encontrada),
        } if encontrada else None,
        "cuenta_en_el_sgr": local,
        "conclusiones": conclusiones,
    }


@router.get("/vista-previa", summary="Ver qué haría la sincronización")
def previa(db: DbSession, _: Usuario = Depends(requiere("usuario:administrar"))) -> dict:
    try:
        return svc.vista_previa(db)
    except ErrorDirectorio as exc:
        raise _traducir(exc) from exc


@router.post("/sincronizar", summary="Sincronizar las cuentas del grupo")
def sincronizar(
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    try:
        return svc.sincronizar(db, autor=autor, origen_ip=_ip(request))
    except ErrorDirectorio as exc:
        raise _traducir(exc) from exc


@router.post("/usuarios/{usuario_id}/vincular", summary="Vincular una cuenta a Entra ID")
def vincular(
    usuario_id: int,
    datos: VinculoEntrada,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    usuario = svc.vincular(db, usuario_id, datos.entra_oid, autor)
    return {
        "mensaje": f"«{usuario.usuario}» entra ahora con su cuenta corporativa.",
        "usuario": usuario.usuario,
        "origen": usuario.origen,
    }


@router.post("/usuarios/{usuario_id}/desvincular", summary="Devolver una cuenta a local")
def desvincular(
    usuario_id: int,
    datos: DesvinculoEntrada,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    usuario = svc.desvincular(db, usuario_id, datos.clave_nueva, autor)
    return {
        "mensaje": (
            f"«{usuario.usuario}» vuelve a ser una cuenta local. Debe cambiar la contraseña "
            "en su primer ingreso."
        ),
        "usuario": usuario.usuario,
        "origen": usuario.origen,
    }


# ═════════════════════════════════════════════════════════════════════════════
# Ingreso con la cuenta corporativa
# ═════════════════════════════════════════════════════════════════════════════


@acceso.get("/estado", summary="Si la pantalla de ingreso debe ofrecer Microsoft")
def estado_sso(db: DbSession) -> dict:
    """
    Ruta pública, deliberadamente parca.

    Solo dice si el botón se muestra. No revela el inquilino, ni la aplicación, ni el grupo:
    quien no ha entrado todavía no tiene por qué saber cómo se llama el grupo de acceso de la
    entidad, y esos datos ayudarían a preparar un intento de suplantación.
    """
    cfg = svc.configuracion(db)
    listo = bool(
        cfg["sso"] and cfg["tenant_id"] and cfg["client_id"]
        and cfg["client_secret"] and cfg["grupo_id"]
    )
    return {"habilitado": listo, "etiqueta": "Entrar con Microsoft"}


@acceso.get("/inicio", summary="Empezar el ingreso con Microsoft")
def inicio(request: Request, db: DbSession) -> Any:
    cfg = svc.configuracion(db)
    if not (cfg["sso"] and cfg["tenant_id"] and cfg["client_id"] and cfg["grupo_id"]):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "El ingreso con Microsoft no está configurado.",
                "detalles": ["Ingresa con tu usuario y contraseña del sistema."],
            },
        )

    LIMITE_SSO.registrar(_ip(request))

    # PKCE: se manda el resumen del verificador y solo al canjear el código se revela el
    # verificador. Aunque alguien se hiciera con el código en la vuelta del navegador, sin el
    # verificador no puede cambiarlo por un testigo.
    verificador = secrets.token_urlsafe(64)
    desafio = base64.urlsafe_b64encode(
        hashlib.sha256(verificador.encode()).digest()
    ).decode().rstrip("=")
    nonce = secrets.token_urlsafe(24)
    retorno = _direccion_de_retorno(request)

    estado_ = svc.PENDIENTES.abrir(
        {"verificador": verificador, "nonce": nonce, "retorno": retorno}
    )

    return RedirectResponse(
        graph.url_de_autorizacion(
            cfg, estado=estado_, nonce=nonce, desafio=desafio, retorno=retorno
        ),
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
    )


def _volver_con_error(mensaje: str, detalles: list[str] | None = None) -> RedirectResponse:
    """
    Devuelve el navegador a la pantalla de ingreso con el motivo a la vista.

    Va en la dirección y no en el cuerpo porque esto es una redirección del navegador y no una
    llamada de la interfaz: no hay JavaScript esperando una respuesta. La interfaz lo lee al
    cargar y limpia la barra de direcciones enseguida.
    """
    parametros = {"acceso": "fallo", "motivo": mensaje}
    if detalles:
        parametros["detalle"] = " ".join(detalles)[:400]
    return RedirectResponse(
        f"/?{urllib.parse.urlencode(parametros)}", status_code=status.HTTP_303_SEE_OTHER
    )


@acceso.get("/retorno", summary="Vuelta de Microsoft tras acreditarse")
def retorno(
    request: Request,
    db: DbSession,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> Any:
    if error:
        log.info("Entra devolvió un error en el ingreso: %s", error)
        return _volver_con_error(
            "Microsoft no completó el ingreso.",
            [(error_description or error).splitlines()[0]],
        )

    pendiente = svc.PENDIENTES.consumir(state or "")
    if pendiente is None:
        # Sin `state` válido no se sigue. Es lo que impide que alguien induzca a un navegador
        # ajeno a completar un ingreso que él empezó, y también lo que corta el reintento de
        # una vuelta ya usada.
        return _volver_con_error(
            "El intento de ingreso caducó o no corresponde a esta ventana.",
            ["Vuelve a pulsar «Entrar con Microsoft» desde la pantalla de ingreso."],
        )

    cfg = svc.configuracion(db)

    try:
        testigos = graph.canjear_codigo(
            cfg, codigo=code or "", verificador=pendiente["verificador"],
            retorno=pendiente["retorno"],
        )
        reclamos = graph.reclamos_del_id_token(testigos.get("id_token", ""))
        svc.validar_reclamos(cfg, reclamos, pendiente["nonce"])
        usuario = svc.resolver_usuario(db, cfg, reclamos)
    except ErrorDirectorio as exc:
        log.info("Ingreso con Microsoft rechazado: %s", exc.mensaje)
        return _volver_con_error(exc.mensaje, exc.detalles)

    # Si la cuenta tiene segundo factor configurado ACÁ y la entidad decidió exigirlo, el
    # ingreso no termina todavía: se entrega el mismo testigo de un solo uso que usa el
    # ingreso con contraseña, y la interfaz pide el código.
    from app.modules.mfa import service as mfa_svc

    if cfg["exigir_segundo_factor"] and mfa_svc.exige_segundo_factor(db, usuario):
        testigo = mfa_svc.PENDIENTES.abrir(usuario.id)
        return RedirectResponse(
            f"/?{urllib.parse.urlencode({'acceso': 'segundo-factor', 'testigo': testigo})}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    _, token, sesion = auth_svc.emitir_sesion(
        db, usuario, ip=_ip(request), agente=request.headers.get("User-Agent"),
        via_directorio=True,
    )

    respuesta = RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
    respuesta.set_cookie(
        "sgr_sesion",
        token,
        httponly=True,
        samesite="lax",
        secure=settings.COOKIE_SECURE,
        max_age=settings.TOKEN_MINUTES * 60,
        path="/",
    )
    return respuesta
