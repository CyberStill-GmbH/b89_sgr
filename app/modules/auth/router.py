"""Rutas de acceso (/api/auth) y de administración de usuarios y roles (/api/admin)."""
from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.core import security
from app.core.config import settings
from app.core.tasa import LimitePorOrigen
from app.core.red import ip_de_origen
from app.core.deps import DbSession, UsuarioActual, requiere
from app.domain.models import Rol, Sesion, Usuario
from app.modules.auditoria import service as auditoria
from app.modules.auth import service as svc
from app.modules.auth.schemas import (
    CambioClave, CredencialesEntrada, RestablecerClave, RolActualizar, RolCrear, RolSalida,
    SesionSalida, UsuarioActualizar, UsuarioCrear, UsuarioSalida,
)

router = APIRouter(prefix="/api/auth", tags=["Acceso"])
admin = APIRouter(prefix="/api/admin", tags=["Administración"])

# Límite de intentos de ingreso por dirección de origen
LIMITE_INGRESO = LimitePorOrigen(
    maximo=settings.LOGIN_MAX_POR_IP,
    ventana_segundos=settings.LOGIN_VENTANA_SEGUNDOS,
    nombre="ingreso",
)


def _ip(request: Request) -> str | None:
    """
    Dirección desde la que llega la petición.

    La cabecera X-Forwarded-For solo se respeta si la entidad declaró que hay un proxy inverso
    delante, y aun entonces se toma el salto de confianza (desde la derecha), no el elemento
    izquierdo que pone el cliente. Sin esa corrección, rotar la cabecera evadía el límite de
    intentos y falseaba la dirección que queda en la bitácora de accesos. Ver app/core/red.py.
    """
    return ip_de_origen(request)


def _salida(usuario: Usuario) -> UsuarioSalida:
    return UsuarioSalida.model_validate(usuario)


# ═════════════════════════════════════════════════════════════════════════════
# Acceso
# ═════════════════════════════════════════════════════════════════════════════


