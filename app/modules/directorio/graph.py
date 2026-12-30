"""
Cliente de Microsoft Entra ID y Microsoft Graph.

Está escrito sobre la biblioteca estándar —`urllib` y `ssl`— y no sobre MSAL ni un cliente HTTP
de terceros. La razón es la misma que explica el `requirements.txt` de este sistema: cada
dependencia nueva es una pieza que hay que auditar, actualizar y justificar ante el área de
seguridad de una entidad supervisada, y lo que se necesita de Entra son cuatro llamadas HTTP con
respuesta JSON. MSAL resuelve escenarios —caché distribuida, autenticación por certificado,
flujos delegados en agente— que este sistema no usa.

Lo que sí se hace con cuidado:

*Se verifica el certificado del servidor.* `ssl.create_default_context()` valida cadena y
nombre contra el almacén del sistema operativo. Sin eso, cualquiera en la red podría hacerse
pasar por Microsoft y quedarse con el secreto de la aplicación.

*El secreto nunca sale en un registro ni en un mensaje de error.* Los errores que llegan a la
interfaz llevan el código y el texto de Microsoft, jamás el cuerpo de la petición.

*El testigo de aplicación se guarda en memoria hasta poco antes de vencer.* Pedir uno nuevo en
cada llamada multiplicaría por dos el tráfico contra Entra sin ganar nada, porque el testigo
vale una hora.
"""
from __future__ import annotations

import base64
import json
import logging
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("sgr.directorio")

_CONTEXTO_TLS = ssl.create_default_context()

# Permisos de aplicación que la sincronización necesita en el portal de Azure. Se listan acá
# para poder citarlos textualmente cuando Microsoft responde 403, que es el error más frecuente
# de una puesta en marcha: la aplicación está bien creada pero le falta el consentimiento.
PERMISOS_REQUERIDOS = ("GroupMember.Read.All", "User.Read.All")

# Permiso adicional, solo si se envía el correo por Graph en lugar de por SMTP.
PERMISO_CORREO = "Mail.Send"

# Campos que se piden de cada persona. Se enumeran en lugar de traer el objeto completo: el
# directorio de una entidad contiene teléfonos, ubicaciones y atributos de extensión que este
# sistema no usa y que no tiene por qué copiar a su base de datos. Pedir menos es tratar menos
# datos personales, y eso se sostiene mejor ante una revisión de protección de datos.
CAMPOS_PERSONA = (
    "id", "displayName", "userPrincipalName", "mail", "jobTitle", "department", "accountEnabled"
)


class ErrorDirectorio(Exception):
    """
    Fallo al hablar con Entra ID o con Graph, ya traducido a algo que una persona entiende.

    Los errores de Microsoft son precisos pero opacos: «AADSTS7000215» no le dice nada a quien
    está configurando la conexión un martes por la tarde. Se conserva el código original para
    la pista de auditoría y se antepone una frase que diga qué revisar.
    """

    def __init__(self, mensaje: str, detalles: list[str] | None = None, codigo: int = 0) -> None:
        self.mensaje = mensaje
        self.detalles = detalles or []
        self.codigo = codigo
        super().__init__(mensaje)


# ─────────────────────────────────────────────────────────────────────────────
# Transporte
# ─────────────────────────────────────────────────────────────────────────────


