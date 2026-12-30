"""
Prueba del reporte gerencial en Word.

Lo que importa verificar no es que el archivo se genere, sino que **el texto diga lo que
corresponde a los datos**: si no hay planes vencidos el párrafo debe decirlo, y si hay un
riesgo por encima de la tolerancia debe nombrarlo. Un texto que se escribe igual haya o no
hallazgos no sirve para presentar nada.

También verifica que el periodo acote lo que debe acotar —eventos, mediciones, avances— y no
lo que describe un estado a una fecha, y que un reporte de un solo tema traiga solo ese tema.

Uso:  PYTHONPATH=. python scripts/prueba_gerencial.py
"""
from __future__ import annotations

import io
import sys
from datetime import date, timedelta

from docx import Document
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

BUENO = {k: 100 for k in ("d_segun_diseno", "d_oportunidad", "d_periodicidad",
                          "d_asignacion", "d_documentacion", "d_constancia",
                          "e_materializacion", "e_diseno_cobertura", "e_evidencia")}


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def texto_de(contenido: bytes) -> str:
    """Todo el texto del documento, párrafos y celdas de cuadro."""
    documento = Document(io.BytesIO(contenido))
    partes = [p.text for p in documento.paragraphs]
    for tabla in documento.tables:
        for fila in tabla.rows:
            partes.extend(c.text for c in fila.cells)
    return "\n".join(partes)


def titulos_de(contenido: bytes) -> list[str]:
    documento = Document(io.BytesIO(contenido))
    return [p.text for p in documento.paragraphs
            if p.style.name.startswith("Heading 1")]