@router.post("/ingresar", response_model=SesionSalida, summary="Iniciar sesión")
def ingresar(
    datos: CredencialesEntrada, request: Request, response: Response, db: DbSession
) -> Any:
    # Antes de comprobar nada: el límite por origen. Va primero para que un tanteo
    # automatizado no llegue ni a calcular hashes, que es la parte costosa.
    origen = _ip(request)
    # El máximo se lee de los parámetros del sistema en cada intento: el contador se creó al
    # importar el módulo, y desde entonces la política puede haberse ajustado.
    from app.modules.catalogos.service import valor_de_acceso

    LIMITE_INGRESO.ajustar(valor_de_acceso(db, "login_max_por_origen"))
    LIMITE_INGRESO.registrar(origen)

    # El registro de actividad lee el usuario del estado de la petición. Se anota el
    # intentado antes de autenticar, para que un intento fallido no quede anónimo.
    request.state.usuario_intentado = datos.usuario

    try:
        usuario, token, sesion = svc.autenticar(
            db, datos.usuario, datos.clave,
            ip=_ip(request), agente=request.headers.get("User-Agent"),
        )
    except svc.SegundoFactorRequerido as pendiente:
        # La contraseña es correcta pero falta el código. No se emite sesión ni cookie: se
        # entrega un testigo de un solo uso, con vida corta, que ata el segundo paso al primero.
        #
        # Que la respuesta revele la existencia del segundo factor no es una fuga: para llegar
        # acá hubo que acertar la contraseña, y quien la acertó ya sabe que la cuenta existe.
        from app.modules.mfa import service as mfa_svc

        metodos = mfa_svc.metodos_de(db, pendiente.usuario)

        LIMITE_INGRESO.perdonar(origen)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "segundo_factor_requerido": True,
                "testigo": mfa_svc.PENDIENTES.abrir(pendiente.usuario.id),
                "mensaje": (
                    "Escribe el código de seis dígitos de tu aplicación autenticadora."
                    if metodos["codigo"]
                    else "Acredítate con tu llave de seguridad."
                ),
                # Si la cuenta no tiene aplicación autenticadora tampoco tiene códigos de
                # recuperación: ofrecerlos mandaría a buscar algo que no existe.
                "admite_codigo": metodos["codigo"],
                "admite_codigo_de_respaldo": metodos["codigo"],
                # Cuántas llaves tiene registradas esta cuenta. La pantalla necesita saberlo
                # ANTES de dibujar: ofrecer un botón de llave a quien no tiene ninguna es
                # prometer algo que sólo puede fallar, y esconder el botón a quien sí la
                # tiene la obliga a teclear el código que vino a evitar.
                "llaves_registradas": metodos["llaves"],
                "vence_en_segundos": mfa_svc.PendientesDeCodigo.VIDA_SEGUNDOS,
            },
        )
    response.set_cookie(
        "sgr_sesion",
        token,
        httponly=True,
        samesite="lax",
        secure=settings.COOKIE_SECURE,
        max_age=settings.TOKEN_MINUTES * 60,
        path="/",
    )
    # El ingreso resultó correcto: no debe consumir la cuota de quien trabaja normalmente
    LIMITE_INGRESO.perdonar(origen)

    request.state.usuario = usuario

    # Al navegador no se le entrega el token: ya tiene la cookie HttpOnly, que JavaScript no
    # puede leer. Devolvérselo además en el cuerpo lo obligaría a guardarlo en memoria, y ahí
    # sí sería alcanzable por una inyección. Los clientes que no son navegador —scripts, la
    # documentación interactiva, las pruebas— lo piden explícitamente.
    return SesionSalida(
        token=None if datos.solo_cookie else token,
        expira_en=sesion.expira_en,
        debe_cambiar_clave=usuario.debe_cambiar_clave,
        usuario=_salida(usuario),
        permisos=sorted(usuario.permisos),
    )


@router.post("/salir", summary="Cerrar sesión")
def salir(request: Request, response: Response, db: DbSession, usuario: UsuarioActual) -> dict:
    cabecera = request.headers.get("Authorization", "")
    token = cabecera[7:].strip() if cabecera.lower().startswith("bearer ") else request.cookies.get("sgr_sesion")
    if token:
        svc.cerrar_sesion(db, token, usuario)
    response.delete_cookie("sgr_sesion", path="/")
    return {"mensaje": "Sesión cerrada."}


@router.get("/yo", response_model=UsuarioSalida, summary="Datos del usuario en sesión")
def yo(usuario: UsuarioActual) -> UsuarioSalida:
    return _salida(usuario)


@router.get("/permisos", summary="Permisos efectivos del usuario en sesión")
def mis_permisos(usuario: UsuarioActual) -> dict:
    return {
        "usuario": usuario.usuario,
        "roles": usuario.nombres_roles,
        "permisos": sorted(usuario.permisos),
    }


@router.post("/cambiar-clave", summary="Cambiar la propia contraseña")
def cambiar_clave(
    datos: CambioClave, request: Request, db: DbSession, usuario: UsuarioActual
) -> dict:
    svc.cambiar_clave_propia(db, usuario, datos.clave_actual, datos.clave_nueva)

    # Cambiar la contraseña debe expulsar a cualquiera que estuviera usando la anterior.
    # Es el motivo por el que se cambia una contraseña: si la sesión ajena sobrevive, el
    # cambio no sirve de nada durante las horas que le queden de vigencia. Se conserva la
    # sesión desde la que se hizo el cambio, para no obligar a entrar de nuevo.
    cabecera = request.headers.get("Authorization", "")
    token_actual = (
        cabecera[7:].strip() if cabecera.lower().startswith("bearer ")
        else request.cookies.get("sgr_sesion")
    )
    cerradas = svc.revocar_sesiones(
        db, usuario.id,
        excepto_huella=security.huella_token(token_actual) if token_actual else None,
    )
    if cerradas:
        auditoria.registrar(
            db, usuario=usuario, accion="editar", entidad="usuario",
            entidad_id=usuario.id,
            descripcion=(
                f"Al cambiar su contraseña se cerraron {cerradas} sesión(es) abiertas en "
                "otros dispositivos."
            ),
            origen_ip=_ip(request),
        )

    return {
        "mensaje": "Contraseña actualizada correctamente."
                   + (f" Se cerraron {cerradas} sesión(es) en otros dispositivos."
                      if cerradas else ""),
        "sesiones_cerradas": cerradas,
    }


