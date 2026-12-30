"""
Prueba de evidencias documentales.

Un módulo de carga de archivos es la superficie de ataque más expuesta de un sistema, así
que la prueba se concentra en lo que puede salir mal: nombres que intentan escapar de la
carpeta, extensiones prohibidas, contenido que no corresponde a su extensión, archivos que
exceden el límite, y permisos que no deben alcanzar.

Uso:  PYTHONPATH=. python scripts/prueba_evidencias.py
"""
from __future__ import annotations

import hashlib
import io
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

from scripts._sesion import ingresar_admin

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
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


PDF = b"%PDF-1.7\n" + b"contenido de prueba del arqueo firmado\n" * 40
PNG = b"\x89PNG\r\n\x1a\n" + b"datos de imagen simulados" * 20
CALIF = {
    "d_segun_diseno": 100, "d_oportunidad": 75, "d_periodicidad": 75,
    "d_asignacion": 100, "d_documentacion": 75, "d_constancia": 75,
    "e_materializacion": 75, "e_diseno_cobertura": 75, "e_evidencia": 75,
}


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        riesgo = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Riesgo para probar la evidencia documental",
            "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "nivel_probabilidad": 3, "nivel_impacto": 3, "impacto_soles": 40000,
        }).json()

        control = c.post(f"/api/riesgos/{riesgo['id']}/controles", headers=auth, json={
            "nombre": "Arqueo de caja al cierre de turno", "tipo": "Detectivo",
            "frecuencia": "Diaria", "responsable": "Jefatura de Agencias",
            "evidencia_esperada": "Acta de arqueo firmada por el cajero y el supervisor",
        }).json()
        c.post(f"/api/controles/{control['id']}/evaluar", headers=auth, json=CALIF)

        plan = c.post("/api/planes", headers=auth, json={
            "riesgo_id": riesgo["id"], "accion": "Implementar arqueo intermedio de turno",
            "fecha_compromiso": _en_dias(90), "responsable": "Jefatura de Agencias",
        }).json()["plan"]

        evento = c.post("/api/eventos", headers=auth, json={
            "titulo": "Faltante detectado en el arqueo de cierre",
            "riesgo_id": riesgo["id"], "fecha_ocurrencia": "2026-06-10",
            "fecha_descubrimiento": "2026-06-11", "perdida_bruta": 5000,
        }).json()["evento"]

        print("\n── Qué se puede adjuntar ────────────────────────────────────────────")

        r = c.get("/api/evidencias/tipos", headers=auth)
        tipos = r.json()
        verificar(
            "El sistema declara los tipos admitidos y el límite",
            r.status_code == 200 and tipos["limite_mb"] == 20 and ".pdf" in tipos["extensiones"],
            f"{len(tipos['extensiones'])} extensiones, límite {tipos['limite_mb']} MB",
        )
        verificar(
            "Y a qué registros se puede adjuntar",
            set(tipos["entidades"]) >= {"control", "plan_accion", "evento_riesgo"},
            ", ".join(sorted(tipos["entidades"])),
        )

        print("\n── Adjuntar a un control, un plan y un evento ───────────────────────")

        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("acta de arqueo 10-06.pdf", io.BytesIO(PDF), "application/pdf")},
            data={"descripcion": "Acta firmada por cajero y supervisor"},
        )
        verificar("Adjuntar un PDF a un control", r.status_code == 201, r.text[:110])
        adjunto = r.json()["evidencia"]
        verificar(
            "Se calcula y guarda el hash SHA-256 del contenido",
            adjunto["sha256"] == hashlib.sha256(PDF).hexdigest(),
            adjunto["sha256"][:22] + "…",
        )
        verificar(
            "Se registran tamaño, tipo y quién lo subió",
            adjunto["tamano_bytes"] == len(PDF)
            and adjunto["tipo_mime"] == "application/pdf"
            and adjunto["subido_por"],
            f"{adjunto['tamano_bytes']:,} bytes · {adjunto['subido_por']}",
        )
        verificar("Sin advertencias en un archivo correcto", r.json()["advertencias"] == [])

        r = c.post(
            f"/api/evidencias/plan_accion/{plan['id']}", headers=auth,
            files={"archivo": ("acta de cierre.pdf", io.BytesIO(PDF), "application/pdf")},
        )
        verificar("Adjuntar a un plan de acción", r.status_code == 201)

        r = c.post(
            f"/api/evidencias/evento_riesgo/{evento['id']}", headers=auth,
            files={"archivo": ("informe del faltante.png", io.BytesIO(PNG), "image/png")},
        )
        verificar("Adjuntar a un evento de pérdida", r.status_code == 201)

        r = c.get(f"/api/evidencias/control/{control['id']}", headers=auth)
        verificar(
            "El listado devuelve la evidencia del registro",
            r.status_code == 200 and len(r.json()) == 1
            and r.json()[0]["nombre_original"] == "acta de arqueo 10-06.pdf",
        )

        print("\n── Descarga y verificación de integridad ────────────────────────────")

        r = c.get(f"/api/evidencias/archivo/{adjunto['id']}", headers=auth)
        verificar(
            "El archivo se descarga tal como se subió",
            r.status_code == 200 and r.content == PDF,
            f"{len(r.content):,} bytes idénticos",
        )
        verificar(
            "La descarga propone el nombre original, codificado para los acentos",
            "filename*=UTF-8''" in r.headers.get("content-disposition", ""),
            r.headers.get("content-disposition", "")[:56],
        )

        r = c.post(f"/api/evidencias/archivo/{adjunto['id']}/verificar", headers=auth)
        verificar(
            "La verificación confirma que la evidencia está íntegra",
            r.status_code == 200 and r.json()["integra"] is True
            and r.json()["sha256_actual"] == r.json()["sha256_registrado"],
        )

        # Se altera el archivo en disco a propósito, para comprobar que se detecte.
        # La ruta se toma del registro y no del primer PDF que aparezca, para que la
        # prueba no dependa del orden en que el sistema de archivos liste la carpeta.
        from app.core.database import SessionLocal
        from app.domain.models import Evidencia
        with SessionLocal() as sesion:
            registro = sesion.get(Evidencia, adjunto["id"])
            ruta = settings.DIR_EVIDENCIAS / registro.nombre_almacenado
        original = ruta.read_bytes()
        ruta.write_bytes(original + b"\nlinea agregada sin autorizacion")
        r = c.post(f"/api/evidencias/archivo/{adjunto['id']}/verificar", headers=auth)
        verificar(
            "Si alguien altera el archivo en disco, la verificación lo detecta",
            r.json()["integra"] is False and "cambió" in r.json()["motivo"],
            r.json()["motivo"],
        )
        ruta.write_bytes(original)
        verificar(
            "Restaurado el contenido, vuelve a dar íntegra",
            c.post(f"/api/evidencias/archivo/{adjunto['id']}/verificar",
                   headers=auth).json()["integra"] is True,
        )

        print("\n── Lo que debe rechazarse ───────────────────────────────────────────")

        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("script.exe", io.BytesIO(b"MZ binario"),
                               "application/octet-stream")},
        )
        verificar(
            "Una extensión no admitida se rechaza",
            r.status_code == 422 and "admiten" in str(r.json()["error"]),
        )

        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("sin_extension", io.BytesIO(PDF), "application/pdf")},
        )
        verificar("Un archivo sin extensión se rechaza", r.status_code == 422)

        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("vacio.pdf", io.BytesIO(b""), "application/pdf")},
        )
        verificar(
            "Un archivo vacío se rechaza",
            r.status_code == 422 and "vacío" in str(r.json()["error"]),
        )

        grande = b"%PDF-1.7\n" + b"x" * (settings.MAX_UPLOAD_MB * 1024 * 1024 + 2048)
        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("enorme.pdf", io.BytesIO(grande), "application/pdf")},
        )
        verificar(
            f"Un archivo mayor a {settings.MAX_UPLOAD_MB} MB se rechaza",
            r.status_code == 413 and "límite" in str(r.json()["error"]),
            str(r.json()["error"]["error"] if isinstance(r.json()["error"], dict)
                else r.json()["error"])[:56],
        )

        archivos_antes = len(list(settings.DIR_EVIDENCIAS.rglob("*.pdf")))
        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("enorme2.pdf", io.BytesIO(grande), "application/pdf")},
        )
        verificar(
            "Y no deja el archivo parcial en el disco",
            len(list(settings.DIR_EVIDENCIAS.rglob("*.pdf"))) == archivos_antes,
            f"{archivos_antes} archivos antes y después",
        )

        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("captura.png", io.BytesIO(PDF), "image/png")},
        )
        verificar(
            "Un contenido que no corresponde a su extensión se guarda pero se advierte",
            r.status_code == 201
            and any("no parece corresponder" in a for a in r.json()["advertencias"]),
            next(a for a in r.json()["advertencias"] if "no parece" in a)[:62] + "…",
        )
        impostor = r.json()["evidencia"]["id"]

        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("acta repetida.pdf", io.BytesIO(PDF), "application/pdf")},
        )
        verificar(
            "Un archivo idéntico a otro del mismo registro se advierte",
            r.status_code == 201
            and any("idéntico" in a for a in r.json()["advertencias"]),
        )

        print("\n── Nombres maliciosos ───────────────────────────────────────────────")

        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ("../../../../.env.pdf", io.BytesIO(PDF), "application/pdf")},
        )
        guardado = r.json()["evidencia"]
        verificar(
            "Un nombre con travesía de rutas se limpia al guardarlo",
            r.status_code == 201 and "/" not in guardado["nombre_original"]
            and ".." not in guardado["nombre_original"],
            f"quedó como «{guardado['nombre_original']}»",
        )
        fuera = (settings.DIR_EVIDENCIAS / ".." / ".." / ".env.pdf").resolve()
        verificar(
            "Y no se escribió nada fuera de la carpeta de evidencias",
            not fuera.exists()
            and all(Path(p).resolve().is_relative_to(settings.DIR_EVIDENCIAS.resolve())
                    for p in settings.DIR_EVIDENCIAS.rglob("*") if Path(p).is_file()),
        )

        r = c.post(
            f"/api/evidencias/control/{control['id']}", headers=auth,
            files={"archivo": ('acta"raro<>|.pdf', io.BytesIO(PNG), "application/pdf")},
        )
        verificar(
            "Los caracteres que rompen un nombre de archivo se sustituyen",
            r.status_code == 201
            and not any(x in r.json()["evidencia"]["nombre_original"] for x in '"<>|'),
            f"quedó como «{r.json()['evidencia']['nombre_original']}»",
        )

        print("\n── Entidades y registros inexistentes ───────────────────────────────")

        r = c.post(
            "/api/evidencias/usuario/1", headers=auth,
            files={"archivo": ("x.pdf", io.BytesIO(PDF), "application/pdf")},
        )
        verificar(
            "No se puede adjuntar a una entidad no contemplada",
            r.status_code == 404 and "admitidas" in str(r.json()["error"]),
        )

        r = c.post(
            "/api/evidencias/control/9999", headers=auth,
            files={"archivo": ("x.pdf", io.BytesIO(PDF), "application/pdf")},
        )
        verificar("No se puede adjuntar a un registro inexistente", r.status_code == 404)

        r = c.get("/api/evidencias/archivo/9999", headers=auth)
        verificar("Descargar una evidencia inexistente devuelve 404", r.status_code == 404)

        print("\n── Cobertura documental ─────────────────────────────────────────────")

        control_sin = c.post(f"/api/riesgos/{riesgo['id']}/controles", headers=auth, json={
            "nombre": "Rotación de personal de caja", "tipo": "Preventivo",
            "frecuencia": "Trimestral",
            "evidencia_esperada": "Cronograma de rotación aprobado",
        }).json()
        c.post(f"/api/controles/{control_sin['id']}/evaluar", headers=auth, json=CALIF)

        r = c.get("/api/evidencias/cobertura", headers=auth)
        cob = r.json()
        verificar(
            "La cobertura identifica el control evaluado sin evidencia adjunta",
            r.status_code == 200
            and [x["codigo"] for x in cob["controles_sin_evidencia"]] == [control_sin["codigo"]],
            f"{cob['controles_con_respaldo']} de {cob['controles_evaluados']} con respaldo "
            f"({cob['porcentaje_respaldo']} %)",
        )
        verificar(
            "Y reporta el espacio ocupado y el límite vigente",
            cob["archivos"] >= 6 and cob["espacio_ocupado_bytes"] > 0
            and cob["limite_por_archivo_mb"] == 20,
            f"{cob['archivos']} archivos, {cob['espacio_ocupado_bytes']:,} bytes",
        )

        print("\n── Permisos ─────────────────────────────────────────────────────────")

        roles = {x["nombre"]: x["id"] for x in c.get("/api/admin/roles", headers=auth).json()}
        CLAVE = "Trebol#Marino47x"
        creado = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "consulta.evidencia", "nombre": "Usuario de solo consulta",
            "clave": CLAVE, "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        })
        if creado.status_code == 201:
            token = c.post("/api/auth/ingresar",
                           json={"usuario": "consulta.evidencia", "clave": CLAVE}).json()
            solo_lectura = {"Authorization": f"Bearer {token['token']}"}

            r = c.get(f"/api/evidencias/control/{control['id']}", headers=solo_lectura)
            verificar(
                "Un perfil de solo consulta puede ver la evidencia de un control",
                r.status_code == 200, f"{len(r.json())} adjuntos visibles",
            )
            r = c.get(f"/api/evidencias/archivo/{adjunto['id']}", headers=solo_lectura)
            verificar("Y puede descargarla", r.status_code == 200)

            r = c.post(
                f"/api/evidencias/control/{control['id']}", headers=solo_lectura,
                files={"archivo": ("intento.pdf", io.BytesIO(PDF), "application/pdf")},
            )
            verificar(
                "Pero no puede adjuntar",
                r.status_code == 403 and "no permite" in str(r.json()["error"]),
            )
            r = c.delete(f"/api/evidencias/archivo/{adjunto['id']}", headers=solo_lectura)
            verificar("Ni retirar", r.status_code == 403)
        else:
            for descripcion in ("Un perfil de solo consulta puede ver la evidencia de un control",
                                "Y puede descargarla", "Pero no puede adjuntar", "Ni retirar"):
                verificar(descripcion, False, creado.text[:70])

        print("\n── Retiro y constancia ──────────────────────────────────────────────")

        r = c.delete(f"/api/evidencias/archivo/{impostor}", headers=auth)
        verificar("Se puede retirar un adjunto", r.status_code == 200, r.json()["mensaje"])
        verificar(
            "Y el archivo desaparece del disco",
            c.get(f"/api/evidencias/archivo/{impostor}", headers=auth).status_code == 404,
        )

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "evidencia"}).json()["filas"]
        acciones = {a["accion"] for a in asientos}
        verificar(
            "Cada carga, verificación y retiro queda asentado",
            acciones >= {"adjuntar", "verificar", "eliminar"},
            f"{len(asientos)} asientos: {', '.join(sorted(acciones))}",
        )
        con_hash = [a for a in asientos
                    if a["descripcion"] and "SHA-256" in a["descripcion"]]
        verificar(
            "El asiento conserva el hash, incluso el del archivo retirado",
            len(con_hash) >= 6,
            f"{len(con_hash)} asientos con hash registrado",
        )
        retiro = next(a for a in asientos if a["accion"] == "eliminar")
        verificar(
            "El asiento del retiro dice qué documento era",
            "captura.png" in retiro["descripcion"],
            retiro["descripcion"][:70] + "…",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de evidencias pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