def _pedir(
    url: str,
    *,
    metodo: str = "GET",
    cabeceras: dict[str, str] | None = None,
    formulario: dict[str, str] | None = None,
    json_cuerpo: dict | None = None,
    espera: int = 25,
) -> dict:
    """
    Una petición HTTP con respuesta JSON. Traduce cualquier fallo a `ErrorDirectorio`.

    Se separa en su propia función para que el manejo de errores —que es la mitad del trabajo
    real de hablar con un servicio ajeno— esté escrito una sola vez.
    """
    datos: bytes | None = None
    cabeceras = dict(cabeceras or {})

    if formulario is not None:
        datos = urllib.parse.urlencode(formulario).encode()
        cabeceras["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_cuerpo is not None:
        datos = json.dumps(json_cuerpo).encode()
        cabeceras["Content-Type"] = "application/json"

    cabeceras.setdefault("Accept", "application/json")

    peticion = urllib.request.Request(url, data=datos, headers=cabeceras, method=metodo)

    try:
        with urllib.request.urlopen(peticion, timeout=espera, context=_CONTEXTO_TLS) as r:
            cuerpo = r.read().decode("utf-8") or "{}"
            return json.loads(cuerpo)

    except urllib.error.HTTPError as exc:
        crudo = ""
        try:
            crudo = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            pass
        raise _traducir_http(exc.code, crudo, url) from exc

    except urllib.error.URLError as exc:
        motivo = str(getattr(exc, "reason", exc))
        raise ErrorDirectorio(
            "No se pudo alcanzar a Microsoft.",
            [
                f"El servidor no respondió: {motivo}.",
                "Revisa que este equipo tenga salida a Internet y que el cortafuegos "
                "permita el tráfico HTTPS hacia login.microsoftonline.com y "
                "graph.microsoft.com.",
                "Si la entidad sale por un proxy, configúralo en las variables de entorno "
                "HTTPS_PROXY y NO_PROXY antes de arrancar el sistema.",
            ],
        ) from exc

    except json.JSONDecodeError as exc:
        raise ErrorDirectorio(
            "Microsoft respondió algo que no es JSON.",
            ["Suele indicar un portal cautivo o un proxy que intercepta la conexión."],
        ) from exc


def _traducir_http(codigo: int, crudo: str, url: str = "") -> ErrorDirectorio:
    """Convierte la respuesta de error de Entra o Graph en un mensaje accionable."""
    cuerpo: dict = {}
    try:
        cuerpo = json.loads(crudo) if crudo else {}
    except json.JSONDecodeError:
        cuerpo = {}

    # Entra devuelve {error, error_description}; Graph devuelve {error:{code, message}}
    error_graph = cuerpo.get("error") if isinstance(cuerpo.get("error"), dict) else None
    clave = (error_graph or {}).get("code") or cuerpo.get("error") or ""
    texto = (
        (error_graph or {}).get("message")
        or cuerpo.get("error_description")
        or crudo[:400]
        or "sin detalle"
    )
    # La descripción de Entra trae varias líneas con marcas de tiempo y de correlación; la
    # primera es la que explica el problema.
    primera = texto.strip().splitlines()[0] if texto else ""

    if codigo == 401:
        return ErrorDirectorio(
            "Microsoft rechazó las credenciales de la aplicación.",
            [
                primera,
                "Revisa el identificador de aplicación y, sobre todo, el secreto: los "
                "secretos de Entra vencen, y uno vencido da exactamente este error.",
                "El secreto se configura en el archivo .env, en ENTRA_CLIENT_SECRET, y hay "
                "que reiniciar el sistema después de cambiarlo.",
            ],
            codigo,
        )

    if codigo == 403:
        # El envío de correo y la lectura del directorio comparten este intérprete, pero
        # fallan por permisos DISTINTOS. Decirle a alguien que no puede «leer el directorio»
        # cuando lo que falló fue un envío lo manda a revisar los permisos equivocados.
        es_envio = "sendmail" in (url or "").lower()
        if es_envio:
            return ErrorDirectorio(
                "La aplicación se autenticó, pero no tiene permiso para enviar correo.",
                [
                    primera,
                    f"Falta «{PERMISO_CORREO}», del tipo APLICACIÓN (no «Delegada»), en "
                    "Registros de aplicaciones → tu aplicación → Permisos de API, con "
                    "«Conceder consentimiento del administrador» pulsado. Es un permiso "
                    "APARTE de los del directorio: los que ya concediste no autorizan a "
                    "enviar.",
                    "Si el permiso ya está concedido, revisa la directiva de acceso de "
                    "Exchange: «Access is denied» es lo que devuelve cuando el buzón "
                    "remitente NO pertenece al grupo que la directiva autoriza. El comando "
                    "para comprobarlo está en MANUAL_CORREO.md.",
                    "Una directiva recién creada tarda hasta una hora en propagarse.",
                ],
                codigo,
            )
        return ErrorDirectorio(
            "La aplicación se autenticó, pero no tiene permiso para leer el directorio.",
            [
                primera,
                "Si en el portal los permisos YA figuran concedidos, espera dos o tres "
                "minutos: Entra tarda en propagar un consentimiento recién dado. El sistema "
                "ya pidió un testigo nuevo antes de mostrarte esto, así que no hace falta "
                "reiniciar nada.",
                "Si el problema sigue, en Registros de aplicaciones → tu aplicación → "
                "Permisos de API tienen que estar, del tipo APLICACIÓN (no «Delegada»), "
                f"{' y '.join(PERMISOS_REQUERIDOS)}, y pulsado «Conceder consentimiento del "
                "administrador».",
                "Los permisos delegados NO sirven acá: la sincronización corre sin nadie "
                "delante, y un permiso delegado solo aplica cuando hay una persona con "
                "sesión iniciada.",
                "«Probar conexión» te dice qué permisos trae realmente el testigo, que es lo "
                "que Entra está aplicando de verdad.",
            ],
            codigo,
        )

    if codigo == 404:
        return ErrorDirectorio(
            "Microsoft no encontró lo que se le pidió.",
            [
                primera,
                "Si estabas probando la conexión, lo más probable es que el identificador "
                "del grupo no corresponda a un grupo de este inquilino.",
            ],
            codigo,
        )

    if codigo == 429:
        return ErrorDirectorio(
            "Microsoft está limitando la cantidad de consultas.",
            [
                primera,
                "Espera unos minutos y vuelve a sincronizar. No hace falta cambiar nada.",
            ],
            codigo,
        )

    return ErrorDirectorio(
        f"Microsoft respondió con un error {codigo}.",
        [primera] + ([f"Código: {clave}."] if clave else []),
        codigo,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Testigo de aplicación (flujo de credenciales de cliente)
# ─────────────────────────────────────────────────────────────────────────────

_testigos: dict[tuple[str, str], tuple[str, float]] = {}
_candado = threading.Lock()


def limpiar_cache() -> None:
    """Olvida los testigos guardados. Se usa al cambiar la configuración y en las pruebas."""
    with _candado:
        _testigos.clear()


def token_de_aplicacion(cfg: dict) -> str:
    """
    Testigo con el que el sistema habla consigo mismo ante Graph, sin ninguna persona detrás.

    Es el flujo de «credenciales de cliente»: la aplicación se identifica con su secreto y
    obtiene permiso para leer el directorio. Es lo que permite sincronizar de madrugada, sin
    que nadie haya iniciado sesión.
    """
    clave = (cfg["tenant_id"], cfg["client_id"])
    with _candado:
        guardado = _testigos.get(clave)
        if guardado and guardado[1] > time.time():
            return guardado[0]

    if not cfg.get("client_secret"):
        raise ErrorDirectorio(
            "Falta el secreto de la aplicación.",
            [
                "Escribe ENTRA_CLIENT_SECRET en el archivo .env del servidor y reinicia el "
                "sistema.",
                "El secreto no se guarda en la base de datos a propósito: así no viaja en los "
                "respaldos ni en las copias que se llevan a un entorno de pruebas.",
            ],
        )

    respuesta = _pedir(
        f"{cfg['autoridad']}/{cfg['tenant_id']}/oauth2/v2.0/token",
        metodo="POST",
        formulario={
            "grant_type": "client_credentials",
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            # «.default» pide los permisos de aplicación que ya tienen consentimiento, que es
            # exactamente lo que se quiere: el alcance lo define el administrador en el portal
            # y no una cadena escrita acá, que podría pedir de más.
            "scope": f"{_raiz_graph(cfg)}/.default",
        },
        espera=cfg["espera"],
    )

    testigo = respuesta.get("access_token")
    if not testigo:
        raise ErrorDirectorio(
            "Entra ID no devolvió un testigo de acceso.",
            ["Revisa el identificador de inquilino y el de aplicación."],
        )

    # Se descuenta un minuto del vencimiento: una sincronización larga no debe quedarse a
    # medias porque el testigo caducó entre la primera página de resultados y la última.
    vence = time.time() + max(int(respuesta.get("expires_in", 3600)) - 60, 30)
    with _candado:
        _testigos[clave] = (testigo, vence)
    return testigo


def _raiz_graph(cfg: dict) -> str:
    """«https://graph.microsoft.com» a partir de la URL con versión de la configuración."""
    partes = urllib.parse.urlsplit(cfg["graph"])
    return f"{partes.scheme}://{partes.netloc}"


def permisos_del_testigo(cfg: dict) -> list[str]:
    """
    Los permisos que Entra puso DENTRO del testigo, según el propio testigo.

    Es el único dato que zanja la discusión más frecuente de una puesta en marcha: el portal
    muestra los permisos en verde, la aplicación recibe 403, y no hay forma de saber cuál de
    las dos cosas mira uno mal. El testigo lleva la respuesta en su reclamo `roles`. Si el
    permiso no está ahí, no está concedido —o el testigo se emitió antes de concederlo—, por
    mucho que el portal lo pinte otorgado.

    Se lee el testigo propio, emitido para esta misma aplicación segundos antes y recibido por
    TLS directo desde Entra. No se verifica la firma por la misma razón que en
    `reclamos_del_id_token`, y acá con menos consecuencia todavía: el valor es informativo y no
    autoriza nada.
    """
    return list(reclamos_del_id_token(token_de_aplicacion(cfg)).get("roles") or [])


def _reintentando(cfg: dict, llamada) -> dict:
    """
    Ejecuta una llamada a Graph y, si la rechazan, la repite UNA vez con un testigo nuevo.

    Existe por un caso concreto que ocurre en toda instalación: alguien prueba la conexión
    antes de conceder el consentimiento en el portal, el testigo sin permisos queda guardado
    hasta una hora, y a partir de ahí el sistema responde 403 aunque el administrador ya haya
    concedido todo. El síntoma —«ya di los permisos y sigue fallando»— no apunta a la causa
    por ningún lado, y la única salida era reiniciar el servicio.

    El mismo reintento cubre el resto de motivos por los que un testigo válido deja de serlo a
    mitad de vida: consentimiento revocado y vuelto a dar, secreto rotado, permisos ampliados.

    Se reintenta UNA sola vez y solo ante 401 o 403. Si el segundo intento también falla, el
    problema no es el testigo y el error debe llegar tal cual a quien lo tiene que resolver.
    """
    try:
        return llamada(token_de_aplicacion(cfg))
    except ErrorDirectorio as exc:
        if exc.codigo not in (401, 403):
            raise
        log.info(
            "Graph rechazó el testigo guardado (HTTP %s). Se pide uno nuevo y se reintenta.",
            exc.codigo,
        )
        limpiar_cache()
        return llamada(token_de_aplicacion(cfg))


# ─────────────────────────────────────────────────────────────────────────────
# Consultas al directorio
# ─────────────────────────────────────────────────────────────────────────────


def _graph(cfg: dict, ruta: str, params: dict[str, str] | None = None) -> dict:
    url = f"{cfg['graph'].rstrip('/')}/{ruta.lstrip('/')}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    return _reintentando(cfg, lambda testigo: _pedir(
        url, cabeceras={"Authorization": f"Bearer {testigo}"}, espera=cfg["espera"],
    ))


