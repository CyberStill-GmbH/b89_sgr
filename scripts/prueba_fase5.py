"""
Prueba de la Fase 5: reportes y exportación.

Verifica que los libros se generen completos, que el resumen esté hecho con fórmulas y no
con cifras pegadas, que cada reporte deje constancia de la calibración con la que se
obtuvo, y que el informe del Comité reúna lo que obliga a decidir.

Uso:  PYTHONPATH=. python scripts/prueba_fase5.py
"""
from __future__ import annotations

import io
import sys

from fastapi.testclient import TestClient
from openpyxl import load_workbook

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


CALIF = {
    "d_segun_diseno": 100, "d_oportunidad": 75, "d_periodicidad": 75,
    "d_asignacion": 100, "d_documentacion": 75, "d_constancia": 75,
    "e_materializacion": 75, "e_diseno_cobertura": 75, "e_evidencia": 50,
}


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        # ── Matriz mínima con contenido en cada módulo ───────────────────────
        proceso = c.post("/api/procesos", headers=auth, json={
            "codigo": "PR-090", "nombre": "Proceso para reportes", "critico": True,
        }).json()["id"]

        riesgo = c.post("/api/riesgos", headers=auth, json={
            "tipo": "OPE", "nombre": "Riesgo de prueba para el reporte consolidado",
            "causa": "Causa registrada", "consecuencia": "Consecuencia registrada",
            "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "proceso_id": proceso, "responsable": "Jefatura de Operaciones",
            "nivel_probabilidad": 4, "nivel_impacto": 4, "impacto_soles": 120000,
        }).json()

        # Un riesgo de seguridad ancla su impacto en un activo, así que hace falta uno
        activo_si = c.post("/api/activos", headers=auth, json={
            "codigo": "AI-001", "nombre": "Base de datos de clientes",
            "tipo": "Base de datos", "clasificacion": "Confidencial",
            "confidencialidad": 5, "integridad": 4, "disponibilidad": 4,
        }).json()["id"]

        riesgo_si = c.post("/api/riesgos", headers=auth, json={
            "tipo": "SIC", "nombre": "Riesgo de seguridad para contrastar el reporte",
            "dimension_si": "Confidencialidad", "activos": [activo_si],
            "proceso_id": proceso,
            "nivel_probabilidad": 2, "nivel_impacto": 5,
        }).json()

        control = c.post(f"/api/riesgos/{riesgo['id']}/controles", headers=auth, json={
            "nombre": "Control evaluado para el inventario", "tipo": "Preventivo",
            "frecuencia": "Mensual", "responsable": "Jefatura de Operaciones",
        }).json()
        c.post(f"/api/controles/{control['id']}/evaluar", headers=auth, json=CALIF)

        plan = c.post("/api/planes", headers=auth, json={
            "riesgo_id": riesgo["id"], "accion": "Acción de tratamiento para el reporte",
            "responsable": "Jefatura de TI", "fecha_compromiso": _en_dias(30),
        }).json()["plan"]
        c.post(f"/api/planes/{plan['id']}/avance", headers=auth, json={
            "avance": 40, "comentario": "Avance registrado",
            "nueva_fecha_compromiso": _en_dias(90),
        })

        c.post("/api/eventos", headers=auth, json={
            "titulo": "Evento de pérdida para la base del reporte",
            "riesgo_id": riesgo["id"], "fecha_ocurrencia": "2026-05-10",
            "fecha_descubrimiento": "2026-05-12",
            "perdida_bruta": 9000, "recuperacion": 2000, "perdida_potencial": 18000,
        })

        kri = c.post("/api/kris", headers=auth, json={
            "nombre": "Indicador para el reporte", "unidad": "casos",
            "sentido": "ascendente", "umbral_verde": 1, "umbral_ambar": 3, "umbral_rojo": 5,
            "frecuencia": "Mensual", "riesgo_id": riesgo["id"], "responsable": "Riesgos",
        }).json()
        for fecha, valor in (("2026-05-15", 2), ("2026-06-15", 4), ("2026-07-15", 6)):
            c.post(f"/api/kris/{kri['id']}/medicion", headers=auth,
                   json={"valor": valor, "fecha": fecha})

        c.post("/api/seguimiento", headers=auth, json={
            "riesgo_id": riesgo["id"], "tipo": "Revisión periódica",
            "hallazgo": "Revisión registrada para el reporte de seguimiento",
        })

        print("\n── El catálogo declara qué se puede exportar ────────────────────────")

        r = c.get("/api/reportes/catalogo", headers=auth)
        catalogo = r.json()
        verificar(
            "El catálogo lista el consolidado y todos los reportes individuales",
            r.status_code == 200 and len(catalogo["individuales"]) == 13
            and {"apetito", "areas", "procesos", "activos", "proyectos", "tareas"}
                <= {x["nombre"] for x in catalogo["individuales"]},
            f"{len(catalogo['individuales'])} reportes individuales",
        )
        verificar(
            "Cada reporte individual admite Excel y CSV",
            all(x["formatos"] == ["xlsx", "csv"] for x in catalogo["individuales"]),
        )

        r = c.get("/api/reportes/inventado.xlsx", headers=auth)
        verificar(
            "Un reporte inexistente se rechaza indicando los disponibles",
            r.status_code == 404 and "matriz" in str(r.json()["error"]),
        )

        print("\n── Los reportes individuales se generan completos ───────────────────")

        esperados = {
            "matriz": ("Matriz", 2), "controles": ("Controles", 1), "planes": ("Planes", 1),
            "eventos": ("Eventos", 1), "indicadores": ("Indicadores", 1),
            "mediciones": ("Mediciones", 3), "seguimiento": ("Seguimiento", 1),
            "apetito": ("Apetito", 0),
        }
        problemas = []
        for nombre, (hoja_esperada, filas_esperadas) in esperados.items():
            r = c.get(f"/api/reportes/{nombre}.xlsx", headers=auth)
            if r.status_code != 200:
                problemas.append(f"{nombre}: HTTP {r.status_code}")
                continue
            libro = load_workbook(io.BytesIO(r.content))
            hoja = libro[hoja_esperada]
            # La cabecera va en la fila 4; los datos empiezan en la 5
            filas = sum(1 for f in hoja.iter_rows(min_row=5) if f[0].value and f[1].value)
            if hoja_esperada not in libro.sheetnames:
                problemas.append(f"{nombre}: falta la hoja {hoja_esperada}")
            elif filas != filas_esperadas:
                problemas.append(f"{nombre}: {filas} filas, se esperaban {filas_esperadas}")
        verificar(
            "Los ocho reportes se generan con la cantidad de filas esperada",
            not problemas, "; ".join(problemas) if problemas else "matriz, controles, planes, "
            "eventos, indicadores, mediciones, seguimiento, apetito",
        )

        r = c.get("/api/reportes/matriz.xlsx", headers=auth)
        verificar(
            "El archivo se entrega como descarga con nombre y fecha",
            "attachment" in r.headers.get("content-disposition", "")
            and "SGR_Matriz_" in r.headers.get("content-disposition", ""),
            r.headers.get("content-disposition", "")[:52],
        )

        libro = load_workbook(io.BytesIO(r.content))
        hoja = libro["Matriz"]
        cabecera = [celda.value for celda in hoja[4]]
        verificar(
            "La matriz exporta las 34 columnas de la metodología",
            len(cabecera) == 34 and "Criticidad residual" in cabecera
            and "Exposición residual S/" in cabecera,
            f"{len(cabecera)} columnas",
        )
        verificar(
            "La cabecera queda fija y con filtro para trabajar el cuadro",
            hoja.freeze_panes == "A5" and hoja.auto_filter.ref is not None,
            f"panel fijo en {hoja.freeze_panes}, filtro {hoja.auto_filter.ref}",
        )
        verificar(
            "Todo el libro usa una tipografía profesional",
            hoja["A4"].font.name == "Arial" and hoja["A5"].font.name == "Arial",
        )

        texto_pie = " ".join(
            str(celda.value) for fila in hoja.iter_rows() for celda in fila
            if celda.value and "Escala de criticidad" in str(celda.value)
        )
        verificar(
            "Cada reporte deja constancia de la calibración con la que se generó",
            "factores" in texto_pie and "Factor de mitigación" in texto_pie,
            texto_pie[:74] + "…" if texto_pie else "sin constancia",
        )

        print("\n── El consolidado reúne todo en un solo libro ───────────────────────")

        r = c.get("/api/reportes/consolidado.xlsx", headers=auth)
        verificar("El consolidado se genera", r.status_code == 200,
                  f"{len(r.content):,} bytes")
        libro = load_workbook(io.BytesIO(r.content))
        verificar(
            "Trae portada, resumen, las ocho hojas de datos y la metodología",
            libro.sheetnames == ["Portada", "Resumen", "Matriz", "Controles", "Planes",
                                 "Eventos", "Indicadores", "Mediciones", "Seguimiento",
                                 "Apetito", "Metodologia"],
            f"{len(libro.sheetnames)} hojas",
        )
        verificar(
            "Excel recalcula el libro al abrirlo",
            libro.calculation.fullCalcOnLoad is True,
        )

        resumen = libro["Resumen"]
        formulas = [
            celda.value for fila in resumen.iter_rows() for celda in fila
            if isinstance(celda.value, str) and celda.value.startswith("=")
        ]
        verificar(
            "El resumen está hecho con fórmulas, no con cifras pegadas",
            len(formulas) >= 20 and all("Matriz!" in f or f.startswith("=B") for f in formulas),
            f"{len(formulas)} fórmulas sobre la hoja Matriz",
        )
        verificar(
            "Las fórmulas usan funciones que cualquier Excel evalúa",
            all(any(x in f for x in ("COUNTIF", "COUNTA", "SUM", "=B")) for f in formulas)
            and not any(x in " ".join(formulas)
                        for x in ("XLOOKUP", "FILTER", "UNIQUE", "TEXTJOIN")),
        )

        portada = libro["Portada"]
        texto_portada = " ".join(
            str(celda.value) for fila in portada.iter_rows() for celda in fila if celda.value
        )
        verificar(
            "La portada declara el contenido y la calibración vigente",
            "CALIBRACIÓN VIGENTE" in texto_portada and "Factor de mitigación" in texto_portada
            and "CONTENIDO DEL LIBRO" in texto_portada,
        )
        verificar(
            "La portada advierte que el resumen se recalcula si se toca la matriz",
            "se recalculan" in texto_portada,
        )

        metodologia_hoja = libro["Metodologia"]
        texto_metodologia = " ".join(
            str(celda.value) for fila in metodologia_hoja.iter_rows()
            for celda in fila if celda.value
        )
        verificar(
            "La hoja de metodología documenta escalas, pesos y fórmulas",
            all(x in texto_metodologia for x in
                ("ESCALA DE PROBABILIDAD", "ESCALA DE IMPACTO",
                 "PESOS DE EVALUACIÓN DEL CONTROL", "FÓRMULAS", "CALIBRACIÓN VIGENTE")),
        )

        print("\n── El resumen sigue a la calibración ────────────────────────────────")

        # Al cambiar la escala, la matriz se revalora y el reporte debe reflejarlo
        c.post("/api/catalogos/calibracion", headers=auth, json={
            "escala_criticidad": "normalizada", "aplicar_umbrales_sugeridos": True,
        })
        r = c.get("/api/reportes/matriz.xlsx", headers=auth)
        hoja = load_workbook(io.BytesIO(r.content))["Matriz"]
        columna_score = [celda.value for celda in hoja[4]].index("Score inherente") + 1
        scores = [hoja.cell(row=f, column=columna_score).value
                  for f in range(5, 5 + 2)]
        verificar(
            "Con la escala normalizada, los scores del reporte bajan a la matriz 5×5",
            all(s is not None and s <= 25 for s in scores),
            f"scores {scores}",
        )
        texto = " ".join(
            str(celda.value) for fila in hoja.iter_rows() for celda in fila
            if celda.value and "Escala de criticidad" in str(celda.value)
        )
        verificar(
            "Y el pie del reporte declara que se usó la escala normalizada",
            "normalizada" in texto,
        )

        c.post("/api/catalogos/calibracion", headers=auth, json={
            "escala_criticidad": "factores", "aplicar_umbrales_sugeridos": True,
        })

        print("\n── CSV para cargar en otra herramienta ──────────────────────────────")

        r = c.get("/api/reportes/matriz.csv", headers=auth)
        verificar(
            "El CSV se entrega con separador de punto y coma",
            r.status_code == 200 and r.text.count(";") > 30,
            f"{len(r.text.splitlines())} líneas",
        )
        verificar(
            "Lleva marca de orden de bytes, para que Excel respete los acentos",
            r.content.startswith(b"\xef\xbb\xbf"),
        )
        primera = r.text.splitlines()[0].lstrip("\ufeff")
        verificar(
            "Las columnas del CSV son las mismas del Excel",
            primera.split(";")[0] == "Código" and "Criticidad residual" in primera,
        )

        print("\n── Informe para el Comité ───────────────────────────────────────────")

        r = c.get("/api/reportes/informe-comite", headers=auth)
        informe = r.json()
        verificar(
            "El informe reúne el perfil, la calibración y lo que exige decisión",
            r.status_code == 200
            and set(informe) >= {"perfil", "calibracion", "requieren_decision", "perdidas"},
        )
        decision = informe["requieren_decision"]
        verificar(
            "Señala los riesgos sin controles evaluados",
            len(decision["riesgos_sin_controles_evaluados"]) == 1,
            decision["riesgos_sin_controles_evaluados"][0]["codigo"],
        )
        verificar(
            "Señala los indicadores en alerta",
            len(decision["indicadores_en_rojo"]) >= 1,
        )
        verificar(
            "Señala los eventos sin causa raíz",
            len(decision["eventos_sin_causa_raiz"]) == 1,
        )
        verificar(
            "Cuenta los planes reprogramados, que es lo que se discute en sesión",
            decision["planes_reprogramados"] == 1,
        )
        verificar(
            "Reporta la pérdida registrada y la evitada por los controles",
            informe["perdidas"]["perdida_neta"] == 7000
            and informe["perdidas"]["perdida_evitada_por_controles"] == 18000,
            f"neta S/ {informe['perdidas']['perdida_neta']:,.0f}, "
            f"evitada S/ {informe['perdidas']['perdida_evitada_por_controles']:,.0f}",
        )

        print("\n── Permisos y constancia ────────────────────────────────────────────")

        # La clave no puede contener el nombre de la entidad: la política lo rechaza.
        CLAVE = "Trebol#Marino47x"
        roles = {r["nombre"]: r["id"] for r in c.get("/api/admin/roles", headers=auth).json()}
        consulta = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "consulta.reportes", "nombre": "Usuario de solo consulta",
            "clave": CLAVE, "roles": [roles["Consulta"]],
        })
        if consulta.status_code == 201:
            token = c.post("/api/auth/ingresar", json={
                "usuario": "consulta.reportes", "clave": CLAVE,
            })
            # La cuenta nueva debe cambiar la clave, así que se prueba con el rol vía permisos
            verificar(
                "Se puede crear una cuenta de solo consulta para probar el permiso",
                token.status_code == 200,
            )
            perfil = token.json()
            verificar(
                "El rol de Consulta no incluye el permiso de exportar",
                "reporte:exportar" not in perfil["permisos"]
                and "reporte:ver" in perfil["permisos"],
                f"{len(perfil['permisos'])} permisos, sin exportar",
            )
        else:
            verificar("Se puede crear una cuenta de solo consulta", False,
                      consulta.text[:80])
            verificar("El rol de Consulta no incluye el permiso de exportar", False)

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"entidad": "reporte"}).json()["filas"]
        verificar(
            "Cada exportación queda asentada en la pista de auditoría",
            len(asientos) >= 10 and all(a["accion"] == "exportar" for a in asientos),
            f"{len(asientos)} exportaciones registradas",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de la Fase 5 pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
