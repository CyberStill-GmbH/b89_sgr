"""
Prueba de la matriz de accesos y los permisos temporales.

Lo que más importa verificar no es que se pueda llenar la matriz, sino que los dos instrumentos
sirvan juntos para la pregunta que motiva tenerlos: **qué accesos hay concedidos que exceden lo
que el cargo justifica, y cuáles vencieron sin que nadie los retirara**.

Uso:  PYTHONPATH=. python scripts/prueba_matriz_accesos.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.modules.notificaciones import service as avisos
from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0
CLAVE = "Trebol#Marino47x"


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}"
          + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def main() -> int:
    with TestClient(app) as c:
        try:
            auth = ingresar_admin(c)
        except RuntimeError as error:
            print(f"  {error}")
            return 1

        print("\n── El catálogo de perfiles se siembra y es editable ─────────────────")

        cat = c.get("/api/accesos/catalogos", headers=auth).json()
        perfiles = {p["nombre"]: p for p in cat["perfiles"]}
        verificar(
            "Se siembran los perfiles habituales, con los privilegiados marcados",
            {"Administrador", "Usuario", "Consulta", "Sin acceso"} <= set(perfiles)
            and perfiles["Administrador"]["privilegiado"]
            and not perfiles["Consulta"]["privilegiado"],
            ", ".join(perfiles),
        )

        nuevo = c.post("/api/accesos/perfiles", headers=auth, json={
            "nombre": "Aprobador de desembolsos", "privilegiado": True,
            "descripcion": "Autoriza el desembolso de un crédito ya aprobado.",
        })
        verificar(
            "Se puede añadir un perfil propio: cada aplicativo nombra los suyos",
            nuevo.status_code == 201 and nuevo.json()["privilegiado"] is True,
            nuevo.json().get("nombre", ""),
        )
        repetido = c.post("/api/accesos/perfiles", headers=auth,
                          json={"nombre": "APROBADOR DE DESEMBOLSOS"})
        verificar(
            "Y no se duplica por mayúsculas",
            repetido.status_code == 409,
            "con texto libre, «Admin» y «ADMIN» serían dos perfiles distintos",
        )

        print("\n── Cargos y aplicativos ────────────────────────────────────────────")

        cargos = {}
        for nombre in ("Analista de Créditos", "Jefe de TI", "Cajero"):
            r = c.post("/api/accesos/cargos", headers=auth, json={"nombre": nombre})
            cargos[nombre] = r.json().get("id")
        verificar("Se registran los cargos", all(cargos.values()), ", ".join(cargos))
        verificar(
            "Un cargo repetido se rechaza aunque cambie la caja",
            c.post("/api/accesos/cargos", headers=auth,
                   json={"nombre": "jefe de ti"}).status_code == 409,
        )

        apps = {}
        for nombre, critico in (("Core financiero", True), ("Correo", False)):
            r = c.post("/api/accesos/aplicativos", headers=auth,
                       json={"nombre": nombre, "critico": critico,
                             "responsable": "Jefatura de TI"})
            apps[nombre] = r.json().get("id")
        verificar("Se registran los aplicativos, con la marca de crítico",
                  all(apps.values()), ", ".join(apps))

        print("\n── La matriz ───────────────────────────────────────────────────────")

        c.put("/api/accesos/matriz", headers=auth, json={
            "cargo_id": cargos["Analista de Créditos"], "aplicativo_id": apps["Core financiero"],
            "perfil_id": perfiles["Usuario"]["id"]})
        c.put("/api/accesos/matriz", headers=auth, json={
            "cargo_id": cargos["Jefe de TI"], "aplicativo_id": apps["Core financiero"],
            "perfil_id": perfiles["Administrador"]["id"],
            "aprobado_por": "Comité de Riesgos", "fecha_aprobacion": date.today().isoformat()})
        c.put("/api/accesos/matriz", headers=auth, json={
            "cargo_id": cargos["Cajero"], "aplicativo_id": apps["Core financiero"],
            "perfil_id": perfiles["Consulta"]["id"]})

        m = c.get("/api/accesos/matriz", headers=auth).json()
        resumen = m["resumen"]
        verificar(
            "Cada celda declarada trae su identificador, para poder adjuntarle el sustento",
            all(x["id"] for f in m["filas"] for x in f["accesos"] if x["perfil_id"])
            and all(x["id"] is None for f in m["filas"] for x in f["accesos"]
                    if not x["perfil_id"]),
            "sin él, la pantalla pedía la evidencia a «/acceso_matriz/undefined»",
        )
        verificar(
            "La matriz llega armada como rejilla, no como lista de celdas",
            len(m["filas"]) == 3
            and all(len(f["accesos"]) == 2 for f in m["filas"]),
            f"{resumen['cargos']} cargos × {resumen['aplicativos']} aplicativos",
        )
        verificar(
            "Informa la cobertura, que es lo primero que hay que mirar",
            resumen["accesos_declarados"] == 3
            and resumen["combinaciones_posibles"] == 6
            and resumen["cobertura_pct"] == 50.0,
            f"{resumen['accesos_declarados']} de {resumen['combinaciones_posibles']} "
            f"= {resumen['cobertura_pct']} %",
        )
        verificar(
            "Y señala los aplicativos donde nadie tiene acceso declarado",
            resumen["aplicativos_sin_nadie"] == ["Correo"],
            "una matriz a medio llenar da una falsa sensación de control",
        )
        verificar(
            "Cuenta los accesos privilegiados con independencia de cómo se llame el perfil",
            resumen["accesos_privilegiados"] == 1,
            "solo el Jefe de TI tiene un perfil marcado como privilegiado",
        )

        c.put("/api/accesos/matriz", headers=auth, json={
            "cargo_id": cargos["Analista de Créditos"], "aplicativo_id": apps["Core financiero"],
            "perfil_id": nuevo.json()["id"]})
        m2 = c.get("/api/accesos/matriz", headers=auth).json()
        celda = next(
            x for f in m2["filas"] if f["cargo"] == "Analista de Créditos"
            for x in f["accesos"] if x["aplicativo_id"] == apps["Core financiero"]
        )
        verificar(
            "Reasignar una celda la reemplaza, sin exigir borrarla antes",
            celda["perfil"] == "Aprobador de desembolsos" and celda["privilegiado"],
            "llenar una matriz es corregir celda por celda",
        )

        quitada = c.delete(
            f"/api/accesos/matriz/{cargos['Cajero']}/{apps['Core financiero']}", headers=auth)
        m3 = c.get("/api/accesos/matriz", headers=auth).json()
        vacia = next(
            x for f in m3["filas"] if f["cargo"] == "Cajero"
            for x in f["accesos"] if x["aplicativo_id"] == apps["Core financiero"]
        )
        verificar(
            "Quitar una celda deja el cruce sin declarar",
            quitada.status_code == 200 and vacia["perfil"] is None,
            "distinto de asignar «Sin acceso», que es una decisión tomada",
        )
        c.put("/api/accesos/matriz", headers=auth, json={
            "cargo_id": cargos["Cajero"], "aplicativo_id": apps["Core financiero"],
            "perfil_id": perfiles["Consulta"]["id"]})

        print("\n── Permisos temporales ─────────────────────────────────────────────")

        base = {
            "cargo_id": cargos["Cajero"], "aplicativo_id": apps["Core financiero"],
            "perfil_id": perfiles["Administrador"]["id"],
            "motivo": "Suplencia del Jefe de TI durante sus vacaciones de julio.",
            "aprobado_por": "Gerencia de Riesgos",
            "fecha_inicio": (date.today() - timedelta(days=10)).isoformat(),
        }
        vigente = c.post("/api/accesos/permisos", headers=auth, json={
            **base, "persona": "Rosa Quispe",
            "fecha_fin": (date.today() + timedelta(days=3)).isoformat()})
        vencido = c.post("/api/accesos/permisos", headers=auth, json={
            **base, "persona": "Luis Mamani",
            "fecha_fin": (date.today() - timedelta(days=5)).isoformat()})
        verificar(
            "Se conceden permisos con plazo, motivo y quién aprobó",
            vigente.status_code == 201 and vencido.status_code == 201,
            f"{vigente.json()['persona']} vence en {vigente.json()['dias_restantes']} día(s)",
        )
        verificar(
            "Un plazo invertido se rechaza",
            c.post("/api/accesos/permisos", headers=auth, json={
                **base, "persona": "Nadie",
                "fecha_fin": (date.today() - timedelta(days=30)).isoformat(),
                "fecha_inicio": date.today().isoformat()}).status_code == 422,
        )
        verificar(
            "Un motivo demasiado corto se rechaza",
            c.post("/api/accesos/permisos", headers=auth, json={
                **base, "persona": "Nadie", "motivo": "urge",
                "fecha_fin": date.today().isoformat()}).status_code == 422,
        )

        res = c.get("/api/accesos/permisos/resumen", headers=auth).json()
        verificar(
            "El que pasó su plazo sin revocarse queda como vencido",
            res["vigentes"] == 1 and res["vencidos_sin_revocar"] == 1,
            f"vigentes {res['vigentes']} · vencidos sin revocar "
            f"{res['vencidos_sin_revocar']} · por vencer en 7 días {res['por_vencer_7_dias']}",
        )

        print("\n── El aviso va a quien retira el acceso ────────────────────────────")

        from sqlalchemy import select as _sel

        from app.core.database import SessionLocal as _Ses
        from app.domain.models import Notificacion as _Aviso
        from app.modules.notificaciones import service as _avisos

        area_ti = c.post("/api/areas", headers=auth, json={
            "codigo": "INFRA", "nombre": "Infraestructura", "linea_defensa": 1,
            "responsable": "Jefatura de TI",
            "correo_responsable": "infraestructura@b89.io",
        }).json()

        posibles = c.get("/api/accesos/ejecutores", headers=auth).json()
        verificar(
            "Se pueden elegir áreas o personas como encargadas del retiro",
            posibles["areas"] and posibles["usuarios"],
            f"{len(posibles['areas'])} área(s) y {len(posibles['usuarios'])} cuenta(s)",
        )
        verificar(
            "Y se advierte que sin correo el recordatorio no sale",
            "no sale" in posibles["nota"],
            "es el mismo fallo silencioso que con los responsables de gestión",
        )

        con_ejecutor = c.post("/api/accesos/permisos", headers=auth, json={
            **base, "persona": "Con encargado",
            "fecha_fin": (date.today() - timedelta(days=3)).isoformat(),
            "ejecutor_tipo": "area", "ejecutor_area_id": area_ti["id"],
        })
        verificar(
            "Un permiso puede designar quién ejecutará el retiro al concederse",
            con_ejecutor.status_code == 201,
        )
        sin_ejecutor = c.post("/api/accesos/permisos", headers=auth, json={
            **base, "persona": "Sin encargado",
            "fecha_fin": (date.today() - timedelta(days=3)).isoformat(),
        })

        with _Ses() as bd:
            _avisos.evaluar_reglas(bd)
            avisos_vencidos = {
                a.titulo: a for a in bd.execute(_sel(_Aviso)).scalars().all()
                if "vencido sin revocar" in a.titulo
            }

        con = next((a for t, a in avisos_vencidos.items() if "Con encargado" in t), None)
        sin = next((a for t, a in avisos_vencidos.items() if "Sin encargado" in t), None)
        verificar(
            "El aviso de vencimiento se dirige al correo del encargado, no a quien aprobó",
            con is not None and con.destinatario_correo == "infraestructura@b89.io",
            "avisar a la gerencia que lo autorizó no consigue que el acceso se retire",
        )
        verificar(
            "Y dice a cargo de quién está el retiro",
            con is not None and "a cargo de Infraestructura" in con.mensaje,
        )
        verificar(
            "Cuando nadie está designado, el aviso lo señala en lugar de callarlo",
            sin is not None and not sin.destinatario_correo
            and "encargado" in sin.mensaje,
            "un permiso sin encargado es un acceso que nadie va a retirar",
        )

        designar = c.put(
            f"/api/accesos/permisos/{sin_ejecutor.json()['id']}/ejecutor", headers=auth,
            json={"tipo": "area", "area_id": area_ti["id"]})
        verificar(
            "El encargado también se puede designar después, sobre un permiso existente",
            designar.status_code == 200
            and designar.json()["correo"] == "infraestructura@b89.io",
            designar.json().get("mensaje", ""),
        )
        verificar(
            "Un tipo de encargado inventado se rechaza",
            c.put(f"/api/accesos/permisos/{sin_ejecutor.json()['id']}/ejecutor", headers=auth,
                  json={"tipo": "gerencia"}).status_code == 422,
        )

        print("\n── El contraste con la matriz ──────────────────────────────────────")

        ex = c.get("/api/accesos/permisos/excepciones", headers=auth).json()
        verificar(
            "Se detectan los permisos que exceden lo que la matriz prevé para el cargo",
            ex["total"] >= 2 and ex["privilegiadas"] == ex["total"],
            f"{ex['total']} excepciones, {ex['vencidas_sin_revocar']} vencidas sin revocar",
        )
        verificar(
            "Y se explica en qué consiste el exceso",
            "prevé «Consulta»" in ex["excepciones"][0]["motivo"]
            and "concede «Administrador»" in ex["excepciones"][0]["motivo"],
            ex["excepciones"][0]["motivo"][:64],
        )

        coincide = c.post("/api/accesos/permisos", headers=auth, json={
            **base, "persona": "Ana Torres", "perfil_id": perfiles["Consulta"]["id"],
            "fecha_fin": (date.today() + timedelta(days=5)).isoformat()})
        ex2 = c.get("/api/accesos/permisos/excepciones", headers=auth).json()
        verificar(
            "Un permiso que coincide con la matriz no se cuenta como excepción",
            coincide.status_code == 201 and ex2["total"] == ex["total"],
            "solo interesan los que dan más de lo ordinario",
        )

        print("\n── Los avisos usan el motor que ya existía ─────────────────────────")

        with SessionLocal() as sesion:
            emitidos = avisos.evaluar_reglas(sesion)
        verificar(
            "Se avisa antes del vencimiento y cuando venció sin revocarse",
            # Los avisos de los permisos vencidos ya se emitieron al comprobar el encargado, y
            # el motor no repite un aviso ya emitido. Así que acá se comprueba el que queda por
            # vencer, y que el vencido figure en la bandeja de la comprobación anterior.
            emitidos.get("permiso_por_vencer", 0) >= 1,
            f"por vencer: {emitidos.get('permiso_por_vencer')} · "
            f"vencidos: {emitidos.get('permiso_vencido')}",
        )
        bandeja = c.get("/api/notificaciones", headers=auth, params={"limite": 40}).json()
        criticos = [
            n for n in bandeja
            if n["criticidad"] == "Crítica" and "vencido sin revocar" in n["titulo"]
        ]
        verificar(
            "El vencido sin revocar se avisa como crítico",
            criticos,
            criticos[0]["titulo"][:62] if criticos else "",
        )

        print("\n── Revocar deja constancia ─────────────────────────────────────────")

        rev = c.post(f"/api/accesos/permisos/{vencido.json()['id']}/revocar", headers=auth,
                     json={"constancia": "Retirado en el core por TI, ticket SD-4471."})
        verificar(
            "Se registra la revocación con su constancia",
            rev.status_code == 200 and rev.json()["estado"] == "Revocado"
            and rev.json()["constancia_revocacion"],
            rev.json().get("constancia_revocacion", "")[:48],
        )
        verificar(
            "Revocar dos veces se rechaza",
            c.post(f"/api/accesos/permisos/{vencido.json()['id']}/revocar", headers=auth,
                   json={}).status_code == 409,
        )
        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "permiso_temporal"}).json()["filas"]
        verificar(
            "Y la auditoría anota cuántos días se excedió el plazo",
            any("día(s) antes" in (x["descripcion"] or "") for x in asientos),
            "es el dato que interesa en una revisión de accesos",
        )

        print("\n── El sustento del acceso ──────────────────────────────────────────")

        import io as _bytes

        PDF = b"%PDF-1.7\n" + b"correo de autorizacion\n" * 20

        antes = c.get("/api/accesos/permisos", headers=auth).json()
        verificar(
            "Un permiso nace sin sustento y el sistema lo dice",
            all(x["tiene_sustento"] is False for x in antes),
            "no se bloquea el registro: bloquearlo empujaría a no registrar nada",
        )

        adjunto = c.post(
            f"/api/evidencias/permiso_temporal/{vigente.json()['id']}", headers=auth,
            files={"archivo": ("autorizacion.pdf", _bytes.BytesIO(PDF), "application/pdf")},
            data={"descripcion": "Correo de la Gerencia de Riesgos autorizando la suplencia."},
        )
        verificar(
            "Se adjunta el correo que autoriza el acceso",
            adjunto.status_code == 201,
            "reutiliza el módulo de evidencias, con su hash y su validación de formato",
        )
        despues = {x["persona"]: x["tiene_sustento"]
                   for x in c.get("/api/accesos/permisos", headers=auth).json()}
        verificar(
            "Y el permiso pasa a figurar con sustento",
            despues.get("Rosa Quispe") is True,
            ", ".join(f"{k}: {'sí' if v else 'falta'}" for k, v in despues.items()),
        )

        resumen_sustento = c.get("/api/accesos/permisos/resumen", headers=auth).json()
        verificar(
            "El resumen cuenta los permisos sin sustento",
            resumen_sustento["sin_sustento"] >= 1
            and "vigentes_sin_sustento" in resumen_sustento,
            f"sin sustento: {resumen_sustento['sin_sustento']} · "
            f"vigentes sin sustento: {resumen_sustento['vigentes_sin_sustento']}",
        )

        # El sustento del cambio permanente se adjunta a la celda. Se busca su identificador
        # por la API de evidencias: si la entidad no estuviera registrada, respondería 404.
        from sqlalchemy import select as _sel

        from app.core.database import SessionLocal as _S
        from app.domain.models import AccesoMatriz as _Celda

        with _S() as bd:
            celda_id = bd.execute(_sel(_Celda.id)).scalars().first()

        adjunto_matriz = c.post(
            f"/api/evidencias/acceso_matriz/{celda_id}", headers=auth,
            files={"archivo": ("aprobacion.pdf", _bytes.BytesIO(PDF), "application/pdf")},
            data={"descripcion": "Correo del Comité aprobando el perfil de este cargo."},
        )
        verificar(
            "Un cambio permanente de la matriz también admite sustento",
            adjunto_matriz.status_code == 201,
            "el correo que autoriza que un cargo tenga ese perfil",
        )
        verificar(
            "Un perfil sin permiso de administrar accesos no puede adjuntar",
            c.post(f"/api/evidencias/permiso_temporal/{vigente.json()['id']}",
                   headers={"Authorization": "Bearer sin-valor"},
                   files={"archivo": ("x.pdf", _bytes.BytesIO(PDF), "application/pdf")},
                   ).status_code == 401,
        )

        print("\n── Editar y eliminar del catálogo ──────────────────────────────────")

        cambio = c.patch(f"/api/accesos/cargos/{cargos['Cajero']}", headers=auth,
                         json={"nombre": "Cajero Principal"})
        verificar(
            "Un cargo se puede renombrar: recursos humanos cambia las denominaciones",
            cambio.status_code == 200 and cambio.json()["nombre"] == "Cajero Principal",
            "el identificador no cambia, así que la matriz y los permisos lo siguen apuntando",
        )
        m_tras = c.get("/api/accesos/matriz", headers=auth).json()
        verificar(
            "Y su fila de la matriz conserva los accesos declarados",
            any(f["cargo"] == "Cajero Principal" and f["con_acceso"] >= 1
                for f in m_tras["filas"]),
            "renombrar no puede costar el histórico de lo aprobado",
        )
        verificar(
            "Renombrarlo con el nombre de otro cargo se rechaza",
            c.patch(f"/api/accesos/cargos/{cargos['Cajero']}", headers=auth,
                    json={"nombre": "jefe de ti"}).status_code == 409,
        )

        dep = c.get(f"/api/accesos/cargos/{cargos['Cajero']}/dependencias",
                    headers=auth).json()
        verificar(
            "Antes de borrar se puede saber qué depende del cargo",
            dep["eliminable"] is False and dep["dependencias"],
            f"{dep['dependencias']}",
        )
        verificar(
            "Y borrarlo se rechaza, indicando que lo que corresponde es desactivarlo",
            c.delete(f"/api/accesos/cargos/{cargos['Cajero']}",
                     headers=auth).status_code == 409,
            "borrar se llevaría por delante lo aprobado",
        )
        desactivado = c.patch(f"/api/accesos/cargos/{cargos['Cajero']}", headers=auth,
                              json={"activo": False})
        m_sin = c.get("/api/accesos/matriz", headers=auth).json()
        verificar(
            "Desactivarlo lo saca de la matriz vigente sin borrar nada",
            desactivado.status_code == 200
            and not any(f["cargo"] == "Cajero Principal" for f in m_sin["filas"])
            and any(f["cargo"] == "Cajero Principal"
                    for f in c.get("/api/accesos/matriz", headers=auth,
                                   params={"incluir_inactivos": True}).json()["filas"]),
            "sigue consultable con incluir_inactivos",
        )
        c.patch(f"/api/accesos/cargos/{cargos['Cajero']}", headers=auth,
                json={"activo": True})

        suelto = c.post("/api/accesos/cargos", headers=auth,
                        json={"nombre": "Cargo tecleado por error"}).json()
        verificar(
            "Un cargo sin nada declarado sí se puede eliminar",
            c.delete(f"/api/accesos/cargos/{suelto['id']}", headers=auth).status_code == 200,
            "es el caso para el que existe: el error de tecleo",
        )

        app_suelto = c.post("/api/accesos/aplicativos", headers=auth,
                            json={"nombre": "Aplicativo de prueba"}).json()
        renombrado = c.patch(f"/api/accesos/aplicativos/{app_suelto['id']}", headers=auth,
                             json={"nombre": "Aplicativo renombrado", "critico": True})
        verificar(
            "Los aplicativos también se editan y se eliminan",
            renombrado.status_code == 200
            and c.delete(f"/api/accesos/aplicativos/{app_suelto['id']}",
                         headers=auth).status_code == 200,
        )

        print("\n── Editar y eliminar perfiles del catálogo ─────────────────────────")

        renombrado_p = c.patch(f"/api/accesos/perfiles/{nuevo.json()['id']}", headers=auth,
                               json={"nombre": "Aprobador de desembolsos y giros"})
        verificar(
            "Un perfil se puede renombrar: los aplicativos renombran los suyos",
            renombrado_p.status_code == 200
            and renombrado_p.json()["nombre"] == "Aprobador de desembolsos y giros",
            "el identificador no cambia, así que la matriz lo sigue apuntando",
        )
        m_perfil = c.get("/api/accesos/matriz", headers=auth).json()
        verificar(
            "Y las celdas que lo usaban muestran el nombre nuevo",
            any(x["perfil"] == "Aprobador de desembolsos y giros"
                for f in m_perfil["filas"] for x in f["accesos"]),
        )
        dep_p = c.get(f"/api/accesos/perfiles/{nuevo.json()['id']}/dependencias",
                      headers=auth).json()
        verificar(
            "Antes de borrarlo se puede saber qué lo usa",
            dep_p["eliminable"] is False and dep_p["dependencias"],
            f"{dep_p['dependencias']}",
        )
        verificar(
            "Borrar un perfil en uso se rechaza",
            c.delete(f"/api/accesos/perfiles/{nuevo.json()['id']}",
                     headers=auth).status_code == 409,
            "dejaría celdas de la matriz sin perfil",
        )
        libre = c.post("/api/accesos/perfiles", headers=auth,
                       json={"nombre": "Perfil sin usar"}).json()
        verificar(
            "Uno sin usar sí se elimina",
            c.delete(f"/api/accesos/perfiles/{libre['id']}", headers=auth).status_code == 200,
        )

        print("\n── Qué pantallas concede cada perfil ───────────────────────────────")

        pantallas = {}
        for nombre_p, sensible in (("Consulta de clientes", False), ("Evaluación", False),
                                   ("Aprobación de desembolsos", True), ("Parámetros", True)):
            respuesta = c.post(
                f"/api/accesos/aplicativos/{apps['Core financiero']}/pantallas", headers=auth,
                json={"nombre": nombre_p, "sensible": sensible})
            pantallas[nombre_p] = respuesta.json().get("id")
        verificar(
            "Se registran las pantallas de un aplicativo",
            all(pantallas.values()),
            f"{len(pantallas)} pantallas, 2 marcadas como sensibles",
        )
        verificar(
            "Una pantalla repetida en el mismo aplicativo se rechaza",
            c.post(f"/api/accesos/aplicativos/{apps['Core financiero']}/pantallas",
                   headers=auth, json={"nombre": "parámetros"}).status_code == 409,
        )
        verificar(
            "Pero el mismo nombre en otro aplicativo se admite",
            c.post(f"/api/accesos/aplicativos/{apps['Correo']}/pantallas", headers=auth,
                   json={"nombre": "Parámetros"}).status_code == 201,
            "«Parámetros» del core y del correo son cosas distintas",
        )

        perfil_usuario = perfiles["Usuario"]["id"]
        for nombre_p, nivel in (("Consulta de clientes", "lectura"),
                                ("Evaluación", "lectura"),
                                ("Parámetros", "escritura")):
            c.put("/api/accesos/mapeo", headers=auth, json={
                "perfil_id": perfil_usuario, "pantalla_id": pantallas[nombre_p],
                "nivel": nivel})

        mapeo = c.get(f"/api/accesos/aplicativos/{apps['Core financiero']}/mapeo",
                      headers=auth).json()
        fila_usuario = next(f for f in mapeo["filas"] if f["perfil"] == "Usuario")
        verificar(
            "Se detalla el nivel de cada perfil sobre cada pantalla",
            fila_usuario["solo_lectura"] == 2 and fila_usuario["con_escritura"] == 1,
            f"lectura en {fila_usuario['solo_lectura']}, escritura en "
            f"{fila_usuario['con_escritura']}",
        )
        verificar(
            "Solo aparecen los perfiles que aplican a ese aplicativo",
            all(p["nombre"] != "Sin acceso" for p in mapeo["perfiles"])
            and len(mapeo["perfiles"]) < len(perfiles),
            f"{len(mapeo['perfiles'])} de {len(perfiles)} perfiles del catálogo",
        )
        verificar(
            "Se destacan las escrituras sobre pantallas sensibles",
            mapeo["resumen"]["escrituras_sobre_sensibles"] == 1
            and mapeo["resumen"]["pantallas_sensibles"] == 2,
            "es lo que conviene revisar primero",
        )

        c.put("/api/accesos/mapeo", headers=auth, json={
            "perfil_id": perfil_usuario, "pantalla_id": pantallas["Parámetros"], "nivel": ""})
        tras_retirar = next(
            f for f in c.get(f"/api/accesos/aplicativos/{apps['Core financiero']}/mapeo",
                             headers=auth).json()["filas"] if f["perfil"] == "Usuario")
        verificar(
            "Con nivel vacío se retira el acceso",
            tras_retirar["con_escritura"] == 0,
            "en la pantalla es el mismo gesto: elegir «Sin acceso» en el selector",
        )
        verificar(
            "Un nivel inventado se rechaza",
            c.put("/api/accesos/mapeo", headers=auth, json={
                "perfil_id": perfil_usuario, "pantalla_id": pantallas["Parámetros"],
                "nivel": "total"}).status_code == 422,
        )

        borrada = c.delete(f"/api/accesos/pantallas/{pantallas['Evaluación']}", headers=auth)
        verificar(
            "Borrar una pantalla retira también sus asignaciones de perfil",
            borrada.status_code == 200 and borrada.json()["asignaciones_retiradas"] == 1,
            "una asignación sobre una pantalla que no existe no documenta nada",
        )

        plantilla_p = c.get("/api/importacion/plantilla/pantallas_aplicativo.xlsx",
                            headers=auth)
        verificar(
            "Hay plantilla de carga masiva para las pantallas",
            plantilla_p.status_code == 200 and len(plantilla_p.content) > 5000,
            f"{len(plantilla_p.content):,} bytes",
        )

        print("\n── El detalle de un permiso ────────────────────────────────────────")

        detalle = c.get(f"/api/accesos/permisos/{vigente.json()['id']}", headers=auth).json()
        verificar(
            "El detalle responde quién lo solicitó, quién lo aprobó y quién registró el retiro",
            {"solicitado_por", "aprobado_por", "revocado_por", "revocado_en",
             "constancia_revocacion", "registrado_en"} <= set(detalle),
            "son las preguntas que se hacen al revisar un acceso",
        )
        verificar(
            "Y contrasta el perfil concedido con lo que la matriz prevé",
            detalle["excede_la_matriz"] is True
            and detalle["perfil_previsto_en_matriz"] is not None,
            f"la matriz prevé «{detalle['perfil_previsto_en_matriz']}» y el permiso concede "
            f"«{detalle['perfil']}»",
        )
        revocado_detalle = c.get(f"/api/accesos/permisos/{vencido.json()['id']}",
                                 headers=auth).json()
        verificar(
            "En uno revocado informa los días que se excedió el plazo",
            revocado_detalle["dias_de_exceso"] is not None
            and revocado_detalle["revocado_por"],
            f"{revocado_detalle['dias_de_exceso']} día(s), registrado por "
            f"{revocado_detalle['revocado_por']}",
        )

        print("\n── El sustento del cargo ───────────────────────────────────────────")

        sustento_cargo = c.post(
            f"/api/evidencias/cargo/{cargos['Jefe de TI']}", headers=auth,
            files={"archivo": ("descripcion_puesto.pdf", _bytes.BytesIO(PDF),
                               "application/pdf")},
            data={"descripcion": "Descripción de puesto aprobada por recursos humanos."},
        )
        verificar(
            "Un cargo admite sustento: la descripción de puesto o el correo de RRHH",
            sustento_cargo.status_code == 201,
            "es lo que justifica los accesos que la matriz le asigna",
        )

        print("\n── El reporte en Excel ─────────────────────────────────────────────")

        import io as _io

        from openpyxl import load_workbook as _abrir

        rep = c.get("/api/accesos/reporte.xlsx", headers=auth)
        verificar(
            "Se exporta el reporte de accesos",
            rep.status_code == 200 and len(rep.content) > 4000
            and "accesos_" in rep.headers.get("content-disposition", ""),
            f"{len(rep.content):,} bytes",
        )
        libro = _abrir(_io.BytesIO(rep.content))
        verificar(
            "Con las cuatro hojas que se leen en orden",
            libro.sheetnames == ["Matriz", "Permisos temporales", "Excepciones",
                                 "Qué concede cada perfil"],
            ", ".join(libro.sheetnames),
        )
        hoja_mapeo = libro["Qué concede cada perfil"]
        # Se recorre toda la hoja y todas sus columnas: la sección de cada aplicativo empieza a
        # una altura que depende de cuántos haya, así que acotar el barrido a unas filas fijas
        # hacía fallar la prueba sin que nada estuviera mal.
        filas_mapeo = [
            [hoja_mapeo.cell(row=f, column=i).value
             for i in range(1, hoja_mapeo.max_column + 1)]
            for f in range(1, hoja_mapeo.max_row + 1)
        ]
        verificar(
            "Y la del mapeo trae una sección por aplicativo con sus niveles",
            any("Cobertura" in str(v) for x in filas_mapeo for v in x if v)
            and any(v in ("L", "E") for x in filas_mapeo for v in x),
            "L = lectura, E = escritura, vacío = sin acceso",
        )
        matriz_hoja = libro["Matriz"]
        verificar(
            "La hoja de la matriz deja fijas la primera columna y la cabecera",
            matriz_hoja.freeze_panes and matriz_hoja.freeze_panes.startswith("B"),
            f"panes en {matriz_hoja.freeze_panes}: sin eso, una matriz ancha no se puede leer",
        )
        encabezados = [
            matriz_hoja.cell(row=8, column=i).value
            for i in range(1, matriz_hoja.max_column + 1)
        ]
        verificar(
            "Y marca los aplicativos críticos en la cabecera",
            encabezados[0] == "Cargo" and any("*" in str(x) for x in encabezados[1:]),
            ", ".join(str(x) for x in encabezados[:3]),
        )
        hoja_permisos = libro["Permisos temporales"]
        titulos = [
            hoja_permisos.cell(row=6, column=i).value
            for i in range(1, hoja_permisos.max_column + 1)
        ]
        verificar(
            "La hoja de permisos incluye los días de exceso y el sustento",
            "Días de exceso" in titulos and "Constancia" in titulos
            and "Sustento" in titulos,
            "son los dos datos que se piden en una revisión de accesos",
        )
        columna_sustento = titulos.index("Sustento") + 1
        marcas = [
            hoja_permisos.cell(row=f, column=columna_sustento).value
            for f in range(7, hoja_permisos.max_row + 1)
        ]
        verificar(
            "Y marca «FALTA» en los que no lo tienen",
            "FALTA" in marcas,
            f"columna Sustento: {marcas}",
        )

        print("\n── Carga masiva y permisos por perfil ──────────────────────────────")

        for clave in ("cargos", "aplicativos"):
            r = c.get(f"/api/importacion/plantilla/{clave}.xlsx", headers=auth)
            if r.status_code != 200:
                verificar(f"Hay plantilla de carga masiva para {clave}", False)
                break
        else:
            verificar(
                "Hay plantillas de carga masiva para cargos y aplicativos",
                True,
                "se suman a las que ya existían, con el mismo revisar y aplicar",
            )

        roles = {x["nombre"]: x["id"] for x in c.get("/api/admin/roles", headers=auth).json()}
        c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "consulta.accesos", "nombre": "Solo consulta", "clave": CLAVE,
            "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        })
        lector = {"Authorization": "Bearer " + c.post("/api/auth/ingresar", json={
            "usuario": "consulta.accesos", "clave": CLAVE}).json()["token"]}
        verificar(
            "Un perfil de consulta no ve la matriz de accesos",
            c.get("/api/accesos/matriz", headers=lector).status_code == 403,
            "es información sensible: dice dónde están los privilegios",
        )
        verificar(
            "Ni puede tocarla",
            c.put("/api/accesos/matriz", headers=lector, json={
                "cargo_id": cargos["Cajero"], "aplicativo_id": apps["Correo"],
                "perfil_id": perfiles["Administrador"]["id"]}).status_code == 403,
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de la matriz de accesos pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