def grupo(cfg: dict, grupo_id: str) -> dict:
    """Los datos del grupo: sirve para confirmar que el identificador es el correcto."""
    return _graph(
        cfg, f"/groups/{urllib.parse.quote(grupo_id)}",
        # «visibility» es el campo que delata un grupo de pertenencia oculta, que es la
        # causa más silenciosa de un ingreso rechazado sobre alguien que sí está dentro.
        {"$select": "id,displayName,description,mail,groupTypes,visibility"},
    )


def buscar_grupos(cfg: dict, texto: str, tope: int = 20) -> list[dict]:
    """
    Grupos cuyo nombre empieza por el texto dado.

    Existe para no obligar a nadie a copiar a mano un identificador de treinta y seis
    caracteres desde el portal de Azure, que es el paso donde más se equivoca la gente.
    """
    texto = (texto or "").replace("'", "''")
    datos = _graph(
        cfg, "/groups",
        {
            "$select": "id,displayName,description,mail",
            "$filter": f"startswith(displayName,'{texto}')",
            "$top": str(max(1, min(tope, 50))),
            "$orderby": "displayName",
        },
    )
    return list(datos.get("value") or [])


def miembros_del_grupo(cfg: dict, grupo_id: str, tope: int = 2000) -> list[dict]:
    """
    Las personas del grupo, incluidas las que pertenecen a través de un subgrupo.

    Se usa `transitiveMembers` y no `members` a propósito. Con `members`, una entidad que
    organiza el acceso como «grupo SGR» conteniendo «Riesgos» y «Auditoría» vería un grupo
    vacío de personas: los miembros directos serían dos grupos, no personas. `transitiveMembers`
    resuelve el árbol completo, que es lo que un administrador entiende por «los que están en
    el grupo».

    El sufijo `/microsoft.graph.user` filtra a personas: un grupo puede contener también
    dispositivos y entidades de servicio, y ninguno de los dos debe convertirse en una cuenta
    del sistema.

    **Este es el único punto donde se decide a quién se lee.** No hay ninguna llamada a
    `/users` en todo el módulo, así que el sistema no puede ver el inquilino completo aunque
    los permisos concedidos se lo permitieran.
    """
    personas: list[dict] = []
    url = (
        f"{cfg['graph'].rstrip('/')}/groups/{urllib.parse.quote(grupo_id)}"
        f"/transitiveMembers/microsoft.graph.user"
        f"?$select={','.join(CAMPOS_PERSONA)}&$top=999"
    )
    paginas = 0

    while url and len(personas) < tope:
        datos = _reintentando(cfg, lambda testigo, pagina=url: _pedir(
            pagina, cabeceras={"Authorization": f"Bearer {testigo}"}, espera=cfg["espera"],
        ))
        personas.extend(datos.get("value") or [])
        url = datos.get("@odata.nextLink") or ""
        paginas += 1
        if paginas > 40:
            # Cortafuegos ante un bucle de paginación: cuarenta páginas son casi cuarenta mil
            # personas, muy por encima de cualquier grupo de acceso razonable.
            log.warning("Se cortó la paginación del grupo tras %s páginas.", paginas)
            break

    return personas[:tope]