@router.get("/politica-clave", summary="Requisitos de contraseña vigentes")
def politica_clave() -> dict:
    return {
        "longitud_minima": settings.PASSWORD_MIN_LEN,
        "vigencia_dias": settings.PASSWORD_DIAS_VIGENCIA,
        "requisitos": [
            f"Mínimo {settings.PASSWORD_MIN_LEN} caracteres.",
            "Al menos una letra mayúscula y una minúscula.",
            "Al menos un número y un carácter especial.",
            "Sin tres caracteres iguales consecutivos.",
            "Sin palabras comunes ni el nombre de usuario.",
        ],
        "intentos_antes_de_bloqueo": settings.MAX_INTENTOS_FALLIDOS,
        "minutos_bloqueo": settings.BLOQUEO_MINUTOS,
    }


@router.get("/sesiones", summary="Sesiones activas del usuario en sesión")
def mis_sesiones(db: DbSession, usuario: UsuarioActual) -> list[dict]:
    sesiones = db.execute(
        select(Sesion)
        .where(Sesion.usuario_id == usuario.id, Sesion.revocada == False)
        .order_by(Sesion.creado_en.desc())
    ).scalars().all()
    return [
        {
            "id": s.id,
            "iniciada": s.creado_en,
            "expira": s.expira_en,
            "origen_ip": s.origen_ip,
            "vigente": s.vigente,
        }
        for s in sesiones
    ]


# ═════════════════════════════════════════════════════════════════════════════
# Administración de usuarios
# ═════════════════════════════════════════════════════════════════════════════


@admin.get("/usuarios", response_model=list[UsuarioSalida], summary="Listar usuarios")
def listar_usuarios(
    db: DbSession,
    _: Usuario = Depends(requiere("usuario:ver")),
    incluir_inactivos: bool = True,
) -> list[UsuarioSalida]:
    consulta = select(Usuario).order_by(Usuario.nombre)
    if not incluir_inactivos:
        consulta = consulta.where(Usuario.activo == True)
    return [_salida(u) for u in db.execute(consulta).scalars().unique().all()]


@admin.post(
    "/usuarios",
    response_model=UsuarioSalida,
    status_code=status.HTTP_201_CREATED,
    summary="Crear usuario",
)
def crear_usuario(
    datos: UsuarioCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> UsuarioSalida:
    # Se busca sin distinguir mayúsculas: «Ana.Torres» y «ana.torres» serían dos cuentas con
    # el mismo nombre, y al ingresar nadie sabría cuál es cuál. El esquema ya normalizó el
    # valor a minúsculas; la comparación insensible cubre además los nombres que una
    # instalación anterior pudiera tener con mayúsculas.
    existente = db.execute(
        select(Usuario).where(func.lower(Usuario.usuario) == datos.usuario.lower())
    ).scalar_one_or_none()
    if existente:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"Ya existe una cuenta con el nombre «{existente.usuario}».",
                "detalles": [
                    "El nombre de usuario no distingue mayúsculas de minúsculas.",
                ],
            },
        )

    usuario = Usuario(
        usuario=datos.usuario,
        nombre=datos.nombre,
        correo=datos.correo,
        cargo=datos.cargo,
        area_id=datos.area_id,
        clave_hash="pendiente",
    )
    svc.establecer_clave(db, usuario, datos.clave, exigir_cambio=datos.debe_cambiar_clave)
    svc.asignar_roles(db, usuario, datos.roles)

    db.add(usuario)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "No se pudo crear el usuario.") from exc

    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="usuario", entidad_id=usuario.id,
        descripcion=f"Se creó el usuario «{usuario.usuario}» con roles {usuario.nombres_roles}.",
        despues=auditoria.instantanea(usuario), origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(usuario)
    return _salida(usuario)