def main() -> int:
    hoy = date.today()

    with TestClient(app) as c:
        auth = ingresar_admin(c)

        print("\n── Con la matriz vacía, el texto lo dice ────────────────────────────")

        r = c.get("/api/reportes/gerencial.docx", headers=auth)
        verificar(
            "El reporte se genera aunque no haya nada registrado",
            r.status_code == 200 and r.headers["content-type"] == WORD,
            f"{len(r.content):,} bytes",
        )
        vacio = texto_de(r.content)
        verificar(
            "Y el texto reconoce que la matriz está vacía en lugar de inventar cifras",
            "no tiene riesgos vigentes registrados" in vacio
            and "no hay perfil que reportar" in vacio,
        )
        verificar(
            "Advierte que una base de eventos vacía no significa ausencia de riesgo",
            "no debe leerse como ausencia de riesgo" in vacio,
        )
        verificar(
            "Y que sin indicadores no hay alerta previa a la pérdida",
            "único mecanismo de alerta previa" in vacio,
        )

        print("\n── Con datos, el texto los interpreta ───────────────────────────────")

        proceso = c.post("/api/procesos", headers=auth, json={
            "codigo": "PR-001", "nombre": "Desembolso de créditos", "critico": True,
        }).json()["id"]

        # Riesgo por encima de la tolerancia, con un plan vencido
        riesgo = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Desembolso con documentación incompleta",
            "causa": "Verificación manual que se omite bajo carga operativa",
            "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "proceso_id": proceso, "responsable": "Jefatura de Operaciones",
            "nivel_probabilidad": 4, "nivel_impacto": 4, "impacto_soles": 150_000,
        }).json()

        control = c.post(f"/api/riesgos/{riesgo['id']}/controles", headers=auth, json={
            "nombre": "Verificación documental de doble firma", "tipo": "Preventivo",
            "frecuencia": "Por evento", "responsable": "Jefatura de Operaciones",
        }).json()
        c.post(f"/api/controles/{control['id']}/evaluar", headers=auth, json=BUENO)

        plan = c.post(f"/api/controles/{control['id']}/planes", headers=auth, json={
            "accion": "Automatizar la validación documental en el core bancario",
            "responsable": "Jefatura de TI",
            "fecha_compromiso": (hoy + timedelta(days=30)).isoformat(),
        }).json()["plan"]

        # Un evento dentro del periodo y otro fuera, para probar el acotamiento
        c.post("/api/eventos", headers=auth, json={
            "titulo": "Desembolso con expediente incompleto del periodo",
            "riesgo_id": riesgo["id"],
            "fecha_ocurrencia": (hoy - timedelta(days=20)).isoformat(),
            "fecha_descubrimiento": (hoy - timedelta(days=18)).isoformat(),
            "perdida_bruta": 40_000, "recuperacion": 10_000,
            "causa_raiz": "La lista de verificación no es obligatoria en el sistema.",
        })
        c.post("/api/eventos", headers=auth, json={
            "titulo": "Evento antiguo que queda fuera del periodo reportado",
            "riesgo_id": riesgo["id"],
            "fecha_ocurrencia": (hoy - timedelta(days=300)).isoformat(),
            "fecha_descubrimiento": (hoy - timedelta(days=298)).isoformat(),
            "perdida_bruta": 90_000,
        })

        kri = c.post("/api/kris", headers=auth, json={
            "nombre": "Expedientes incompletos detectados en el mes", "unidad": "casos",
            "sentido": "ascendente", "umbral_verde": 1, "umbral_ambar": 3, "umbral_rojo": 5,
            "frecuencia": "Mensual", "riesgo_id": riesgo["id"],
            "responsable": "Auditoría Interna",
        }).json()
        base = hoy.replace(day=1)
        for meses, valor in ((3, 1), (2, 2), (1, 6)):
            c.post(f"/api/kris/{kri['id']}/medicion", headers=auth, json={
                "valor": valor, "fecha": (base - timedelta(days=31 * meses)).isoformat(),
            })

        r = c.get("/api/reportes/gerencial.docx", headers=auth)
        completo = texto_de(r.content)

        verificar(
            "El resumen ejecutivo nombra el riesgo que supera la tolerancia",
            "supera la tolerancia aprobada" in completo and riesgo["codigo"] in completo,
            riesgo["codigo"],
        )
        verificar(
            "Señala el indicador que superó su umbral rojo, con su código",
            "superó su umbral rojo" in completo and kri["codigo"] in completo,
            kri["codigo"],
        )
        verificar(
            "Reporta la pérdida neta del periodo y no la histórica",
            "S/ 30,000.00" in completo and "S/ 90,000.00" not in completo,
            "S/ 30 000 del periodo, sin el evento de hace 300 días",
        )
        verificar(
            "Explica qué significa la exposición residual, no solo la cifra",
            "el ambiente de control evita" in completo,
        )
        verificar(
            "Y distingue el diseño de la ejecución de los controles",
            "problema de disciplina operativa" in completo
            and "esfuerzo desperdiciado" in completo,
        )
        verificar(
            "Deja constancia de la calibración con la que se emitió",
            "calibración metodológica vigente" in completo
            and "no es comparable con este" in completo,
        )

        print("\n── Sin planes vencidos, el texto lo dice ────────────────────────────")

        verificar(
            "Afirma explícitamente que ningún plan venció, en vez de omitirlo",
            "Ningún plan superó su fecha de compromiso" in completo,
        )

        # El sistema rechaza retroceder una fecha de compromiso, y hace bien: eso sería
        # falsear el compromiso original. Para simular que pasó el tiempo se mueve la fecha
        # directamente en la base, que es lo que ocurriría solo al llegar el vencimiento.
        from app.core.database import SessionLocal
        from app.domain.models import PlanAccion

        with SessionLocal() as sesion:
            registro = sesion.get(PlanAccion, plan["id"])
            registro.fecha_compromiso = hoy - timedelta(days=15)
            sesion.commit()
        r = c.get("/api/reportes/gerencial.docx", headers=auth)
        con_vencido = texto_de(r.content)
        verificar(
            "Y cuando sí hay uno vencido, informa el atraso promedio",
            "superó su fecha de compromiso sin cerrarse" in con_vencido
            and "atraso promedio" in con_vencido,
        )
        verificar(
            "Con la lectura de qué significa el incumplimiento de plazos",
            "indicador más directo de que el tratamiento del riesgo no está funcionando"
            in con_vencido,
        )

        print("\n── Un reporte por tema trae solo ese tema ───────────────────────────")

        r = c.get("/api/reportes/gerencial.docx", headers=auth,
                  params={"secciones": "resumen,indicadores"})
        titulos = titulos_de(r.content)
        verificar(
            "Un reporte de indicadores trae solo el resumen y los indicadores",
            titulos == ["Resumen ejecutivo", "Indicadores clave de riesgo"],
            " · ".join(titulos),
        )
        solo_kri = texto_de(r.content)
        verificar(
            "Y su título se deriva de la sección elegida",
            "Reporte de indicadores clave de riesgo" in solo_kri,
        )
        verificar(
            "No incluye los cuadros de otras secciones",
            "Inventario de controles" not in solo_kri,
        )

        r = c.get("/api/reportes/gerencial.docx", headers=auth,
                  params={"secciones": "controles,planes"})
        titulos = titulos_de(r.content)
        verificar(
            "Dos secciones combinadas se ordenan canónicamente",
            titulos == ["Ambiente de control", "Planes de acción"],
            " · ".join(titulos),
        )
        verificar(
            "Y el título refleja la combinación",
            "ambiente de control y planes de acción" in texto_de(r.content).lower(),
        )

        r = c.get("/api/reportes/gerencial.docx", headers=auth)
        verificar(
            "El reporte integral trae las once secciones",
            len(titulos_de(r.content)) == 11,
            f"{len(titulos_de(r.content))} secciones",
        )

        print("\n── El periodo acota lo que debe acotar ──────────────────────────────")

        r = c.get("/api/reportes/gerencial.docx", headers=auth, params={
            "secciones": "eventos",
            "desde": (hoy - timedelta(days=400)).isoformat(),
            "hasta": hoy.isoformat(),
        })
        amplio = texto_de(r.content)
        verificar(
            "Con un periodo amplio aparecen los eventos antiguos",
            "S/ 120,000.00" in amplio,
            "los dos eventos: 30 000 + 90 000",
        )

        r = c.get("/api/reportes/gerencial.docx", headers=auth, params={
            "secciones": "eventos",
            "desde": (hoy - timedelta(days=5)).isoformat(),
            "hasta": hoy.isoformat(),
        })
        estrecho = texto_de(r.content)
        verificar(
            "Con un periodo estrecho no aparece ninguno, y el texto lo explica",
            "No se registraron eventos de pérdida" in estrecho,
        )

        r = c.get("/api/reportes/gerencial.docx", headers=auth, params={
            "desde": hoy.isoformat(), "hasta": (hoy - timedelta(days=30)).isoformat(),
        })
        verificar(
            "Un periodo invertido se rechaza",
            r.status_code == 422 and "no puede ser posterior" in str(r.json()["error"]),
        )

        r = c.get("/api/reportes/gerencial.docx", headers=auth,
                  params={"secciones": "inventada"})
        verificar(
            "Una sección inexistente se rechaza indicando las disponibles",
            r.status_code == 422 and "indicadores" in str(r.json()["error"]),
        )

        print("\n── Forma del documento ──────────────────────────────────────────────")

        r = c.get("/api/reportes/gerencial.docx", headers=auth)
        documento = Document(io.BytesIO(r.content))
        verificar(
            "Se entrega como descarga de Word con nombre y fecha",
            "attachment" in r.headers.get("content-disposition", "")
            and "SGR_Gerencial_" in r.headers.get("content-disposition", "")
            and ".docx" in r.headers.get("content-disposition", ""),
            r.headers.get("content-disposition", "")[:54],
        )
        verificar(
            "Usa Satoshi, la familia que el manual de marca define para B89",
            documento.styles["Normal"].font.name == "Satoshi",
        )
        verificar(
            "Los encabezados usan estilos propios de Word, para que la tabla de "
            "contenido funcione",
            any(p.style.name == "Heading 1" for p in documento.paragraphs),
        )
        verificar(
            "Tiene texto explicativo y no solo cuadros",
            sum(1 for p in documento.paragraphs if len(p.text) > 120) >= 12,
            f"{sum(1 for p in documento.paragraphs if len(p.text) > 120)} párrafos extensos",
        )
        verificar(
            "Y advierte que es un borrador para revisar, no un documento final",
            "le dé la forma definitiva antes de presentarla" in texto_de(r.content),
        )

        print("\n── Catálogo de secciones y permisos ────────────────────────────────")

        r = c.get("/api/reportes/gerencial/secciones", headers=auth)
        catalogo = r.json()
        verificar(
            "El catálogo declara las once secciones y cuáles se acotan al periodo",
            len(catalogo["secciones"]) == 11
            and sum(1 for s in catalogo["secciones"] if s["acotada_al_periodo"]) == 6,
            f"{sum(1 for s in catalogo['secciones'] if s['acotada_al_periodo'])} acotadas",
        )
        verificar(
            "Y explica por qué unas se acotan y otras no",
            "no «ocurren» dentro de un mes" in catalogo["nota"],
        )

        roles = {x["nombre"]: x["id"] for x in c.get("/api/admin/roles", headers=auth).json()}
        CLAVE = "Trebol#Marino47x"
        creado = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "consulta.gerencial", "nombre": "Usuario de consulta",
            "clave": CLAVE, "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        })
        if creado.status_code == 201:
            token = c.post("/api/auth/ingresar",
                           json={"usuario": "consulta.gerencial", "clave": CLAVE}).json()
            lector = {"Authorization": f"Bearer {token['token']}"}
            verificar(
                "Un perfil de consulta ve el catálogo de secciones",
                c.get("/api/reportes/gerencial/secciones", headers=lector).status_code == 200,
            )
            verificar(
                "Pero no puede descargar el reporte",
                c.get("/api/reportes/gerencial.docx", headers=lector).status_code == 403,
            )
        else:
            verificar("Un perfil de consulta ve el catálogo de secciones", False)
            verificar("Pero no puede descargar el reporte", False)

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "reporte"}).json()["filas"]
        gerenciales = [a for a in asientos
                       if a["descripcion"] and "gerencial" in a["descripcion"]]
        verificar(
            "Cada emisión queda asentada con su periodo y sus secciones",
            len(gerenciales) >= 8
            and all("secciones" in a["descripcion"] for a in gerenciales),
            gerenciales[0]["descripcion"][:78] + "…",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones del reporte gerencial pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