def pertenece_al_grupo(cfg: dict, usuario_oid: str, grupo_id: str) -> bool:
    """
    Si esta persona sigue estando en el grupo, ahora mismo.

    Se consulta en cada ingreso por SSO. Sin esta comprobación, alguien a quien sacaron del
    grupo el lunes seguiría entrando hasta la siguiente sincronización, y el grupo dejaría de
    ser un control de acceso para convertirse en una lista de altas.

    **Un «no» se confirma antes de creérselo.** `checkMemberGroups` es la consulta barata —una
    llamada, sin importar el tamaño del grupo— y por eso va primero. Pero cuando responde que
    no, hay al menos tres motivos que no son «esta persona no está en el grupo»:

      · El grupo tiene la pertenencia oculta. Microsoft omite esos grupos de la respuesta en
        silencio, sin error, salvo que la aplicación tenga `Member.Read.Hidden`. El resultado
        es idéntico al de una persona ajena.
      · El identificador configurado es de OTRO grupo que existe. Un GUID bien formado que no
        corresponde al grupo previsto no da error: da una lista vacía.
      · El identificador no corresponde a ningún grupo del inquilino.

    Los tres producen exactamente el mismo síntoma —«no estás en el grupo autorizado»— sobre
    una persona que sí está. Un control de acceso que rechaza por el motivo equivocado y afirma
    el correcto es peor que uno que falla del todo: manda a la persona a pedir que la agreguen
    a un grupo en el que ya está, y nadie mira la configuración.

    Por eso, ante un «no», se contrasta con la lista de miembros del grupo, que es la MISMA
    consulta que usa la sincronización. Si esa lista dice que sí, se acepta: no puede ser que
    el sistema le cree una cuenta a alguien y luego le niegue la entrada por no estar donde el
    propio sistema lo encontró. El costo extra solo lo pagan los rechazos, que son raros.
    """
    datos = _reintentando(cfg, lambda testigo: _pedir(
        f"{cfg['graph'].rstrip('/')}/users/{urllib.parse.quote(usuario_oid)}/checkMemberGroups",
        metodo="POST",
        cabeceras={"Authorization": f"Bearer {testigo}"},
        json_cuerpo={"groupIds": [grupo_id]},
        espera=cfg["espera"],
    ))
    if grupo_id in (datos.get("value") or []):
        return True

    try:
        miembros = miembros_del_grupo(cfg, grupo_id)
    except ErrorDirectorio as exc:
        # No se pudo contrastar. Se rechaza, que es lo prudente, pero queda escrito que la
        # respuesta salió de una sola fuente.
        log.warning(
            "No se pudo contrastar la pertenencia de %s: %s", usuario_oid, exc.mensaje
        )
        return False

    if any((p.get("id") or "") == usuario_oid for p in miembros):
        log.warning(
            "checkMemberGroups dijo que %s NO está en el grupo %s, pero la lista de miembros "
            "sí lo incluye. Se acepta el ingreso. Revisa si el grupo tiene la pertenencia "
            "oculta: en ese caso la aplicación necesita el permiso Member.Read.Hidden.",
            usuario_oid, grupo_id,
        )
        return True

    log.info(
        "Ingreso rechazado: %s no está entre los %s miembro(s) del grupo %s.",
        usuario_oid, len(miembros), grupo_id,
    )
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Ingreso de personas (código de autorización con PKCE)
# ─────────────────────────────────────────────────────────────────────────────