@admin.get("/usuarios/{usuario_id}", response_model=UsuarioSalida, summary="Consultar usuario")
def obtener_usuario(
    usuario_id: int, db: DbSession, _: Usuario = Depends(requiere("usuario:ver"))
) -> UsuarioSalida:
    return _salida(_buscar_usuario(db, usuario_id))


@admin.patch("/usuarios/{usuario_id}", response_model=UsuarioSalida, summary="Editar usuario")
def editar_usuario(
    usuario_id: int,
    datos: UsuarioActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> UsuarioSalida:
    usuario = _buscar_usuario(db, usuario_id)
    antes = auditoria.instantanea(usuario)

    campos = datos.model_dump(exclude_unset=True, exclude={"roles"})
    for campo, valor in campos.items():
        setattr(usuario, campo, valor)
    if datos.roles is not None:
        svc.asignar_roles(db, usuario, datos.roles)

    if datos.activo is False:
        if usuario.id == autor.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No puedes desactivar tu propia cuenta.")
        svc.revocar_sesiones(db, usuario.id)

    db.add(usuario)
    db.flush()
    auditoria.registrar_cambio(
        db, usuario=autor, entidad="usuario", objeto=usuario, antes=antes,
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(usuario)
    return _salida(usuario)


@admin.post("/usuarios/{usuario_id}/restablecer-clave", summary="Restablecer contraseña")
def restablecer_clave(
    usuario_id: int,
    datos: RestablecerClave,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    usuario = _buscar_usuario(db, usuario_id)

    # Una cuenta del directorio corporativo no tiene contraseña en este sistema, y ponerle una
    # no sería un favor: abriría una segunda vía de entrada que sobreviviría a que saquen a la
    # persona del grupo en Azure. El control de acceso dejaría de estar donde la entidad cree
    # que está. Para que vuelva a tener contraseña propia hay que desvincularla, que es una
    # decisión explícita y queda registrada como tal.
    if usuario.origen == "entra":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": f"«{usuario.usuario}» entra con su cuenta corporativa y no tiene "
                         "contraseña en este sistema.",
                "detalles": [
                    "Su contraseña la administra Microsoft: restablécela desde Entra ID.",
                    "Si esta persona debe pasar a entrar con una contraseña local, "
                    "desvincúlala en Administración → Directorio corporativo.",
                ],
            },
        )

    svc.establecer_clave(db, usuario, datos.clave_nueva, exigir_cambio=datos.exigir_cambio)
    revocadas = svc.revocar_sesiones(db, usuario.id)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="usuario", entidad_id=usuario.id,
        descripcion=f"Se restableció la contraseña de «{usuario.usuario}».",
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {
        "mensaje": f"Contraseña restablecida. Se cerraron {revocadas} sesión(es) activa(s).",
        "debe_cambiar_clave": usuario.debe_cambiar_clave,
    }


@admin.post("/usuarios/{usuario_id}/desbloquear", summary="Desbloquear usuario")
def desbloquear(
    usuario_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    usuario = _buscar_usuario(db, usuario_id)
    usuario.bloqueado_hasta = None
    usuario.intentos_fallidos = 0
    db.add(usuario)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="usuario", entidad_id=usuario.id,
        descripcion=f"Se desbloqueó la cuenta «{usuario.usuario}».",
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {"mensaje": f"La cuenta «{usuario.usuario}» quedó desbloqueada."}


def _buscar_usuario(db, usuario_id: int) -> Usuario:
    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el usuario indicado.")
    return usuario


# ═════════════════════════════════════════════════════════════════════════════
# Roles y permisos
# ═════════════════════════════════════════════════════════════════════════════


@admin.get("/permisos", summary="Catálogo de permisos del sistema")
def catalogo_permisos(_: Usuario = Depends(requiere("usuario:ver"))) -> dict:
    agrupados: dict[str, list[dict]] = {}
    for clave, descripcion in security.PERMISOS.items():
        grupo = clave.split(":")[0]
        agrupados.setdefault(grupo, []).append({"permiso": clave, "descripcion": descripcion})
    return {"total": len(security.PERMISOS), "grupos": agrupados}


@admin.get("/pantallas", summary="Pantallas del sistema y su nivel de acceso")
def catalogo_pantallas(_: Usuario = Depends(requiere("usuario:ver"))) -> dict:
    """
    Las pantallas del sistema con los permisos que implica cada nivel de acceso.

    Existe para que definir un rol consista en decidir, pantalla por pantalla, si el
    perfil solo consulta o también modifica, en lugar de elegir entre treinta y tres
    permisos sueltos cuyo efecto no es obvio.
    """
    return {
        "pantallas": [
            {
                "clave": p["clave"],
                "nombre": p["nombre"],
                "descripcion": p["descripcion"],
                "permisos_lectura": list(p["lectura"]),
                "permisos_escritura": list(p["escritura"]),
                "admite_escritura": bool(p["escritura"]),
            }
            for p in security.PANTALLAS
        ],
        "niveles": {
            "ninguno": "El perfil no ve la pantalla; tampoco aparece en el menú.",
            "lectura": "Puede consultar, sin ningún botón que modifique.",
            "escritura": "Puede consultar y modificar. La escritura arrastra la lectura.",
        },
    }


def _exigir_rol_editable(
    db: Session, rol: Rol, autor: Usuario, permisos: list[str] | None
) -> None:
    """
    Comprueba que este usuario pueda modificar este rol.

    Dos restricciones, y cada una cierra una vía distinta:

    *El rol de administración no se toca.* Es el que permite administrar usuarios y roles, así
    que quitarle un permiso por error dejaría al sistema sin nadie capaz de arreglarlo, sin
    otra salida que borrar la base de datos. Se identifica por lo que hace y no por su nombre,
    que alguien puede cambiar.

    *Nadie edita un rol que él mismo tiene.* Sin esta regla, cualquiera con permiso de
    administrar usuarios podría subirse los privilegios editando su propio perfil, y el asiento
    de auditoría mostraría una operación perfectamente autorizada. Es separación de funciones:
    quien define un perfil no puede ser quien lo usa.
    """
    if security.es_rol_de_administracion(rol.permisos) and rol.del_sistema:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            {
                "error": f"El rol «{rol.nombre}» sostiene la administración del sistema y no "
                         "se puede modificar.",
                "detalles": [
                    "Es el rol base que puede administrar usuarios y roles. Si se le quita "
                    "ese permiso, nadie podría devolvérselo y la única salida sería borrar la "
                    "base de datos.",
                    "Para un perfil administrativo distinto, duplícalo y ajusta la copia.",
                ],
            },
        )

    # Un rol PROPIO con permiso de administración sí se puede ajustar, pero no al punto de
    # dejar al sistema sin nadie capaz de administrarlo. La condición anterior solo cubría
    # los roles base, así que un rol propio con «usuario:administrar» podía degradarse sin
    # comprobar quién quedaba con ese permiso.
    if (
        permisos is not None
        and security.es_rol_de_administracion(rol.permisos)
        and not security.es_rol_de_administracion(permisos)
    ):
        _exigir_administracion_sobreviviente(db, rol)

    if rol.id in {r.id for r in (autor.roles or [])}:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            {
                "error": f"No puedes modificar el rol «{rol.nombre}» porque es uno de los "
                         "tuyos.",
                "detalles": [
                    "Editar el propio perfil permitiría ampliarse los permisos sin que nadie "
                    "lo autorice, y el registro mostraría una operación válida.",
                    "Pídele el cambio a otro administrador, o crea un rol nuevo y que te lo "
                    "asignen.",
                ],
            },
        )


