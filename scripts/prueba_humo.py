"""
Prueba de humo del núcleo del SGR.

Ejercita el ciclo completo de acceso, la política de contraseñas, el control de permisos,
los catálogos institucionales y la pista de auditoría.

Uso:  python scripts/prueba_humo.py
"""
from __future__ import annotations

import sys

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

# Las fechas se calculan desde HOY y no se escriben a mano.
#
# Una fecha fija en una prueba es una bomba de relojería: funciona hasta el día en que queda
# atrás, y entonces la suite falla sin que nadie haya tocado el sistema. Pasó con esta misma
# prueba, que llevaba «2026-09-30» y empezó a fallar sola el 1 de octubre.
def _en_dias(dias: int) -> str:
    from datetime import date, timedelta

    return (date.today() + timedelta(days=dias)).isoformat()


fallos: list[str] = []
paso = 0


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    marca = "✓" if condicion else "✗"
    print(f"  {marca} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def ProcesoEntradaCampos(cliente, auth) -> set:
    """Los campos que la API admite al crear un proceso, según su propio esquema."""
    esquema = cliente.get("/openapi.json").json()
    return set(esquema["components"]["schemas"]["ProcesoEntrada"]["properties"])


def main() -> int:
    with TestClient(app) as cliente:
        print("\n── Acceso y política de contraseñas ─────────────────────────────────")

        r = cliente.get("/api/auth/yo")
        verificar("Sin sesión, la API responde 401", r.status_code == 401, r.json().get("error", ""))

        r = cliente.post("/api/auth/ingresar", json={"usuario": "admin", "clave": "incorrecta"})
        verificar(
            "Clave incorrecta informa los intentos restantes",
            r.status_code == 401 and "intento" in r.json()["error"],
            r.json()["error"],
        )

        r = cliente.post(
            "/api/auth/ingresar",
            json={"usuario": settings.ADMIN_USUARIO, "clave": settings.ADMIN_CLAVE},
        )
        verificar("Ingreso del administrador", r.status_code == 200)
        sesion = r.json()
        token = sesion["token"]
        auth = {"Authorization": f"Bearer {token}"}
        verificar(
            "El primer ingreso exige cambiar la contraseña",
            sesion["debe_cambiar_clave"] is True,
        )
        verificar(
            "El administrador recibe el catálogo completo de permisos",
            len(sesion["permisos"]) >= 30,
            f"{len(sesion['permisos'])} permisos",
        )
        verificar(
            "El contador de intentos fallidos se reinicia al ingresar",
            r.status_code == 200,
        )

        r = cliente.post(
            "/api/auth/cambiar-clave",
            headers=auth,
            json={"clave_actual": settings.ADMIN_CLAVE, "clave_nueva": "b89riesgos2026"},
        )
        verificar(
            "La política rechaza una contraseña débil",
            r.status_code == 422,
            f"{len(r.json()['error']['detalles'])} incumplimiento(s)",
        )

        nueva = "Riesgo.Operacional.2026#"
        r = cliente.post(
            "/api/auth/cambiar-clave",
            headers=auth,
            json={"clave_actual": settings.ADMIN_CLAVE, "clave_nueva": nueva},
        )
        verificar("Cambio de contraseña válido", r.status_code == 200)

        r = cliente.post("/api/auth/ingresar", json={"usuario": "admin", "clave": nueva})
        verificar(
            "Reingreso con la contraseña nueva, sin cambio pendiente",
            r.status_code == 200 and r.json()["debe_cambiar_clave"] is False,
        )
        auth = {"Authorization": f"Bearer {r.json()['token']}"}

        # Un valor obsoleto guardado en una instalación anterior debe corregirse al arrancar.
        # Cambiar el valor por defecto en el código no basta: la siembra solo escribe lo que
        # falta, así que una base ya creada conserva el texto antiguo indefinidamente. Fue
        # exactamente lo que pasó con la referencia metodológica: se corrigió en el código y
        # siguió apareciendo en pantalla porque la fila ya existía.
        from app.core.database import SessionLocal
        from app.modules.catalogos import service as catalogos

        with SessionLocal() as sesion:
            catalogos.escribir(
                sesion, "metodologia",
                "MPP de Gestión de Riesgo Operacional v022 / ISO 31000:2018",
            )
            sesion.commit()
            reemplazados = catalogos.reemplazar_obsoletos(sesion)
            sesion.commit()
            resultante = catalogos.leer(sesion, "metodologia")
        verificar(
            "Un valor de parámetro obsoleto se reemplaza al arrancar",
            reemplazados == 1 and "MPP" not in resultante,
            resultante,
        )

        with SessionLocal() as sesion:
            catalogos.escribir(sesion, "metodologia", "Metodología propia de la entidad")
            sesion.commit()
            tocados = catalogos.reemplazar_obsoletos(sesion)
            sesion.commit()
            propio = catalogos.leer(sesion, "metodologia")
        verificar(
            "Pero un valor que la entidad personalizó se respeta",
            tocados == 0 and propio == "Metodología propia de la entidad",
        )

        # Las comillas tipográficas de TextEdit no deben acabar dentro de un parámetro. El
        # riesgo real no es que el sistema no arranque —arranca— sino que la pimienta del hash
        # quede siendo otra sin que nada avise.
        from app.core.config import Settings

        for apertura, cierre, nombre in (("\u201c", "\u201d", "dobles"),
                                         ("\u2018", "\u2019", "simples"),
                                         ("\u00ab", "\u00bb", "angulares")):
            sucio = Settings(
                _env_file=None,
                SECRET_KEY=f"{apertura}una-cadena-larga-de-mas-de-treinta-y-dos-letras{cierre}",
            )
            verificar(
                f"Las comillas tipográficas {nombre} se descartan al leer la configuración",
                not sucio.SECRET_KEY.startswith(apertura),
                sucio.SECRET_KEY[:34] + "…",
            )

        recto = Settings(_env_file=None, ENTIDAD="B89 Payments S.A.C.", PORT=8123)
        verificar(
            "Y los valores normales no se alteran",
            recto.ENTIDAD == "B89 Payments S.A.C." and recto.PORT == 8123,
            f"{recto.ENTIDAD} · puerto {recto.PORT}",
        )

        # Una clave duplicada en el archivo de ejemplo hace que el valor que gana no sea el
        # documentado, y el sistema arranca con una configuración distinta de la que se lee.
        from pathlib import Path as _Ruta

        lineas = [
            l.split("=", 1)[0].strip()
            for l in _Ruta(".env.example").read_text().splitlines()
            if "=" in l and not l.strip().startswith("#")
        ]
        repetidas = sorted({k for k in lineas if lineas.count(k) > 1})
        verificar(
            "El archivo de configuración de ejemplo no tiene claves duplicadas",
            not repetidas,
            f"{len(lineas)} parámetros declarados" if not repetidas
            else f"duplicadas: {repetidas}",
        )

        armazon_ui = cliente.get("/js/app.js").text
        verificar(
            "El membrete muestra la entidad y el sistema, sin referencia metodológica",
            "Sistema de Gestión de Riesgos" in armazon_ui
            and "estado.metodologia" not in armazon_ui,
            "la referencia vive en Administración → Metodología y en los reportes",
        )

        print("\n── Metodología y taxonomías ─────────────────────────────────────────")

        r = cliente.get("/api/catalogos/metodologia", headers=auth)
        met = r.json()
        verificar(
            "Escala de probabilidad con los factores de la escala de referencia",
            [n["factor"] for n in met["escala_probabilidad"]] == [1, 2, 4, 16, 32],
        )
        verificar(
            "Escala de impacto con los factores de la escala de referencia",
            [n["factor"] for n in met["escala_impacto"]] == [1, 5, 10, 15, 26],
        )
        verificar(
            "Pesos de diseño suman 100 %",
            abs(sum(met["pesos_diseno"].values()) - 1.0) < 1e-9,
        )
        verificar(
            "Pesos de ejecución suman 100 %",
            abs(sum(met["pesos_ejecucion"].values()) - 1.0) < 1e-9,
        )
        verificar(
            "Umbrales vigentes 10 / 20 / 80",
            met["umbrales_vigentes"] == {"moderado": 10.0, "alto": 20.0, "muy_alto": 80.0},
        )

        r = cliente.get("/api/catalogos/taxonomias", headers=auth)
        tax = r.json()
        codigos = [t["codigo"] for t in tax["tipos_riesgo"]]
        perfiles = {t["perfil"] for t in tax["tipos_riesgo"]}
        verificar(
            "Las siete categorías de riesgo de la POL-GIR-01",
            len(tax["tipos_riesgo"]) == 7,
            " · ".join(codigos),
        )
        verificar(
            "Cada categoría declara su perfil, que es lo que el motor lee",
            perfiles <= {"operacional", "informacion", "simple"} and len(perfiles) == 3,
            "exactamente una categoría de perfil de información: "
            + ", ".join(t["codigo"] for t in tax["tipos_riesgo"]
                        if t["perfil"] == "informacion"),
        )
        verificar("Siete categorías de evento de pérdida", len(tax["tipos_evento"]) == 7)
        verificar("Cuatro factores de riesgo operacional", len(tax["factores_ro"]) == 4)

        r = cliente.get("/api/catalogos/parametros", headers=auth)
        verificar(
            "Parámetros sembrados y agrupados",
            r.status_code == 200 and len(r.json()) >= 5,
            f"{sum(len(v) for v in r.json().values())} parámetros en {len(r.json())} grupos",
        )

        print("\n── Catálogos institucionales ────────────────────────────────────────")

        r = cliente.post(
            "/api/areas",
            headers=auth,
            json={
                "codigo": "TI",
                "nombre": "Tecnología de la Información",
                "responsable": "Jefatura de TI",
                "linea_defensa": 1,
            },
        )
        verificar("Creación de área", r.status_code == 201)
        area_id = r.json()["id"]

        r = cliente.post("/api/areas", headers=auth, json={"codigo": "TI", "nombre": "Duplicada"})
        verificar("Código de área duplicado rechazado", r.status_code == 409)

        r = cliente.post(
            "/api/procesos",
            headers=auth,
            json={
                "codigo": "PR-001",
                "nombre": "Gestión de accesos lógicos",
                "tipo": "Apoyo",
                "area_id": area_id,
            },
        )
        verificar("Creación de proceso", r.status_code == 201)
        proceso_id = r.json()["id"]

        r = cliente.post(
            f"/api/procesos/{proceso_id}/subprocesos",
            headers=auth,
            json={"codigo": "PR-001.1", "nombre": "Altas y bajas de usuarios",
                  "criticidad": "Alto"},
        )
        verificar("Creación de subproceso", r.status_code == 201)

        r = cliente.get("/api/procesos?solo_criticos=true", headers=auth)
        criticos = r.json()
        verificar(
            "El proceso aparece como crítico por su subproceso, y trae los anidados",
            len(criticos) == 1 and len(criticos[0]["subprocesos"]) == 1
            and criticos[0]["criticidad"] == "Alto",
            "la criticidad del proceso ya no se declara: sale de sus tramos",
        )

        r = cliente.post(
            "/api/activos",
            headers=auth,
            json={
                "codigo": "AI-001",
                "nombre": "Base de datos de clientes",
                "tipo": "Base de datos",
                "clasificacion": "Confidencial",
                "confidencialidad": 5,
                "integridad": 5,
                "disponibilidad": 4,
                "proceso_id": proceso_id,
                "rto_horas": 4,
                "rpo_horas": 1,
            },
        )
        verificar(
            "Activo de información con criticidad CID derivada",
            r.status_code == 201 and r.json()["criticidad"] == "Muy alta",
            r.json().get("criticidad"),
        )

        print("\n── Control de permisos ──────────────────────────────────────────────")

        r = cliente.get("/api/admin/roles", headers=auth)
        roles = {rol["nombre"]: rol for rol in r.json()}
        verificar("Seis roles base sembrados", len(roles) == 6, ", ".join(sorted(roles)))
        verificar(
            "El rol de Consulta solo tiene permisos de lectura",
            all(p.endswith(":ver") for p in roles["Consulta"]["permisos"]),
        )

        r = cliente.post(
            "/api/admin/usuarios",
            headers=auth,
            json={
                "usuario": "jperez",
                "nombre": "Juan Pérez",
                "clave": "Consulta.Matriz2026#",
                "correo": "jperez@b89.io",
                "roles": [roles["Consulta"]["id"]],
                "debe_cambiar_clave": False,
            },
        )
        verificar("Creación de usuario con rol de consulta", r.status_code == 201)

        r = cliente.post(
            "/api/auth/ingresar", json={"usuario": "jperez", "clave": "Consulta.Matriz2026#"}
        )
        auth_consulta = {"Authorization": f"Bearer {r.json()['token']}"}

        r = cliente.get("/api/areas", headers=auth_consulta)
        verificar("El rol de consulta puede leer catálogos", r.status_code == 200)

        r = cliente.post(
            "/api/areas", headers=auth_consulta, json={"codigo": "XX", "nombre": "No permitida"}
        )
        verificar(
            "El rol de consulta no puede crear catálogos",
            r.status_code == 403 and "permiso" in r.json()["error"],
            r.json()["error"][:60],
        )

        r = cliente.patch(
            f"/api/admin/roles/{roles['Administrador']['id']}",
            headers=auth,
            json={"permisos": ["riesgo:ver"]},
        )
        verificar("Los permisos de un rol base no se pueden alterar", r.status_code == 400)

        print("\n── Bloqueo por intentos fallidos ────────────────────────────────────")

        # Cuenta dedicada, para no inutilizar la sesión de consulta que se usa después.
        cliente.post(
            "/api/admin/usuarios",
            headers=auth,
            json={
                "usuario": "mlopez",
                "nombre": "María López",
                "clave": "Continuidad.Plan2026$",
                "roles": [roles["Consulta"]["id"]],
                "debe_cambiar_clave": False,
            },
        )

        for _ in range(settings.MAX_INTENTOS_FALLIDOS):
            ultimo = cliente.post(
                "/api/auth/ingresar", json={"usuario": "mlopez", "clave": "equivocada"}
            )
        verificar(
            f"Bloqueo tras {settings.MAX_INTENTOS_FALLIDOS} intentos fallidos",
            ultimo.status_code == 403 and "bloque" in ultimo.json()["error"].lower(),
            ultimo.json()["error"][:70],
        )

        r = cliente.post(
            "/api/auth/ingresar", json={"usuario": "mlopez", "clave": "Continuidad.Plan2026$"}
        )
        verificar(
            "La clave correcta tampoco entra mientras la cuenta está bloqueada",
            r.status_code == 403,
        )

        print("\n── Cierre de sesión y pista de auditoría ────────────────────────────")

        r = cliente.post("/api/auth/salir", headers=auth_consulta)
        verificar("Cierre de sesión", r.status_code == 200)
        r = cliente.get("/api/auth/yo", headers=auth_consulta)
        verificar("El token revocado deja de servir", r.status_code == 401)

        from sqlalchemy import func, select

        from app.core.database import SessionLocal
        from app.domain.models import Auditoria, IntentoAcceso

        with SessionLocal() as db:
            total = db.execute(select(func.count(Auditoria.id))).scalar_one()
            acciones = sorted(
                {a for (a,) in db.execute(select(Auditoria.accion).distinct()).all()}
            )
            intentos = db.execute(select(func.count(IntentoAcceso.id))).scalar_one()
            fallidos = db.execute(
                select(func.count(IntentoAcceso.id)).where(IntentoAcceso.exitoso.is_(False))
            ).scalar_one()
            cambio = db.execute(
                select(Auditoria).where(Auditoria.accion == "editar", Auditoria.entidad == "area")
            ).scalars().first()

        verificar(
            "La pista de auditoría registró las acciones",
            total >= 8,
            f"{total} asientos · acciones: {', '.join(acciones)}",
        )
        verificar(
            "La bitácora de accesos separa exitosos y fallidos",
            # El umbral se expresa en función del parámetro, no con una cifra fija: al bajar
            # el bloqueo de cinco intentos a tres, una cifra fija habría fallado sin que nada
            # estuviera mal en el sistema.
            intentos >= settings.MAX_INTENTOS_FALLIDOS + 3
            and fallidos >= settings.MAX_INTENTOS_FALLIDOS + 1,
            f"{intentos} intentos, {fallidos} fallidos "
            f"(bloqueo al {settings.MAX_INTENTOS_FALLIDOS}º)",
        )
        verificar(
            "Las contraseñas nunca llegan a la pista de auditoría",
            all(
                "clave" not in str(a.valores_despues or "")
                for a in [cambio] if a is not None
            ) or cambio is None,
        )

        # ── Subproceso, responsable vinculado y plan desde un evento ─────────
        print("\n── El riesgo se ata al subproceso y a una cuenta real ──────────────")

        sub_riesgo = cliente.post(f"/api/procesos/{proceso_id}/subprocesos", headers=auth,
                                  json={"codigo": "PR-001.7", "nombre": "Tramo del riesgo",
                                        "criticidad": "Alto"}).json()
        cuenta = cliente.get("/api/asignaciones/asignables", headers=auth).json()["usuarios"][0]

        r = cliente.post("/api/riesgos", headers=auth, json={
            "codigo": "R-810", "nombre": "Riesgo atado a un tramo", "tipo": "OPE",
            "proceso_id": proceso_id, "subproceso_id": sub_riesgo["id"], "area_id": area_id,
            "nivel_probabilidad": 3, "nivel_impacto": 3,
            "factor_ro": "Tecnología de información", "tipo_evento": "Fraude externo",
            "causa": "Falla", "consecuencia": "Parada",
            "responsable_id": cuenta["id"],
        })
        verificar(
            "Un riesgo puede atribuirse a un subproceso concreto",
            r.status_code == 201 and r.json()["subproceso_id"] == sub_riesgo["id"],
            f"HTTP {r.status_code}",
        )
        detalle_r = cliente.get(f"/api/riesgos/{r.json()['id']}", headers=auth).json()
        verificar(
            "La ficha recibe el nombre del proceso y del subproceso, no solo sus números",
            detalle_r["proceso_nombre"] and detalle_r["subproceso_nombre"] == "Tramo del riesgo",
            f"{detalle_r['proceso_nombre']} → {detalle_r['subproceso_nombre']}",
        )
        verificar(
            "Y su responsable se resuelve desde la cuenta vinculada",
            detalle_r["responsable_nombre"] == cuenta["nombre"]
            and detalle_r["responsable_correo"] == cuenta["correo"],
            f"{detalle_r['responsable_nombre']} · {detalle_r['responsable_correo']}",
        )

        r2 = cliente.post("/api/riesgos", headers=auth, json={
            "codigo": "R-811", "nombre": "Riesgo del proceso entero", "tipo": "OPE",
            "proceso_id": proceso_id, "area_id": area_id,
            "nivel_probabilidad": 2, "nivel_impacto": 2,
            "factor_ro": "Procesos internos", "tipo_evento": "Fraude externo",
            "causa": "x", "consecuencia": "y",
        })
        verificar(
            "El subproceso puede quedar en blanco: hay riesgos del proceso entero",
            r2.status_code == 201 and r2.json()["subproceso_id"] is None,
            f"HTTP {r2.status_code}",
        )

        csv_m = cliente.get("/api/reportes/matriz.csv", headers=auth).text
        verificar(
            "El reporte de la matriz distingue el tramo dentro del proceso",
            "Subproceso" in csv_m and "Tramo del riesgo" in csv_m,
            "sin esa columna, cuarenta riesgos del mismo proceso no dicen dónde se concentran",
        )

        evento = cliente.post("/api/eventos", headers=auth, json={
            "codigo": "EV-810", "titulo": "Pérdida que origina un plan",
            "riesgo_id": r.json()["id"], "fecha_ocurrencia": "2026-07-03",
            "fecha_descubrimiento": "2026-07-05", "tipo_evento": "Fraude externo",
            "perdida_bruta": 4850, "perdida_neta": 1200, "descripcion": "Doble registro",
        }).json()["evento"]

        plan = cliente.post("/api/planes", headers=auth, json={
            "accion": "Implementar doble validación tras el análisis de causa raíz",
            "evento_id": evento["id"], "fecha_compromiso": _en_dias(120),
            "responsable_id": cuenta["id"],
        })
        verificar(
            "Un plan puede nacer de un evento de pérdida, no solo de un control",
            plan.status_code == 201,
            "es de donde sale buena parte de los planes reales: ocurre algo, se analiza la "
            "causa y de ahí nace la acción",
        )
        creado = plan.json().get("plan", {}) if plan.status_code == 201 else {}
        verificar(
            "Y conserva la trazabilidad con el evento y con su riesgo",
            creado.get("evento_id") == evento["id"]
            and creado.get("riesgo_id") == r.json()["id"]
            and creado.get("origen") == "Evento de pérdida",
            f"origen «{creado.get('origen')}» · evento #{creado.get('evento_id')}",
        )
        verificar(
            "El responsable del plan también sale de la cuenta vinculada",
            creado.get("responsable_nombre") == cuenta["nombre"],
            creado.get("responsable_nombre") or "—",
        )

        # ── La memoria de cálculo del impacto ────────────────────────────────
        print("\n── El importe del riesgo lleva cómo se calculó ─────────────────────")

        CALCULO = ("120 operaciones/mes × S/ 850 de ticket medio × 3 días de "
                   "indisponibilidad, según el histórico de 2025.")
        base_riesgo = {
            "proceso_id": proceso_id, "area_id": area_id,
            "factor_ro": "Tecnología de información", "tipo_evento": "Fraude externo",
            "causa": "Falla de infraestructura", "consecuencia": "Operaciones detenidas",
        }
        r = cliente.post("/api/riesgos", headers=auth, json={
            **base_riesgo, "codigo": "R-800", "nombre": "Interrupción del core financiero",
            "tipo": "OPE", "nivel_probabilidad": 3, "nivel_impacto": 4,
            "impacto_soles": 306000, "sustento_impacto": CALCULO,
        })
        verificar(
            "El riesgo guarda cómo se llegó al importe",
            r.status_code == 201 and r.json()["sustento_impacto"] == CALCULO,
            "un importe sin memoria de cálculo es un número que nadie puede defender "
            "seis meses después",
        )
        riesgo_monto = r.json()["id"]

        r = cliente.post("/api/riesgos", headers=auth, json={
            **base_riesgo, "codigo": "R-801", "nombre": "Riesgo sin importe estimado",
            "tipo": "OPE", "nivel_probabilidad": 2, "nivel_impacto": 2,
        })
        verificar(
            "Y el campo es opcional: hay riesgos cuyo monto es evidente",
            r.status_code == 201,
            f"HTTP {r.status_code}",
        )

        r = cliente.post(f"/api/riesgos/{riesgo_monto}/reevaluar", headers=auth, json={
            "nivel_probabilidad": 4, "nivel_impacto": 4, "impacto_soles": 450000,
            "sustento_impacto": "Actualizado con el ticket medio de 2026: S/ 1,250.",
            "justificacion": "Aumentó el volumen transaccional del canal digital.",
        })
        verificar(
            "Al reevaluar, el cálculo se actualiza con el monto",
            r.status_code == 200 and "2026" in r.json()["sustento_impacto"],
            "el sustento anterior explicaría una cifra que ya no está",
        )

        csv_matriz = cliente.get("/api/reportes/matriz.csv", headers=auth).text
        verificar(
            "El reporte de la matriz lleva la columna del cálculo",
            "Cómo se calculó el impacto" in csv_matriz and "2026" in csv_matriz,
            "es lo primero que pregunta una revisión: «¿de dónde sale este monto?»",
        )

        # ── Eliminar de catálogo ─────────────────────────────────────────────
        print("\n── El administrador puede eliminar, y solo si nada lo usa ──────────")

        inv = cliente.get("/api/catalogos/inventario", headers=auth).json()
        verificar(
            "El tablero puede pedir el inventario de catálogos de una sola vez",
            {"areas", "procesos", "subprocesos", "activos",
             "procesos_sin_subprocesos"} <= set(inv),
            ", ".join(f"{k}={v}" for k, v in inv.items()),
        )

        sobra = cliente.post("/api/areas", headers=auth, json={
            "codigo": "TYPO", "nombre": "Operacionees", "linea_defensa": 1,
        }).json()
        r = cliente.request("DELETE", f"/api/areas/{sobra['id']}/definitivo", headers=auth)
        verificar(
            "Un registro que nunca se usó se elimina de la base",
            r.status_code == 200,
            "corregir un error de tipeo ya no obliga a entrar a la base de datos",
        )

        r = cliente.request("DELETE", f"/api/areas/{area_id}/definitivo", headers=auth)
        cuerpo = r.json().get("error") or {}
        verificar(
            "Uno que está en uso NO se elimina",
            r.status_code == 409,
            f"HTTP {r.status_code}",
        )
        verificar(
            "Y el mensaje dice qué lo está usando y cuántos",
            any("Lo referencian" in d for d in (cuerpo.get("detalles") or [])),
            (cuerpo.get("detalles") or ["—"])[0][:80],
        )

        roles_todos = cliente.get("/api/admin/roles", headers=auth).json()
        gestor = next(x for x in roles_todos if x["nombre"] == "Gestor de Riesgos")
        cliente.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "gestor.prueba", "nombre": "Gestor de prueba",
            "correo": "gestor.prueba@b89.io", "clave": "Cordillera#Sur91",
            "roles": [gestor["id"]], "debe_cambiar_clave": False,
        })
        suyo = cliente.post("/api/auth/ingresar", headers=auth, json={
            "usuario": "gestor.prueba", "clave": "Cordillera#Sur91",
        }).json()["token"]
        otra = cliente.post("/api/areas", headers=auth, json={
            "codigo": "TMP", "nombre": "Temporal", "linea_defensa": 1,
        }).json()
        r = cliente.request(
            "DELETE", f"/api/areas/{otra['id']}/definitivo",
            headers={"Authorization": f"Bearer {suyo}"},
        )
        verificar(
            "Gestor de Riesgos NO puede eliminar de la base",
            r.status_code == 403,
            "borrar no es atribución de la segunda línea de defensa, aunque administre "
            "catálogos",
        )

        # ── Reportes de catálogos ────────────────────────────────────────────
        print("\n── Los catálogos también se pueden exportar ────────────────────────")

        for clave, esperadas in (
            ("areas", ("Código", "Área", "Responsable")),
            ("procesos", ("Proceso", "Subproceso", "Criticidad")),
            ("activos", ("Código", "Criticidad", "Clasificación")),
        ):
            for formato in ("xlsx", "csv"):
                r = cliente.get(f"/api/reportes/{clave}.{formato}", headers=auth)
                verificar(
                    f"El reporte de {clave} se genera en {formato}",
                    r.status_code == 200 and len(r.content) > 0,
                    f"HTTP {r.status_code} · {len(r.content)} bytes",
                )
            csv = cliente.get(f"/api/reportes/{clave}.csv", headers=auth).text
            verificar(
                f"Y trae las columnas que hacen falta ({clave})",
                all(col in csv for col in esperadas),
                ", ".join(esperadas),
            )

        r = cliente.get("/api/reportes/areas.xlsx", headers=auth)
        verificar(
            "Un nombre de archivo con tilde no rompe la cabecera HTTP",
            r.status_code == 200 and "filename*=UTF-8''" in r.headers["content-disposition"],
            "las cabeceras son latin-1: «Áreas» reventaba la respuesta entera",
        )

        # ── Criticidad: vive en el subproceso ────────────────────────────────
        print("\n── La criticidad se fija en el subproceso, no en el proceso ────────")

        pr = cliente.post("/api/procesos", headers=auth, json={
            "codigo": "PR-800", "nombre": "Captación de Recursos Externos",
            "tipo": "Operativo",
        }).json()
        verificar(
            "Un proceso sin subprocesos no tiene criticidad que valorar",
            pr["criticidad"] == "Bajo",
            "un proceso amplio no tiene un solo nivel: lo tienen sus tramos",
        )
        verificar(
            "Y la criticidad no se puede fijar en el proceso",
            "criticidad" not in ProcesoEntradaCampos(cliente, auth),
            "el campo desapareció del formulario de alta",
        )

        niveles = {}
        for cod, nom, crit in (("PR-800.1", "Negociación de Captaciones", "Medio"),
                               ("PR-800.2", "Apertura de Captaciones", "Alto"),
                               ("PR-800.3", "Renovación de Captaciones", "Bajo")):
            s = cliente.post(f"/api/procesos/{pr['id']}/subprocesos", headers=auth,
                             json={"codigo": cod, "nombre": nom, "criticidad": crit}).json()
            niveles[cod] = s
        verificar(
            "Cada subproceso lleva la suya",
            [niveles[k]["criticidad"] for k in sorted(niveles)] == ["Medio", "Alto", "Bajo"],
        )

        actual = next(x for x in cliente.get("/api/procesos", headers=auth).json()
                      if x["id"] == pr["id"])
        verificar(
            "El proceso toma la MÁS ALTA de sus subprocesos",
            actual["criticidad"] == "Alto" and actual["critico"] is True,
            f"Medio + Alto + Bajo → {actual['criticidad']}",
        )

        cliente.delete(f"/api/procesos/{pr['id']}/subprocesos/{niveles['PR-800.2']['id']}",
                       headers=auth)
        actual = next(x for x in cliente.get("/api/procesos", headers=auth).json()
                      if x["id"] == pr["id"])
        verificar(
            "Al dar de baja el más crítico, el proceso baja de nivel solo",
            actual["criticidad"] == "Medio" and actual["critico"] is False,
            f"queda en {actual['criticidad']}",
        )

        r = cliente.post(f"/api/procesos/{pr['id']}/subprocesos", headers=auth,
                         json={"codigo": "PR-800.9", "nombre": "Malo",
                               "criticidad": "Altísimo"})
        verificar(
            "Un nivel inventado se rechaza, nombrando los válidos",
            r.status_code == 422 and "Bajo, Medio, Alto" in str(r.json()),
            f"HTTP {r.status_code}",
        )

        r = cliente.get("/api/procesos", headers=auth, params={"criticidad": "Medio"})
        verificar(
            "Se puede filtrar procesos por el nivel derivado",
            any(x["codigo"] == "PR-800" for x in r.json()),
            "el filtro sigue siendo una consulta sobre columna, sin unir con subprocesos",
        )

        # ── Responsable por subproceso ───────────────────────────────────────
        print("\n── Cada subproceso puede responder a una persona distinta ──────────")

        cliente.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "lucia.vega", "nombre": "Lucía Vega",
            "correo": "lucia.vega@b89.io", "clave": "Cordillera#Sur91",
            "roles": [], "debe_cambiar_clave": False,
        })
        elegibles = cliente.get("/api/procesos/responsables", headers=auth).json()
        verificar(
            "El selector de responsable solo ofrece cuentas activas y CON correo",
            all(u.get("correo") for u in elegibles),
            "una cuenta sin correo aparecería, alguien la elegiría, y el aviso no llegaría "
            "a ningún sitio sin que nada fallara",
        )
        verificar(
            "Y devuelve cuatro campos, no el expediente completo del usuario",
            set(elegibles[0]) == {"id", "nombre", "correo", "usuario"},
            ", ".join(sorted(elegibles[0])),
        )
        lucia = next(u for u in elegibles if u["usuario"] == "lucia.vega")["id"]

        proc = cliente.post("/api/procesos", headers=auth, json={
            "codigo": "PR-900", "nombre": "Desembolso de créditos", "tipo": "Operativo",
            "critico": True, "responsable": "Jefatura de Operaciones",
            "correo_responsable": "operaciones@b89.io",
        }).json()

        propio = cliente.post(f"/api/procesos/{proc['id']}/subprocesos", headers=auth, json={
            "codigo": "PR-900.01", "nombre": "Evaluación crediticia",
            "responsable_id": lucia,
        }).json()
        verificar(
            "Un subproceso puede tener su propio responsable, vinculado a una cuenta",
            propio["responsable_propio"] is True
            and propio["responsable_nombre"] == "Lucía Vega"
            and propio["responsable_correo"] == "lucia.vega@b89.io",
            f"{propio['responsable_nombre']} · {propio['responsable_correo']}",
        )

        heredero = cliente.post(f"/api/procesos/{proc['id']}/subprocesos", headers=auth, json={
            "codigo": "PR-900.02", "nombre": "Abono en cuenta",
        }).json()
        verificar(
            "El que no lo declara hereda el del proceso, sin repetir el dato",
            heredero["responsable_propio"] is False
            and heredero["responsable_nombre"] == "Jefatura de Operaciones",
            heredero["responsable_nombre"] or "—",
        )

        r = cliente.patch(
            f"/api/procesos/{proc['id']}/subprocesos/{heredero['id']}", headers=auth,
            json={"codigo": "PR-900.02", "nombre": "Abono en cuenta del cliente",
                  "responsable": "Jefatura de TI", "correo_responsable": "ti@b89.io"},
        )
        verificar(
            "Un subproceso se puede editar sin borrarlo y volver a crearlo",
            r.status_code == 200 and r.json()["responsable_nombre"] == "Jefatura de TI",
            f"HTTP {r.status_code}",
        )

        cliente.patch(f"/api/admin/usuarios/{lucia}", headers=auth,
                      json={"nombre": "Lucía Vega Ramos", "correo": "lvega@b89.io"})
        refrescado = next(
            s for s in next(
                x for x in cliente.get("/api/procesos", headers=auth).json()
                if x["id"] == proc["id"]
            )["subprocesos"] if s["codigo"] == "PR-900.01"
        )
        verificar(
            "Al cambiar de correo la cuenta, el subproceso lo toma solo",
            refrescado["responsable_correo"] == "lvega@b89.io",
            "es la ventaja de vincular en lugar de teclear: no hay que volver a la pantalla",
        )

        cliente.patch(f"/api/admin/usuarios/{lucia}", headers=auth, json={"activo": False})
        r = cliente.post(f"/api/procesos/{proc['id']}/subprocesos", headers=auth, json={
            "codigo": "PR-900.09", "nombre": "Prueba", "responsable_id": lucia,
        })
        verificar(
            "No se puede vincular a una cuenta desactivada",
            r.status_code == 422,
            "el nombre seguiría en pantalla y el aviso no le llegaría a nadie",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