def enviar_correo(
    cfg: dict, remitente: str, destino: str, asunto: str, cuerpo: str,
) -> None:
    """
    Envía un mensaje por Microsoft Graph, sin SMTP.

    ## Por qué esto existe

    El envío por SMTP contra Microsoft 365 exige que el buzón tenga habilitada la
    autenticación básica —que Microsoft trae desactivada en la mayoría de inquilinos y retira
    del todo a finales de 2026—, y depende de que el cortafuegos deje salir por el 587. Cada
    una de esas tres condiciones es un sitio donde la configuración se atasca, y ninguna
    depende de este sistema.

    Graph no usa ninguna. Va por HTTPS al mismo sitio al que ya se habla para leer el
    directorio, con la MISMA aplicación y el MISMO secreto que ya están funcionando. Si el
    ingreso con Microsoft funciona, esto funciona: no hay credencial nueva que configurar.

    ## Lo que hay que conceder, y su letra pequeña

    Un permiso más en la aplicación: `Mail.Send`, de tipo aplicación, con consentimiento del
    administrador.

    **Ese permiso, sin acotar, deja enviar correo COMO CUALQUIER BUZÓN del inquilino.** No es
    un detalle menor: convierte a esta aplicación en capaz de suplantar a cualquiera de la
    entidad. Exchange Online permite acotarlo a los buzones que uno indique, mediante una
    directiva de acceso de aplicación, y en una entidad supervisada eso no es opcional. El
    manual de correo trae el comando exacto.
    """
    _reintentando(cfg, lambda testigo: _pedir(
        f"{cfg['graph'].rstrip('/')}/users/{urllib.parse.quote(remitente)}/sendMail",
        metodo="POST",
        cabeceras={"Authorization": f"Bearer {testigo}"},
        json_cuerpo={
            "message": {
                "subject": asunto[:255],
                # Texto plano y no HTML: un aviso del sistema no necesita maquetación, y el
                # texto plano no da margen a que un dato del riesgo —el nombre de un proceso,
                # el comentario de una medición— se interprete como marcado.
                "body": {"contentType": "Text", "content": cuerpo},
                "toRecipients": [{"emailAddress": {"address": destino}}],
            },
            # No se guarda copia en Elementos enviados. Son avisos automáticos: llenarían el
            # buzón del remitente con miles de copias que nadie va a leer. La constancia de lo
            # enviado está en la bandeja del sistema y en la pista de auditoría.
            "saveToSentItems": False,
        },
        espera=cfg["espera"],
    ))