def _exigir_administracion_sobreviviente(db: Session, rol: Rol) -> None:
    """
    Comprueba que, al quitarle la administración a este rol, alguien la conserve.

    Sin esta comprobación se puede dejar el sistema sin ninguna cuenta capaz de administrar
    usuarios y roles, y desde la propia interfaz no habría forma de recuperarse: haría falta
    intervenir la base de datos.
    """
    quedan = db.execute(
        select(func.count(Usuario.id.distinct()))
        .select_from(Usuario)
        .join(Usuario.roles)
        .where(
            Usuario.activo == True,
            Rol.id != rol.id,
            Rol.permisos.contains("usuario:administrar"),
        )
    ).scalar_one()

    if not quedan:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "Si le quitas la administración a este rol, nadie podría administrar "
                         "el sistema.",
                "detalles": [
                    f"«{rol.nombre}» es el único rol con permiso de administrar usuarios que "
                    "tiene asignada una cuenta activa.",
                    "Asigna antes ese permiso a otro rol con un usuario activo, y vuelve a "
                    "intentarlo.",
                ],
            },
        )


def _motivo_no_editable(rol: Rol, autor: Usuario | None) -> str | None:
    """Por qué este usuario no puede modificar este rol, o None si puede."""
    if security.es_rol_de_administracion(rol.permisos) and rol.del_sistema:
        return (
            "Sostiene la administración del sistema: es el único rol que puede administrar "
            "usuarios y roles, y romperlo dejaría al sistema sin nadie capaz de arreglarlo."
        )
    if autor is not None and rol.id in {r.id for r in (autor.roles or [])}:
        return (
            "Es uno de tus propios roles. Editar el perfil que tú usas permitiría ampliarte "
            "los permisos sin que nadie lo autorice."
        )
    return None


