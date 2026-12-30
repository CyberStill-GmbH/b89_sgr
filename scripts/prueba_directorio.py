"""
Prueba de la conexión con el directorio corporativo (Microsoft Entra ID).

No se habla con Azure: se sustituye el transporte HTTP del cliente por un directorio de
mentira que responde lo mismo que respondería Graph. Así la prueba corre sin credenciales, sin
red y sin depender de que un inquilino ajeno esté disponible, y —lo que importa más— permite
provocar a voluntad las situaciones que en producción no se pueden ensayar: sacar a alguien del
grupo, deshabilitar una cuenta en Azure, o que Microsoft devuelva un 403.

Lo que se comprueba, en orden de importancia:

  1 · Que el alcance sea el grupo y NO el inquilino.
  2 · Que ninguna cuenta local se toque jamás, pase lo que pase en Azure.
  3 · Que las cuentas del directorio no puedan entrar con contraseña.
  4 · Que el ciclo de vida —alta, cambio, salida, regreso— funcione en los dos sentidos.

Uso:  PYTHONPATH=. python scripts/prueba_directorio.py
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import time
import urllib.parse

# La base de la prueba es propia y descartable: un guion que escribe sobre la base real deja
# cuentas de mentira en el sistema de la entidad. Se fija ANTES de importar la aplicación,
# porque la configuración se resuelve al importarse.
_TEMPORAL = tempfile.mkdtemp(prefix="sgr-directorio-")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEMPORAL}/prueba.db"
os.environ["ENTRA_CLIENT_SECRET"] = "secreto-de-mentira-para-la-prueba"
os.environ["SECRET_KEY"] = "pimienta-larga-y-aleatoria-solo-para-esta-prueba-0123456789"

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.domain.models import Usuario  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.directorio import graph, service as svc  # noqa: E402
from scripts._sesion import ingresar_admin  # noqa: E402

fallos: list[str] = []
paso = 0

INQUILINO = "11111111-2222-3333-4444-555555555555"
APLICACION = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
GRUPO = "99999999-8888-7777-6666-555555555555"


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}"
          + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


# ─────────────────────────────────────────────────────────────────────────────
# Directorio de mentira
# ─────────────────────────────────────────────────────────────────────────────


def persona(oid: str, upn: str, nombre: str, cargo: str = "", habilitada: bool = True) -> dict:
    return {
        "id": oid, "userPrincipalName": upn, "mail": upn, "displayName": nombre,
        "jobTitle": cargo, "department": "Riesgos", "accountEnabled": habilitada,
    }


class DirectorioFalso:
    """Responde como Graph. Lleva la cuenta de las rutas pedidas, que es parte de la prueba."""

    def __init__(self) -> None:
        self.miembros: list[dict] = []
        # Personas que existen en el inquilino pero NO están en el grupo. Nunca deberían
        # aparecer en ninguna respuesta que el sistema use para crear cuentas.
        self.fuera_del_grupo: list[dict] = []
        self.rutas: list[str] = []
        self.nonce = ""
        self.oid_que_ingresa = ""
        self.falla_con: int | None = None
        # A diferencia de `falla_con`, este no se consume: simula un problema que no se
        # arregla reintentando —permiso realmente ausente, no un testigo viejo—, que es el
        # único caso en el que el error debe llegar a la persona.
        self.falla_siempre: int | None = None
        # Permisos que Entra pone dentro del testigo. Vacío = consentimiento no concedido,
        # que es como responde un inquilino recién configurado.
        self.consentido = True
        self.testigos_emitidos = 0
        # Pertenencia oculta: Microsoft omite el grupo al comprobar una persona, en silencio,
        # aunque la lista de miembros sí la incluya. Es la trampa más difícil de ver.
        self.pertenencia_oculta = False
        # Simula un testigo sin el reclamo «oid», que es el que ata la identidad con el
        # objeto del directorio.
        self.sin_oid = False

    def __call__(self, url: str, **kw) -> dict:
        self.rutas.append(url)
        partes = urllib.parse.urlsplit(url)
        camino = partes.path

        if self.falla_siempre or self.falla_con:
            codigo = self.falla_siempre or self.falla_con
            self.falla_con = None
            raise graph._traducir_http(codigo, json.dumps(
                {"error": {"code": "Authorization_RequestDenied",
                           "message": "Insufficient privileges to complete the operation."}}
            ))

        if camino.endswith("/oauth2/v2.0/token"):
            formulario = kw.get("formulario") or {}
            if formulario.get("grant_type") == "authorization_code":
                return {"id_token": self._id_token(), "access_token": "acceso"}
            self.testigos_emitidos += 1
            return {"access_token": self._testigo_app(), "expires_in": 3600}

        # Entra rechaza toda consulta hecha con un testigo sin permisos, igual que acá.
        if self._sin_permisos(kw):
            raise graph._traducir_http(403, json.dumps(
                {"error": {"code": "Authorization_RequestDenied",
                           "message": "Insufficient privileges to complete the operation."}}
            ))

        if camino.endswith(f"/groups/{GRUPO}"):
            return {"id": GRUPO, "displayName": "SGR · Acceso",
                    "description": "Personas autorizadas al sistema de riesgos",
                    "visibility": "HiddenMembership" if self.pertenencia_oculta else "Private"}

        if "transitiveMembers" in camino:
            return {"value": list(self.miembros)}

        if camino.endswith("/checkMemberGroups"):
            oid = camino.split("/users/")[1].split("/")[0]
            dentro = any(p["id"] == oid for p in self.miembros)
            if self.pertenencia_oculta:
                return {"value": []}   # Entra lo omite sin avisar
            return {"value": [GRUPO] if dentro else []}

        if camino.endswith("/groups"):
            return {"value": [{"id": GRUPO, "displayName": "SGR · Acceso"}]}

        raise AssertionError(f"El sistema pidió una ruta inesperada: {url}")

    def _sin_permisos(self, kw: dict) -> bool:
        cabecera = (kw.get("cabeceras") or {}).get("Authorization", "")
        if not cabecera.startswith("Bearer "):
            return False
        try:
            traidos = graph.reclamos_del_id_token(cabecera[7:]).get("roles") or []
        except Exception:  # noqa: BLE001
            return False
        return not traidos

    def _testigo_app(self) -> str:
        roles = list(graph.PERMISOS_REQUERIDOS) if self.consentido else []
        return _jwt({"aud": "graph", "roles": roles})

    def _id_token(self) -> str:
        quien = next(
            (p for p in self.miembros + self.fuera_del_grupo
             if p["id"] == self.oid_que_ingresa),
            None,
        )
        reclamos = {
            "iss": f"https://login.microsoftonline.com/{INQUILINO}/v2.0",
            "aud": APLICACION,
            # «sub» siempre viaja: es un seudónimo por aplicación, NO el identificador del
            # directorio. Está acá para comprobar que el sistema no lo confunda con «oid».
            "sub": "seudonimo-por-aplicacion-que-graph-no-conoce",
            "preferred_username": (quien or {}).get("userPrincipalName", ""),
            "name": (quien or {}).get("displayName", ""),
            "email": (quien or {}).get("mail", ""),
            "nonce": self.nonce,
            "exp": int(time.time()) + 600,
        }
        if not self.sin_oid:
            reclamos["oid"] = self.oid_que_ingresa
        return _jwt(reclamos)


def _jwt(reclamos: dict) -> str:
    def b64(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{b64({'alg': 'RS256'})}.{b64(reclamos)}.firma-de-mentira"


FALSO = DirectorioFalso()
graph._pedir = FALSO  # type: ignore[assignment]


# ─────────────────────────────────────────────────────────────────────────────


def main() -> int:
    ana = persona("oid-ana", "ana.torres@b89.io", "Ana Torres", "Analista de Riesgos")
    beto = persona("oid-beto", "beto.rios@b89.io", "Beto Ríos", "Jefe de Operaciones")
    caro = persona("oid-caro", "caro.paz@b89.io", "Caro Paz", "Auditora")
    ajena = persona("oid-ajena", "otra.gente@b89.io", "Otra Gente")

    FALSO.miembros = [ana, beto]
    FALSO.fuera_del_grupo = [caro, ajena]

    with TestClient(app) as cliente:
        cab = ingresar_admin(cliente)

        # ── Configuración ────────────────────────────────────────────────────
        print("\n── La conexión se configura y se comprueba antes de tocar nada ──────")

        roles = cliente.get("/api/admin/roles", headers=cab).json()
        rol_consulta = next(r for r in roles if r["nombre"] == "Consulta")

        r = cliente.put("/api/directorio/configuracion", headers=cab, json={
            "tenant_id": INQUILINO, "client_id": APLICACION, "grupo_id": GRUPO,
            "habilitado": True, "sso": True,
        })
        verificar("La configuración válida se guarda", r.status_code == 200)
        verificar(
            "No hay ningún perfil de entrada que configurar",
            "rol_id" not in r.json()["configuracion"],
            "las cuentas nacen sin perfil, no hay opción que equivocar",
        )
        verificar(
            "La configuración queda completa y el sistema se declara listo",
            r.json().get("listo") is True,
            "; ".join(r.json().get("faltan") or []) or "sin faltantes",
        )

        r = cliente.put("/api/directorio/configuracion", headers=cab,
                        json={"client_secret": "intento-de-guardar-el-secreto"})
        verificar(
            "El secreto NO se puede guardar en la base desde la pantalla",
            r.status_code == 400,
            f"HTTP {r.status_code}",
        )

        r = cliente.post("/api/directorio/probar", headers=cab)
        verificar("La prueba de conexión reconoce el grupo", r.status_code == 200
                  and r.json()["grupo"]["nombre"] == "SGR · Acceso",
                  r.json().get("grupo", {}).get("nombre", r.text[:80]))
        verificar("La prueba cuenta solo a los miembros del grupo",
                  r.json().get("miembros") == 2, str(r.json().get("miembros")))

        # ── El alcance es el grupo ───────────────────────────────────────────
        print("\n── El alcance es el grupo, nunca el inquilino ───────────────────────")

        verificar(
            "Ninguna consulta enumeró el directorio completo",
            not any("/users?" in u or u.rstrip("/").endswith("/users") for u in FALSO.rutas),
            f"{len(FALSO.rutas)} llamada(s) revisada(s)",
        )
        verificar(
            "Las personas se leen con transitiveMembers, para incluir los subgrupos",
            any("transitiveMembers/microsoft.graph.user" in u for u in FALSO.rutas),
        )

        # ── Sincronización ───────────────────────────────────────────────────
        print("\n── La sincronización se puede ver antes de aplicarla ────────────────")

        r = cliente.get("/api/directorio/vista-previa", headers=cab)
        previa = r.json()
        verificar("La vista previa anuncia dos altas", r.status_code == 200
                  and previa["resumen"].get("alta") == 2, json.dumps(previa.get("resumen", {})))

        antes = cliente.get("/api/admin/usuarios", headers=cab).json()
        verificar("Antes de sincronizar solo existe la cuenta local del administrador",
                  len(antes) == 1, f"{len(antes)} cuenta(s)")

        r = cliente.post("/api/directorio/sincronizar", headers=cab)
        resumen = r.json()
        verificar("La sincronización da de alta a los dos miembros", r.status_code == 200
                  and sorted(resumen["altas"]) == ["ana.torres", "beto.rios"],
                  ", ".join(resumen.get("altas", [])))

        usuarios = cliente.get("/api/admin/usuarios", headers=cab).json()
        verificar("Ahora hay tres cuentas: el administrador local y las dos del grupo",
                  len(usuarios) == 3, f"{len(usuarios)} cuenta(s)")
        verificar("Caro, que está en el inquilino pero no en el grupo, NO tiene cuenta",
                  not any(u["usuario"] == "caro.paz" for u in usuarios))

        # ── Nacen sin perfil ─────────────────────────────────────────────────
        print("\n── Las cuentas nacen sin perfil y lo asigna el administrador ────────")

        nuevas = [u for u in usuarios if u["origen"] == "entra"]
        verificar("Ninguna cuenta nueva trae roles",
                  all(not u["roles"] for u in nuevas),
                  "estar en un grupo de Azure no otorga accesos al SGR")

        estado_sgr = cliente.get("/api/directorio/estado", headers=cab).json()
        esperando = {u["usuario"] for u in estado_sgr["cuentas_sin_perfil"]}
        verificar("La pantalla de administración las señala como pendientes",
                  esperando == {"ana.torres", "beto.rios"}, ", ".join(sorted(esperando)))

        # Sin permisos no ve nada, pero puede entrar y consultarse a sí misma: es lo que
        # permite que la pantalla le explique qué falta en vez de mostrarle un sistema vacío.
        sesion_ana = TestClient(app)
        r = sesion_ana.get("/api/auth/entra/inicio", follow_redirects=False)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(r.headers["location"]).query)
        FALSO.nonce, FALSO.oid_que_ingresa = q["nonce"][0], "oid-ana"
        sesion_ana.get(f"/api/auth/entra/retorno?code=x&state={q['state'][0]}",
                       follow_redirects=False)
        permisos = sesion_ana.get("/api/auth/permisos")
        verificar("Quien no tiene perfil entra, pero sin un solo permiso",
                  permisos.status_code == 200 and permisos.json()["permisos"] == [],
                  f"{len(permisos.json().get('permisos', []))} permiso(s)")
        verificar("Y no puede consultar la matriz de riesgos",
                  sesion_ana.get("/api/riesgos").status_code == 403)

        # El administrador le asigna el perfil desde el sistema
        ana_id = next(u["id"] for u in usuarios if u["usuario"] == "ana.torres")
        r = cliente.patch(f"/api/admin/usuarios/{ana_id}", headers=cab,
                          json={"roles": [rol_consulta["id"]]})
        verificar("El administrador le asigna un perfil desde el sistema",
                  r.status_code == 200 and [x["nombre"] for x in r.json()["roles"]] == ["Consulta"],
                  f"HTTP {r.status_code}")

        permisos = sesion_ana.get("/api/auth/permisos")
        verificar("El acceso surte efecto en la misma sesión, sin volver a entrar",
                  permisos.json()["permisos"] != [],
                  f"{len(permisos.json()['permisos'])} permiso(s)")
        verificar("Y ya puede consultar la matriz",
                  sesion_ana.get("/api/riesgos").status_code == 200)

        # ── Las cuentas del directorio no tienen contraseña acá ──────────────
        print("\n── Una cuenta del directorio no entra con contraseña ────────────────")

        for intento in ("B89.Sgr2026*", "", "sin-clave-local", "Ana.Torres2026*"):
            r = cliente.post("/api/auth/ingresar",
                             json={"usuario": "ana.torres", "clave": intento or "x"})
            if r.status_code == 200:
                verificar(f"Rechaza la contraseña «{intento[:12]}»", False, "¡entró!")
                break
        else:
            verificar("Ninguna contraseña sirve para una cuenta del directorio", True,
                      "cuatro intentos rechazados")

        # ── La cuenta local del administrador es intocable ───────────────────
        print("\n── Nada de lo que pase en Azure toca las cuentas locales ────────────")

        FALSO.miembros = [ana]  # sacan a Beto del grupo
        r = cliente.post("/api/directorio/sincronizar", headers=cab)
        resumen = r.json()
        verificar("Quien sale del grupo queda desactivado",
                  resumen["desactivadas"] == ["beto.rios"],
                  ", ".join(resumen.get("desactivadas", [])))

        admin = next(u for u in cliente.get("/api/admin/usuarios", headers=cab).json()
                     if u["usuario"] == settings.ADMIN_USUARIO)
        verificar("La cuenta del administrador sigue activa", admin["activo"] is True)

        FALSO.miembros = []  # el grupo queda vacío, o alguien lo borra
        r = cliente.post("/api/directorio/sincronizar", headers=cab)
        verificar("Con el grupo vacío, la sincronización no falla", r.status_code == 200)

        r = cliente.get("/api/auth/yo", headers=cab)
        verificar("El administrador conserva su sesión con el grupo vacío",
                  r.status_code == 200, f"HTTP {r.status_code}")

        cab = ingresar_admin(cliente)
        verificar("El administrador vuelve a entrar con su contraseña local", bool(cab))

        # ── Cuentas locales nuevas ───────────────────────────────────────────
        print("\n── Se siguen creando cuentas locales con normalidad ─────────────────")

        r = cliente.post("/api/admin/usuarios", headers=cab, json={
            "usuario": "contratista.externo", "nombre": "Contratista Externo",
            "correo": "externo@proveedor.pe", "clave": "Malabar#Sereno72", "roles": [],
            "debe_cambiar_clave": False,
        })
        verificar("Se crea una cuenta local aunque el directorio esté conectado",
                  r.status_code == 201, f"HTTP {r.status_code} {r.text[:90]}")

        r = cliente.post("/api/auth/ingresar",
                         json={"usuario": "contratista.externo", "clave": "Malabar#Sereno72"})
        verificar("La cuenta local entra con su contraseña", r.status_code == 200,
                  f"HTTP {r.status_code}")

        FALSO.miembros = [ana, beto]
        cliente.post("/api/directorio/sincronizar", headers=cab)
        despues = cliente.get("/api/admin/usuarios", headers=cab).json()
        externo = next(u for u in despues if u["usuario"] == "contratista.externo")
        verificar("La sincronización no tocó la cuenta local del contratista",
                  externo["activo"] is True)
        beto_fila = next(u for u in despues if u["usuario"] == "beto.rios")
        verificar("Beto se reactiva al volver al grupo", beto_fila["activo"] is True)

        # ── La cuenta creada de antemano ─────────────────────────────────────
        print("\n── La cuenta creada antes de que la persona entre ───────────────────")

        # Es el flujo real de una puesta en marcha: el administrador crea las cuentas para
        # poder repartir riesgos y planes, y esas personas entran después con Microsoft. Si
        # coincidir de nombre se tratara siempre como conflicto, habría que elegir entre no
        # asignar trabajo hasta que todos hubieran entrado, o que nadie pudiera entrar.
        roles_disp = cliente.get("/api/admin/roles", headers=cab).json()
        rol_consulta_id = next(r for r in roles_disp if r["nombre"] == "Consulta")["id"]

        # Una persona del directorio que todavía NO tiene cuenta acá
        nilda = persona("oid-nilda", "nilda.soto@b89.io", "Nilda Soto", "Contadora")

        cliente.post("/api/admin/usuarios", headers=cab, json={
            "usuario": "nilda.soto", "nombre": "Nilda Soto (creada a mano)",
            "correo": "nilda.soto@b89.io", "clave": "Provisional#2026x",
            "roles": [rol_consulta_id], "debe_cambiar_clave": False,
        })
        FALSO.miembros = [ana, beto, nilda]

        previa = cliente.get("/api/directorio/vista-previa", headers=cab).json()
        fila_nilda = next(f for f in previa["cambios"] if f["usuario"] == "nilda.soto")
        verificar(
            "La cuenta creada de antemano se propone VINCULAR, no como conflicto",
            fila_nilda["accion"] == "vinculacion",
            fila_nilda.get("motivo", "")[:80],
        )

        r = cliente.post("/api/directorio/sincronizar", headers=cab)
        verificar("Y al sincronizar se vincula", r.json()["vinculadas"] == ["nilda.soto"],
                  ", ".join(r.json().get("vinculadas", [])))

        fila = next(u for u in cliente.get("/api/admin/usuarios", headers=cab).json()
                    if u["usuario"] == "nilda.soto")
        verificar(
            "Conservando su perfil y su historial, que es para lo que se creó antes",
            [x["nombre"] for x in fila["roles"]] == ["Consulta"] and fila["origen"] == "entra",
            f"origen={fila['origen']} · perfiles={[x['nombre'] for x in fila['roles']]}",
        )
        r = cliente.post("/api/auth/ingresar",
                         json={"usuario": "nilda.soto", "clave": "Provisional#2026x"})
        verificar(
            "Su contraseña local deja de servir al vincularse",
            r.status_code != 200,
            "si la conservara, sacarla del grupo en Azure no le cerraría el acceso",
        )

        # ── Conflicto con una cuenta local del mismo nombre ──────────────────
        print("\n── Un nombre ya ocupado por OTRA persona no se pisa ─────────────────")

        cliente.post("/api/admin/usuarios", headers=cab, json={
            "usuario": "caro.paz", "nombre": "Caro Paz (cuenta local anterior)",
            # Correo DISTINTO del de la Caro del directorio: son dos personas que coinciden
            # de nombre de usuario, y apropiarse de esta cuenta le daría a una el historial
            # y las asignaciones de la otra.
            "correo": "carolina.paz@proveedor.pe",
            "clave": "Volcanico#Andes55", "roles": [], "debe_cambiar_clave": False,
        })
        FALSO.miembros = [ana, beto, caro]
        r = cliente.get("/api/directorio/vista-previa", headers=cab)
        conflicto = next(
            (f for f in r.json()["cambios"] if f["accion"] == "conflicto"), None
        )
        verificar("Con un correo distinto, sí se marca como conflicto y no se toca",
                  conflicto is not None and "otra persona" in conflicto.get("motivo", ""),
                  (conflicto or {}).get("motivo", "")[:90])

        r = cliente.post("/api/directorio/sincronizar", headers=cab)
        verificar("La sincronización deja el conflicto sin aplicar",
                  len(r.json()["conflictos"]) == 1)
        caro_fila = next(u for u in cliente.get("/api/admin/usuarios", headers=cab).json()
                         if u["usuario"] == "caro.paz")
        verificar("La cuenta local homónima conserva su nombre y sigue siendo local",
                  caro_fila["nombre"].endswith("(cuenta local anterior)"))

        # ── Ingreso con Microsoft ────────────────────────────────────────────
        print("\n── El ingreso con Microsoft ─────────────────────────────────────────")

        r = cliente.get("/api/auth/entra/estado")
        verificar("La pantalla de ingreso sabe que debe ofrecer Microsoft",
                  r.json().get("habilitado") is True)
        verificar("La ruta pública no revela el inquilino, la aplicación ni el grupo",
                  set(r.json()) == {"habilitado", "etiqueta"}, ", ".join(r.json()))

        limpio = TestClient(app)
        r = limpio.get("/api/auth/entra/inicio", follow_redirects=False)
        destino = r.headers.get("location", "")
        consulta = urllib.parse.parse_qs(urllib.parse.urlsplit(destino).query)
        verificar("El ingreso manda el navegador a Entra ID con PKCE",
                  r.status_code == 307 and consulta.get("code_challenge_method") == ["S256"],
                  f"HTTP {r.status_code}")
        verificar("Se pide elegir cuenta y no entrar con la que el navegador tenga abierta",
                  consulta.get("prompt") == ["select_account"])

        FALSO.nonce = consulta["nonce"][0]
        FALSO.oid_que_ingresa = "oid-ana"
        estado_ = consulta["state"][0]

        r = limpio.get(f"/api/auth/entra/retorno?code=codigo-de-mentira&state={estado_}",
                       follow_redirects=False)
        verificar("La vuelta de Microsoft abre sesión y deja la cookie",
                  r.status_code == 303 and "sgr_sesion" in r.cookies,
                  f"HTTP {r.status_code}")
        r = limpio.get("/api/auth/yo")
        verificar("La sesión abierta es la de Ana", r.status_code == 200
                  and r.json()["usuario"] == "ana.torres", r.text[:70])

        # Reutilizar el mismo «state» no debe volver a abrir sesión
        otro = TestClient(app)
        r = otro.get(f"/api/auth/entra/retorno?code=otro&state={estado_}",
                     follow_redirects=False)
        verificar("Un «state» ya usado no sirve para un segundo ingreso",
                  "sgr_sesion" not in r.cookies and "acceso=fallo" in r.headers.get("location", ""),
                  r.headers.get("location", "")[:60])

        # Quien no está en el grupo no entra, aunque tenga cuenta en el inquilino
        tercero = TestClient(app)
        r = tercero.get("/api/auth/entra/inicio", follow_redirects=False)
        consulta = urllib.parse.parse_qs(urllib.parse.urlsplit(r.headers["location"]).query)
        FALSO.nonce = consulta["nonce"][0]
        FALSO.oid_que_ingresa = "oid-ajena"
        r = tercero.get(
            f"/api/auth/entra/retorno?code=x&state={consulta['state'][0]}",
            follow_redirects=False,
        )
        destino = urllib.parse.unquote_plus(r.headers.get("location", ""))
        verificar("Alguien del inquilino que no está en el grupo NO entra",
                  "sgr_sesion" not in r.cookies and "grupo autorizado" in destino,
                  destino[:80])

        # Nonce que no corresponde
        cuarto = TestClient(app)
        r = cuarto.get("/api/auth/entra/inicio", follow_redirects=False)
        consulta = urllib.parse.parse_qs(urllib.parse.urlsplit(r.headers["location"]).query)
        FALSO.nonce = "un-nonce-que-no-es-el-de-esta-peticion"
        FALSO.oid_que_ingresa = "oid-ana"
        r = cuarto.get(f"/api/auth/entra/retorno?code=x&state={consulta['state'][0]}",
                       follow_redirects=False)
        verificar("Un testigo con otro «nonce» se rechaza",
                  "sgr_sesion" not in r.cookies)

        # ── Vínculo y desvínculo ─────────────────────────────────────────────
        print("\n── Vincular y desvincular cuentas ───────────────────────────────────")

        admin_id = next(u["id"] for u in cliente.get("/api/admin/usuarios", headers=cab).json()
                        if u["usuario"] == settings.ADMIN_USUARIO)
        r = cliente.post(f"/api/directorio/usuarios/{admin_id}/vincular", headers=cab,
                         json={"entra_oid": "oid-sin-usar-todavia"})
        verificar("La cuenta de administración de respaldo no se puede vincular a Azure",
                  r.status_code == 400, f"HTTP {r.status_code}")

        caro_id = next(u["id"] for u in cliente.get("/api/admin/usuarios", headers=cab).json()
                       if u["usuario"] == "caro.paz")
        r = cliente.post(f"/api/directorio/usuarios/{caro_id}/vincular", headers=cab,
                         json={"entra_oid": "oid-caro"})
        verificar("Una cuenta local homónima se vincula a mano y resuelve el conflicto",
                  r.status_code == 200, f"HTTP {r.status_code} {r.text[:80]}")

        r = cliente.post("/api/auth/ingresar",
                         json={"usuario": "caro.paz", "clave": "Volcanico#Andes55"})
        verificar("Al vincularla, su contraseña local deja de servir", r.status_code != 200,
                  f"HTTP {r.status_code}")

        r = cliente.post(f"/api/directorio/usuarios/{caro_id}/desvincular", headers=cab,
                         json={"clave_nueva": "Retorno#Local88x"})
        verificar("Se puede devolver una cuenta a la administración local",
                  r.status_code == 200, f"HTTP {r.status_code} {r.text[:80]}")
        r = cliente.post("/api/auth/ingresar",
                         json={"usuario": "caro.paz", "clave": "Retorno#Local88x"})
        verificar("Y vuelve a entrar con contraseña, obligada a cambiarla",
                  r.status_code == 200 and r.json().get("debe_cambiar_clave") is True,
                  f"HTTP {r.status_code}")

        # ── El consentimiento que llega tarde ────────────────────────────────
        print("\n── El consentimiento concedido DESPUÉS del primer intento ───────────")

        # Esto reproduce la puesta en marcha real: alguien prueba la conexión antes de pulsar
        # «Conceder consentimiento del administrador», el testigo sin permisos queda guardado
        # hasta una hora, y a partir de ahí todo responde 403 aunque el portal muestre los
        # permisos en verde. El síntoma no apunta a la causa por ningún lado.
        graph.limpiar_cache()
        FALSO.consentido = False

        r = cliente.post("/api/directorio/probar", headers=cab)
        cuerpo = r.json().get("error") or {}
        detalles = cuerpo.get("detalles") if isinstance(cuerpo, dict) else None
        verificar("Sin consentimiento, la prueba de conexión falla", r.status_code == 400)
        verificar(
            "Y dice que el testigo no trae NINGÚN permiso, más allá de lo que pinte el portal",
            any("NO trae ningún permiso" in d for d in (detalles or [])),
            str(detalles)[:80],
        )
        verificar(
            "Nombrando cuáles faltan, y del tipo aplicación",
            any("GroupMember.Read.All" in d and "APLICACIÓN" in d for d in (detalles or [])),
        )

        # El administrador concede el consentimiento en el portal. El sistema NO se reinicia:
        # es justamente lo que antes hacía falta y ya no.
        FALSO.consentido = True
        emitidos = FALSO.testigos_emitidos

        r = cliente.post("/api/directorio/sincronizar", headers=cab)
        verificar(
            "Tras conceder el consentimiento, la sincronización funciona sin reiniciar nada",
            r.status_code == 200, f"HTTP {r.status_code} {str(r.json())[:70]}",
        )
        verificar(
            "Porque ante un 403 se descarta el testigo guardado y se pide otro",
            FALSO.testigos_emitidos > emitidos,
            f"{FALSO.testigos_emitidos - emitidos} testigo(s) nuevo(s)",
        )

        # Y el mismo reintento cubre el ingreso de una persona, que es donde apareció el fallo
        graph.limpiar_cache()
        quinto = TestClient(app)
        r = quinto.get("/api/auth/entra/inicio", follow_redirects=False)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(r.headers["location"]).query)
        FALSO.nonce, FALSO.oid_que_ingresa = q["nonce"][0], "oid-ana"
        r = quinto.get(f"/api/auth/entra/retorno?code=x&state={q['state'][0]}",
                       follow_redirects=False)
        verificar("El ingreso con Microsoft también se recupera solo",
                  "sgr_sesion" in r.cookies, f"HTTP {r.status_code}")

        r = cliente.post("/api/directorio/probar", headers=cab)
        verificar("La prueba de conexión informa qué permisos trae el testigo",
                  r.status_code == 200
                  and set(r.json()["permisos_del_testigo"]) == set(graph.PERMISOS_REQUERIDOS),
                  ", ".join(r.json().get("permisos_del_testigo", [])))

        # ── Diagnóstico de por qué alguien no entra ──────────────────────────
        print("\n── Por qué una persona no puede entrar ─────────────────────────────")

        FALSO.miembros = [ana, beto]
        r = cliente.get("/api/directorio/diagnostico", headers=cab,
                        params={"cuenta": "ana.torres@b89.io"})
        d = r.json()
        verificar("El diagnóstico confirma a quien SÍ está en el grupo",
                  r.status_code == 200 and d["en_el_grupo"] is True,
                  d.get("grupo", {}).get("nombre", r.text[:60]))

        r = cliente.get("/api/directorio/diagnostico", headers=cab,
                        params={"cuenta": "otra.gente@b89.io"})
        d = r.json()
        verificar("Y a quien no está", d["en_el_grupo"] is False)
        verificar(
            "Diciendo qué grupo está leyendo, para descartar que el identificador sea otro",
            any("identificador" in c for c in d["conclusiones"]),
            d["conclusiones"][-1][:70],
        )

        # Grupo vacío: casi siempre es el identificador de otro grupo, no un grupo vacío
        FALSO.miembros = []
        r = cliente.get("/api/directorio/diagnostico", headers=cab,
                        params={"cuenta": "ana.torres@b89.io"})
        verificar("Un grupo sin miembros se señala como probable error de configuración",
                  any("no tiene ningún miembro" in c for c in r.json()["conclusiones"]))

        # ── Pertenencia oculta ───────────────────────────────────────────────
        print("\n── El grupo de pertenencia oculta, que rechaza a quien sí está ──────")

        FALSO.miembros = [ana, beto]
        FALSO.pertenencia_oculta = True

        sexto = TestClient(app)
        r = sexto.get("/api/auth/entra/inicio", follow_redirects=False)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(r.headers["location"]).query)
        FALSO.nonce, FALSO.oid_que_ingresa = q["nonce"][0], "oid-ana"
        r = sexto.get(f"/api/auth/entra/retorno?code=x&state={q['state'][0]}",
                      follow_redirects=False)
        verificar(
            "Microsoft dice que no está, pero la lista de miembros dice que sí: entra",
            "sgr_sesion" in r.cookies,
            "un control no puede rechazar a quien el propio sistema dio de alta",
        )

        r = cliente.get("/api/directorio/diagnostico", headers=cab,
                        params={"cuenta": "ana.torres@b89.io"})
        verificar("Y el diagnóstico nombra la causa y el permiso que falta",
                  any("Member.Read.Hidden" in c for c in r.json()["conclusiones"]))

        # Con pertenencia oculta, quien NO está sigue sin entrar
        septimo = TestClient(app)
        r = septimo.get("/api/auth/entra/inicio", follow_redirects=False)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(r.headers["location"]).query)
        FALSO.nonce, FALSO.oid_que_ingresa = q["nonce"][0], "oid-ajena"
        r = septimo.get(f"/api/auth/entra/retorno?code=x&state={q['state'][0]}",
                        follow_redirects=False)
        verificar("El contraste no abre la puerta a quien no está en el grupo",
                  "sgr_sesion" not in r.cookies)
        FALSO.pertenencia_oculta = False

        # ── El testigo sin «oid» ─────────────────────────────────────────────
        print("\n── Un testigo sin «oid» falla ruidosamente, no en silencio ─────────")

        FALSO.sin_oid = True
        octavo = TestClient(app)
        r = octavo.get("/api/auth/entra/inicio", follow_redirects=False)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(r.headers["location"]).query)
        FALSO.nonce, FALSO.oid_que_ingresa = q["nonce"][0], "oid-ana"
        r = octavo.get(f"/api/auth/entra/retorno?code=x&state={q['state'][0]}",
                       follow_redirects=False)
        destino = urllib.parse.unquote_plus(r.headers.get("location", ""))
        verificar("Sin «oid», no se abre sesión", "sgr_sesion" not in r.cookies)
        verificar(
            "Y el motivo nombra el reclamo que falta, en vez de decir «no estás en el grupo»",
            "identificador de directorio" in destino,
            destino[:90],
        )
        verificar(
            "Nunca se cae a «sub», que es un seudónimo por aplicación",
            "grupo autorizado" not in destino,
            "confundirlos rechazaría a TODO el mundo diciendo que no está en el grupo",
        )
        FALSO.sin_oid = False

        # ── El cambio de esquema sobre una base en uso ───────────────────────
        print("\n── Una base que YA existía recibe columnas E ÍNDICES ────────────────")

        # La instalación de la entidad no nace vacía: lleva meses trabajando, y su tabla de
        # usuarios no tiene las columnas del directorio. `create_all` no toca las tablas que
        # ya existen, así que el sistema arrancaría con normalidad y fallaría en la primera
        # consulta que las mencione. Esto comprueba el camino que de verdad se va a recorrer.
        import sqlite3 as _sq3
        import tempfile as _tmp
        from sqlalchemy import create_engine as _crear, inspect as _inspeccionar
        from app.core.migraciones import asegurar_columnas, asegurar_indices

        _carpeta = _tmp.mkdtemp(prefix="sgr-esquema-")
        _ruta = f"{_carpeta}/preexistente.db"
        _con = _sq3.connect(_ruta)
        _con.execute(
            "CREATE TABLE usuario (id INTEGER PRIMARY KEY, usuario VARCHAR(60), "
            "nombre VARCHAR(160), clave_hash VARCHAR(255), activo BOOLEAN)"
        )
        _con.execute("INSERT INTO usuario VALUES (1,'admin','Administrador','x',1)")
        _con.commit()
        _con.close()

        _motor = _crear(f"sqlite:///{_ruta}")
        agregadas = asegurar_columnas(_motor)
        creados = asegurar_indices(_motor)
        _insp = _inspeccionar(_motor)
        _cols = {c["name"] for c in _insp.get_columns("usuario")}
        _idx = {i["name"] for i in _insp.get_indexes("usuario")}

        verificar(
            "Las cuatro columnas se agregan a una tabla que ya existía",
            {"origen", "entra_oid", "entra_upn", "sincronizado_en"} <= _cols,
            ", ".join(sorted(agregadas)),
        )
        verificar(
            "Y sus ÍNDICES también, que un ALTER TABLE no crea solo",
            {"ix_usuario_origen", "ix_usuario_entra_oid"} <= _idx,
            ", ".join(sorted(creados)) or "ninguno",
        )
        verificar(
            "La fila que ya estaba conserva sus datos y queda como cuenta local",
            _motor.connect().exec_driver_sql(
                "SELECT usuario, origen FROM usuario WHERE id=1"
            ).fetchone() == ("admin", "local"),
            "el administrador existente no se convierte en cuenta del directorio",
        )
        verificar(
            "Ejecutarlo otra vez no duplica nada",
            asegurar_columnas(_motor) == [] and asegurar_indices(_motor) == [],
            "es idempotente: arrancar el sistema mil veces da el mismo resultado",
        )
        # El relleno del subproceso LEE la criticidad del proceso, así que depende de que la
        # del proceso ya esté traducida. Con el orden invertido —como estuvo— todos los
        # subprocesos heredaban «Bajo» y el error no se veía: la columna existía y su valor
        # era válido, solo que equivocado.
        _c2 = _sq3.connect(_ruta)
        _c2.execute("CREATE TABLE IF NOT EXISTS proceso (id INTEGER PRIMARY KEY, "
                    "codigo VARCHAR(20), nombre VARCHAR(200), critico BOOLEAN NOT NULL DEFAULT 0)")
        _c2.execute("CREATE TABLE IF NOT EXISTS subproceso (id INTEGER PRIMARY KEY, "
                    "codigo VARCHAR(24), nombre VARCHAR(200), proceso_id INTEGER)")
        _c2.execute("INSERT INTO proceso (id, codigo, nombre, critico) "
                    "VALUES (1,'PR-900','Crítico',1)")
        _c2.execute("INSERT INTO subproceso (id, codigo, nombre, proceso_id) "
                    "VALUES (1,'PR-900.1','Su tramo',1)")
        _c2.commit()
        _c2.close()

        _motor2 = _crear(f"sqlite:///{_ruta}")
        _agregadas2 = asegurar_columnas(_motor2)
        from app.core.migraciones import aplicar_rellenos as _rellenar
        _rellenar(_motor2, _agregadas2)
        with _motor2.connect() as _cx:
            _fila = _cx.exec_driver_sql(
                "SELECT p.criticidad, s.criticidad FROM proceso p "
                "JOIN subproceso s ON s.proceso_id = p.id WHERE p.codigo='PR-900'"
            ).fetchone()
        _motor2.dispose()
        verificar(
            "El subproceso hereda la criticidad YA traducida de su proceso",
            _fila == ("Alto", "Alto"),
            f"proceso={_fila[0]} · subproceso={_fila[1]}",
        )

        _motor.dispose()

        # ── Cuando Azure falla ───────────────────────────────────────────────
        print("\n── Cuando Azure no responde, el sistema sigue en pie ────────────────")

        FALSO.falla_siempre = 403
        r = cliente.post("/api/directorio/sincronizar", headers=cab)
        cuerpo = r.json()
        error = cuerpo.get("error") or {}
        detalles = error.get("detalles") if isinstance(error, dict) else cuerpo.get("detalles")
        verificar("Un 403 de Graph se explica en términos accionables",
                  r.status_code == 400
                  and any("consentimiento" in d.lower() for d in (detalles or [])),
                  str(detalles)[:90])

        cab = ingresar_admin(cliente)
        verificar("El administrador entra igual con Azure caído", bool(cab))
        FALSO.falla_siempre = None

    print()
    print("  " + "─" * 68)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones del directorio corporativo pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