def url_de_autorizacion(
    cfg: dict, *, estado: str, nonce: str, desafio: str, retorno: str
) -> str:
    """La dirección de Microsoft a la que se manda el navegador para que la persona se acredite."""
    parametros = {
        "client_id": cfg["client_id"],
        "response_type": "code",
        "redirect_uri": retorno,
        "response_mode": "query",
        # openid+profile+email es lo mínimo para saber quién entró. No se pide ningún permiso
        # sobre datos de la persona: el sistema ya conoce sus datos porque los sincronizó.
        "scope": "openid profile email",
        "state": estado,
        "nonce": nonce,
        "code_challenge": desafio,
        "code_challenge_method": "S256",
        # Deja elegir cuenta en lugar de entrar con la que el navegador tenga abierta. En un
        # equipo compartido, lo contrario significa entrar sin darse cuenta como otra persona.
        "prompt": "select_account",
    }
    return (
        f"{cfg['autoridad']}/{cfg['tenant_id']}/oauth2/v2.0/authorize"
        f"?{urllib.parse.urlencode(parametros)}"
    )


def canjear_codigo(cfg: dict, *, codigo: str, verificador: str, retorno: str) -> dict:
    """Cambia el código de un solo uso por los testigos, hablando directamente con Entra."""
    formulario = {
        "client_id": cfg["client_id"],
        "grant_type": "authorization_code",
        "code": codigo,
        "redirect_uri": retorno,
        "code_verifier": verificador,
        "scope": "openid profile email",
    }
    # La aplicación está registrada como cliente confidencial —tiene secreto—, así que Entra
    # exige el secreto también en este flujo, además del verificador de PKCE.
    if cfg.get("client_secret"):
        formulario["client_secret"] = cfg["client_secret"]

    return _pedir(
        f"{cfg['autoridad']}/{cfg['tenant_id']}/oauth2/v2.0/token",
        metodo="POST",
        formulario=formulario,
        espera=cfg["espera"],
    )