def _con_alcance(rol: Rol, autor: Usuario | None = None) -> Rol:
    """
    Adjunta al rol su alcance por pantalla y si quien consulta puede modificarlo.

    Se aplica en las tres respuestas —listado, alta y edición— para que la interfaz
    reciba siempre la misma forma y no tenga que interpretar permisos ni reglas.
    """
    rol.pantallas = security.pantallas_de_permisos(rol.permisos)
    rol.alcance = security.resumen_pantallas(rol.permisos)
    rol.motivo_no_editable = _motivo_no_editable(rol, autor)
    rol.editable = rol.motivo_no_editable is None
    return rol


def _resolver_permisos(datos) -> list[str] | None:
    """
    Traduce la selección por pantalla a permisos, si se usó esa forma.

    Se admiten las dos: la selección por pantalla para el uso normal, y la lista de
    permisos para un ajuste fino. Si vienen ambas, se unen.
    """
    permisos: set[str] = set(datos.permisos or [])
    if datos.pantallas:
        permisos.update(security.permisos_de_pantallas(datos.pantallas))
    if not permisos and datos.pantallas is None:
        return None
    return sorted(permisos)


@admin.get("/roles", response_model=list[RolSalida], summary="Listar roles")
def listar_roles(
    db: DbSession, autor: Usuario = Depends(requiere("usuario:ver"))
) -> list[Rol]:
    roles = list(db.execute(select(Rol).order_by(Rol.nombre)).scalars().all())
    return [_con_alcance(rol, autor) for rol in roles]