def reclamos_del_id_token(id_token: str) -> dict:
    """
    Los datos de identidad que vienen dentro del id_token.

    **Sobre no verificar la firma.** El id_token llega como respuesta directa del punto de
    testigos de Entra, por TLS con el certificado validado, en una conexión que abrió este
    servidor. No pasa por el navegador de la persona ni por ningún intermediario, así que no
    hay nadie en medio que pudiera haberlo fabricado. El propio OpenID Connect lo contempla
    (OIDC Core, §3.1.3.7, punto 6): cuando el testigo se obtiene por comunicación directa con
    el emisor sobre TLS, la validación de la firma no es obligatoria.

    Lo que sí se comprueba, en el servicio y no acá, es el emisor, el destinatario, el
    vencimiento y el nonce. Esas cuatro son las que impiden que un id_token legítimo de OTRO
    inquilino o de OTRA aplicación sirva para entrar, y ninguna se cubre verificando la firma.

    Si algún día el testigo pasara a llegar por el navegador —flujo implícito, o híbrido—
    esta decisión dejaría de valer y habría que verificar la firma contra las claves públicas
    del inquilino.
    """
    partes = (id_token or "").split(".")
    if len(partes) != 3:
        raise ErrorDirectorio(
            "El testigo de identidad no tiene el formato esperado.",
            ["Microsoft devolvió algo que no es un JWT. Vuelve a intentar el ingreso."],
        )
    cuerpo = partes[1]
    cuerpo += "=" * (-len(cuerpo) % 4)  # base64url sin relleno
    try:
        return json.loads(base64.urlsafe_b64decode(cuerpo.encode()).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ErrorDirectorio(
            "No se pudo leer el testigo de identidad.",
            ["El contenido del testigo no es JSON válido."],
        ) from exc