@admin.post(
    "/roles", response_model=RolSalida, status_code=status.HTTP_201_CREATED, summary="Crear rol"
)
def crear_rol(
    datos: RolCrear,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> Rol:
    permisos = _resolver_permisos(datos) or []
    if not permisos:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "error": "El rol no otorga ningún acceso.",
                "detalles": [
                    "Indica al menos una pantalla con nivel «lectura» o «escritura».",
                    "Un rol sin permisos dejaría al usuario sin ninguna pantalla visible.",
                ],
            },
        )
    svc.validar_permisos(permisos)
    if db.execute(select(Rol).where(Rol.nombre == datos.nombre)).scalar_one_or_none():
        raise HTTPException(status.HTTP_409_CONFLICT, f"Ya existe el rol «{datos.nombre}».")
    rol = Rol(nombre=datos.nombre, descripcion=datos.descripcion, permisos=permisos)
    db.add(rol)
    db.flush()

    alcance = security.resumen_pantallas(permisos)
    auditoria.registrar(
        db, usuario=autor, accion="crear", entidad="rol", entidad_id=rol.id,
        descripcion=(
            f"Se creó el rol «{rol.nombre}» con {len(permisos)} permiso(s). "
            f"Escritura en: {', '.join(alcance['escritura']) or 'ninguna pantalla'}. "
            f"Solo lectura en: {', '.join(alcance['lectura']) or 'ninguna pantalla'}."
        ),
        despues={"permisos": permisos}, origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(rol)
    return _con_alcance(rol, autor)


@admin.patch("/roles/{rol_id}", response_model=RolSalida, summary="Editar rol")
def editar_rol(
    rol_id: int,
    datos: RolActualizar,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> Rol:
    rol = db.get(Rol, rol_id)
    if rol is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el rol indicado.")
    permisos = _resolver_permisos(datos)
    _exigir_rol_editable(db, rol, autor, permisos)
    antes = auditoria.instantanea(rol)
    if permisos is not None:
        if not permisos:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "El rol quedaría sin ningún acceso. Indica al menos una pantalla.",
            )
        svc.validar_permisos(permisos)

    cambios = datos.model_dump(exclude_unset=True, exclude={"pantallas", "permisos"})
    for campo, valor in cambios.items():
        setattr(rol, campo, valor)
    if permisos is not None:
        rol.permisos = permisos
    db.add(rol)
    db.flush()

    alcance = security.resumen_pantallas(rol.permisos)
    auditoria.registrar(
        db, usuario=autor, accion="editar", entidad="rol", entidad_id=rol.id,
        descripcion=(
            f"Se modificó el rol «{rol.nombre}». Escritura en: "
            f"{', '.join(alcance['escritura']) or 'ninguna pantalla'}. Solo lectura en: "
            f"{', '.join(alcance['lectura']) or 'ninguna pantalla'}."
        ),
        antes=antes, despues=auditoria.instantanea(rol),
        origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    db.refresh(rol)
    return _con_alcance(rol, autor)


@admin.delete("/roles/{rol_id}", summary="Eliminar rol")
def eliminar_rol(
    rol_id: int,
    request: Request,
    db: DbSession,
    autor: Usuario = Depends(requiere("usuario:administrar")),
) -> dict:
    rol = db.get(Rol, rol_id)
    if rol is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No existe el rol indicado.")
    if rol.del_sistema:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Un rol base del sistema no se elimina.")
    if rol.usuarios:
        nombres = ", ".join(u.usuario for u in rol.usuarios[:5])
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El rol está asignado a {len(rol.usuarios)} usuario(s) ({nombres}). "
            "Reasígnalos antes de eliminarlo.",
        )
    nombre = rol.nombre
    db.delete(rol)
    auditoria.registrar(
        db, usuario=autor, accion="eliminar", entidad="rol", entidad_id=rol_id,
        descripcion=f"Se eliminó el rol «{nombre}».", origen_ip=_ip(request), confirmar=False,
    )
    db.commit()
    return {"mensaje": f"Rol «{nombre}» eliminado."}
