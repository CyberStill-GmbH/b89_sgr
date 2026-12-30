"""
Prueba de importación y plantillas.

Importar es la operación más peligrosa del sistema: un archivo mal armado puede dejar la
matriz incoherente. Por eso lo que más se verifica acá no es que la carga funcione, sino que
**falle bien**: que un archivo con un error no cargue nada, que las referencias por código se
resuelvan de verdad, y que un riesgo importado quede con exactamente la misma valoración que
uno registrado a mano.

Uso:  PYTHONPATH=. python scripts/prueba_importacion.py
"""
from __future__ import annotations

import io
import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.core.config import settings
from app.core import security
from app.main import app
from app.modules.importacion.plantillas import PLANTILLAS

from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


def armar(hoja_nombre: str, titulos: list[str], filas: list[list]) -> bytes:
    """Construye un libro con la forma de la plantilla, para simular uno lleno."""
    libro = Workbook()
    hoja = libro.active
    hoja.title = hoja_nombre
    for indice, titulo in enumerate(titulos, start=1):
        hoja.cell(row=6, column=indice, value=titulo)
    for numero, fila in enumerate(filas, start=7):
        for indice, valor in enumerate(fila, start=1):
            hoja.cell(row=numero, column=indice, value=valor)
    flujo = io.BytesIO()
    libro.save(flujo)
    flujo.seek(0)
    return flujo.read()


def main() -> int:
    with TestClient(app) as c:
        auth = ingresar_admin(c)

        print("\n── El catálogo de plantillas ────────────────────────────────────────")

        r = c.get("/api/importacion/catalogo", headers=auth)
        catalogo = r.json()
        verificar(
            "El catálogo lista todas las plantillas en orden de carga",
            # La cifra se toma del propio registro: atarla a un número fijo hacía que la prueba
            # fallara al añadir una plantilla, sin que nada estuviera mal.
            r.status_code == 200
            and len(catalogo["plantillas"]) == len(PLANTILLAS)
            and [p["orden"] for p in catalogo["plantillas"]] == sorted(
                x.orden for x in PLANTILLAS.values()),
            " → ".join(p["nombre"] for p in catalogo["plantillas"][:4]) + " → …",
        )
        verificar(
            "Cada plantilla declara qué debe existir antes",
            next(p for p in catalogo["plantillas"] if p["clave"] == "controles")["requiere"]
            == ["Riesgos"]
            and "Activos de información" in
            next(p for p in catalogo["plantillas"] if p["clave"] == "riesgos")["requiere"],
        )
        verificar(
            "Y advierte que la carga es completa o no es",
            "completa o no es" in catalogo["advertencia"],
        )

        print("\n── La plantilla que se descarga ─────────────────────────────────────")

        r = c.get("/api/importacion/plantilla/riesgos.xlsx", headers=auth)
        verificar(
            "La plantilla de riesgos se descarga como Excel",
            r.status_code == 200 and r.headers["content-type"] == EXCEL
            and "Plantilla_Riesgos_" in r.headers.get("content-disposition", ""),
            f"{len(r.content):,} bytes",
        )
        libro = load_workbook(io.BytesIO(r.content))
        verificar(
            "Trae la hoja de datos, las instrucciones y los valores admitidos",
            set(libro.sheetnames) == {"Riesgos", "Instrucciones", "Valores admitidos"},
            ", ".join(libro.sheetnames),
        )

        hoja = libro["Riesgos"]
        titulos = [c.value for c in hoja[6] if c.value]
        verificar(
            "La cabecera trae las 18 columnas de la matriz",
            len(titulos) == 18 and "Nivel de probabilidad" in titulos
            and "Códigos de activos afectados" in titulos,
            f"{len(titulos)} columnas",
        )
        verificar(
            "Las columnas obligatorias se distinguen en el rosa de marca",
            hoja.cell(row=6, column=1).fill.fgColor.rgb.endswith("FF5999"),
            "Tipo, Nombre, Probabilidad e Impacto",
        )
        verificar(
            "La fila de ejemplo está marcada para que el importador la ignore",
            "EJEMPLO" in str(hoja.cell(row=7, column=len(titulos) + 1).value or "").upper(),
        )
        verificar(
            "Todo el libro usa una tipografía profesional",
            hoja.cell(row=6, column=1).font.name == "Arial",
        )

        instrucciones = " ".join(
            str(c.value) for f in libro["Instrucciones"].iter_rows() for c in f if c.value
        )
        verificar(
            "Las instrucciones explican el flujo y las reglas metodológicas",
            "no se carga nada" in instrucciones
            and "Basilea" in instrucciones
            and "código lo genera el sistema" in instrucciones,
        )
        admitidos = " ".join(
            str(c.value) for f in libro["Valores admitidos"].iter_rows() for c in f if c.value
        )
        verificar(
            "Y la hoja de valores admitidos trae las opciones exactas",
            "Fraude interno" in admitidos and "Procesos internos" in admitidos,
        )

        r = c.get("/api/importacion/plantillas.xlsx", headers=auth)
        juego = load_workbook(io.BytesIO(r.content))
        verificar(
            "El juego completo trae una hoja por plantilla, más el orden de carga",
            r.status_code == 200 and juego.sheetnames[0] == "Orden de carga"
            and len(juego.sheetnames) == len(PLANTILLAS) + 1,
            f"{len(juego.sheetnames)} hojas",
        )

        r = c.get("/api/importacion/plantilla/inventada.xlsx", headers=auth)
        verificar("Una plantilla inexistente se rechaza", r.status_code == 404)

        print("\n── Cargar la jerarquía completa ─────────────────────────────────────")

        # Áreas
        archivo = armar("Areas",
                        ["Código", "Nombre", "Responsable", "Correo del responsable",
                         "Línea de defensa"],
                        [["OPE", "Operaciones", "Jefatura de Operaciones", None, 1],
                         ["TI", "Tecnología de la Información", "Jefatura de TI", None, 1]])
        r = c.post("/api/importacion/areas/revisar", headers=auth,
                   files={"archivo": ("areas.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "La revisión lee las filas y las declara válidas sin cargar nada",
            r.status_code == 200 and r.json()["filas_validas"] == 2
            and r.json()["puede_aplicarse"] is True,
            r.json()["nota"][:52] + "…",
        )
        verificar(
            "Y efectivamente no cargó nada",
            len(c.get("/api/areas", headers=auth).json()) == 0,
        )

        r = c.post("/api/importacion/areas/aplicar", headers=auth,
                   files={"archivo": ("areas.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar("Aplicar carga las áreas", r.status_code == 200
                  and r.json()["creados"] == 2, r.json().get("mensaje", r.text[:80]))

        # Procesos, que referencian el área por su código
        archivo = armar("Procesos",
                        ["Código", "Nombre", "Tipo", "Código del área", "¿Es crítico?"],
                        [["PR-001", "Desembolso de créditos", "Operativo", "OPE", "Sí"],
                         ["PR-002", "Gestión de accesos lógicos", "Apoyo", "TI", "Sí"]])
        r = c.post("/api/importacion/procesos/aplicar", headers=auth,
                   files={"archivo": ("procesos.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar("Los procesos se cargan resolviendo el área por su código",
                  r.status_code == 200 and r.json()["creados"] == 2)
        procesos = c.get("/api/procesos", headers=auth).json()
        areas = {a["codigo"]: a["id"] for a in c.get("/api/areas", headers=auth).json()}
        verificar(
            "Y quedan efectivamente ligados al área correcta",
            next(p for p in procesos if p["codigo"] == "PR-001")["area_id"] == areas["OPE"],
        )

        # Activos, que la matriz de seguridad necesita
        archivo = armar("Activos",
                        ["Código", "Nombre", "Confidencialidad", "Integridad",
                         "Disponibilidad", "Código del proceso"],
                        [["AI-001", "Base de datos de clientes", 5, 4, 4, "PR-002"]])
        r = c.post("/api/importacion/activos/aplicar", headers=auth,
                   files={"archivo": ("activos.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Los activos de información se cargan y su criticidad se calcula sola",
            r.status_code == 200 and r.json()["creados"] == 1
            and c.get("/api/activos", headers=auth).json()[0]["criticidad"] == "Muy alta",
            "C5 I4 D4 → Muy alta, por el máximo",
        )

        # Riesgos
        titulos_riesgo = ["Tipo", "Nombre del riesgo", "Causa", "Factor de riesgo",
                          "Categoría de evento", "Código del proceso", "Responsable",
                          "Nivel de probabilidad", "Nivel de impacto", "Impacto estimado S/",
                          "Estrategia"]
        archivo = armar("Riesgos", titulos_riesgo, [
            ["OPE", "Desembolso con documentación incompleta", "Verificación débil",
             "Procesos internos", "Ejecución, entrega y gestión de procesos", "PR-001",
             "Jefatura de Operaciones", 4, 4, 150000, "Reducir"],
            ["OPE", "Faltante de efectivo en caja de agencia", "Sin arqueo intermedio",
             "Personal", "Fraude interno", "PR-001", "Jefatura de Agencias", 3, 3, 30000,
             "Reducir"],
        ])
        r = c.post("/api/importacion/riesgos/aplicar", headers=auth,
                   files={"archivo": ("riesgos.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar("Los riesgos se cargan", r.status_code == 200 and r.json()["creados"] == 2,
                  ", ".join(x["codigo"] for x in r.json()["detalle"]))

        verificar(
            "El sistema genera sus códigos, no el archivo",
            [x["codigo"] for x in r.json()["detalle"]] == ["R-OPE-001", "R-OPE-002"],
        )

        # Un riesgo de seguridad, que se ancla en el activo y no admite importe
        archivo = armar("Riesgos",
                        ["Tipo", "Nombre del riesgo", "Dimensión afectada",
                         "Códigos de activos afectados", "Nivel de probabilidad",
                         "Nivel de impacto"],
                        [["SIC", "Acceso no autorizado a la base de clientes",
                          "Confidencialidad", "AI-001", 3, 5]])
        r = c.post("/api/importacion/riesgos/aplicar", headers=auth,
                   files={"archivo": ("si.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Un riesgo de seguridad se importa con su activo afectado",
            r.status_code == 200 and r.json()["detalle"][0]["codigo"] == "R-SIC-001",
            r.json()["detalle"][0]["codigo"] if r.status_code == 200 else r.text[:90],
        )
        si = c.get("/api/riesgos/codigo/R-SIC-001", headers=auth).json()
        verificar(
            "Y su impacto queda anclado en la valoración del activo",
            len(si["activos"]) == 1
            and si["impacto_por_activo"]["nivel_sugerido"] == 5
            and si["impacto_soles"] is None,
            "confidencialidad 5 del activo AI-001 → impacto 5, sin importe",
        )

        archivo = armar("Riesgos",
                        ["Tipo", "Nombre del riesgo", "Dimensión afectada",
                         "Códigos de activos afectados", "Nivel de probabilidad",
                         "Nivel de impacto", "Impacto estimado S/"],
                        [["SIC", "Riesgo de seguridad valorado en dinero", "Integridad",
                          "AI-001", 2, 2, 50000]])
        r = c.post("/api/importacion/riesgos/aplicar", headers=auth,
                   files={"archivo": ("si_mal.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Y la regla del importe también se aplica al importar",
            r.status_code == 422,
            "un riesgo SI no se valora en soles",
        )

        riesgos = c.get("/api/riesgos", headers=auth).json()
        importado = next(x for x in riesgos if x["codigo"] == "R-OPE-001")
        verificar(
            "Un riesgo importado queda con la misma valoración que uno registrado a mano",
            importado["score_inherente"] == 240
            and importado["criticidad_inherente"] == "Muy alto"
            and importado["exposicion_inherente"] == 2400000.0,
            f"score {importado['score_inherente']:g} · "
            f"{importado['criticidad_inherente']} · "
            f"exposición S/ {importado['exposicion_inherente']:,.0f}",
        )

        # Controles con sus nueve calificaciones
        titulos_control = ["Código del riesgo", "Nombre del control", "Tipo", "Naturaleza",
                           "Frecuencia", "Responsable", "Evidencia esperada",
                           "Según su diseño", "Oportunidad", "Periodicidad", "Asignación",
                           "Documentación", "Constancia", "Materialización",
                           "Diseño y cobertura", "Evidencia"]
        archivo = armar("Controles", titulos_control, [
            ["R-OPE-001", "Verificación documental de doble firma", "Preventivo", "Manual",
             "Por evento", "Jefatura de Operaciones", "Expediente firmado",
             100, 100, 75, 100, 100, 100, 100, 100, 75],
            ["R-OPE-002", "Arqueo de caja al cierre de turno", "Detectivo", "Manual",
             "Diaria", "Jefatura de Agencias", "Acta de arqueo",
             75, 50, 75, 100, 50, 50, 75, 50, 50],
        ])
        r = c.post("/api/importacion/controles/aplicar", headers=auth,
                   files={"archivo": ("controles.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar("Los controles se cargan bajo su riesgo",
                  r.status_code == 200 and r.json()["creados"] == 2,
                  ", ".join(x["codigo"] for x in r.json()["detalle"]))
        verificar(
            "Su código se deriva del riesgo, como si se hubieran creado a mano",
            [x["codigo"] for x in r.json()["detalle"]] == ["C-OPE-001.1", "C-OPE-002.1"],
        )

        detalle = c.get(f"/api/riesgos/{importado['id']}", headers=auth).json()
        verificar(
            "Las nueve calificaciones se aplicaron y el residual se recalculó",
            detalle["solidez_controles"] is not None
            and detalle["score_residual"] is not None
            and detalle["score_residual"] < detalle["score_inherente"],
            f"solidez {detalle['solidez_controles']:g} · residual "
            f"{detalle['score_residual']:g} ({detalle['criticidad_residual']})",
        )

        # Planes, colgados del control
        archivo = armar("Planes",
                        ["Código del control", "Acción", "Responsable",
                         "Fecha de compromiso"],
                        [["C-OPE-001.1", "Automatizar la validación documental en el core",
                          "Jefatura de TI", (date.today() + timedelta(days=60)).isoformat()]])
        r = c.post("/api/importacion/planes/aplicar", headers=auth,
                   files={"archivo": ("planes.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar("Los planes se cargan sobre su control",
                  r.status_code == 200 and r.json()["creados"] == 1,
                  r.json()["detalle"][0]["codigo"])
        plan = c.get("/api/planes", headers=auth).json()[0]
        verificar(
            "Y el riesgo se derivó del control, sin indicarlo en el archivo",
            plan["control_codigo"] == "C-OPE-001.1" and plan["riesgo_codigo"] == "R-OPE-001",
            f"{plan['codigo']} corrige {plan['control_codigo']} · {plan['riesgo_codigo']}",
        )

        # Indicadores y su serie histórica
        archivo = armar("Indicadores",
                        ["Nombre", "Tipo", "Unidad", "Sentido", "Umbral verde",
                         "Umbral ámbar", "Umbral rojo", "Frecuencia", "Código del riesgo"],
                        [["Faltantes de caja en el mes", "OPE", "casos", "ascendente",
                          1, 3, 5, "Mensual", "R-OPE-002"]])
        r = c.post("/api/importacion/indicadores/aplicar", headers=auth,
                   files={"archivo": ("kris.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar("Los indicadores se cargan", r.status_code == 200
                  and r.json()["detalle"][0]["codigo"] == "KRI-01")

        base = date.today().replace(day=1)
        archivo = armar("Mediciones",
                        ["Código del indicador", "Fecha de la medición", "Valor",
                         "Comentario"],
                        [["KRI-01", (base - timedelta(days=93)).isoformat(), 1, "Cierre"],
                         ["KRI-01", (base - timedelta(days=62)).isoformat(), 2, "Cierre"],
                         ["KRI-01", (base - timedelta(days=31)).isoformat(), 6, "Cierre"]])
        r = c.post("/api/importacion/mediciones/aplicar", headers=auth,
                   files={"archivo": ("mediciones.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "La serie histórica de un indicador se carga de una vez",
            r.status_code == 200 and r.json()["creados"] == 3,
            "3 meses cargados",
        )
        kri = c.get("/api/kris", headers=auth).json()[0]
        # Umbrales verde 1, ámbar 3, rojo 5. Un 6 pasa el umbral rojo, así que es Rojo; un 5
        # todavía sería ámbar, porque el límite declarado está dentro del límite. El archivo
        # no trae semáforo: lo calcula el sistema con los umbrales de hoy.
        verificar(
            "El semáforo y la tendencia los calcula el sistema, no el archivo",
            kri["estado_actual"] == "Rojo" and kri["tendencia"] == "Deteriora",
            f"{kri['valor_actual']:g} casos → {kri['estado_actual']}, "
            f"{kri['tendencia'].lower()}",
        )

        print("\n── Lo que debe rechazarse, sin cargar nada ──────────────────────────")

        antes = len(c.get("/api/riesgos", headers=auth).json())

        # Una fila mala entre dos buenas
        archivo = armar("Riesgos", titulos_riesgo, [
            ["OPE", "Riesgo correcto que no debería cargarse", "Causa", "Procesos internos",
             "Fraude interno", "PR-001", "Alguien", 2, 2, 1000, "Reducir"],
            ["OPE", "Riesgo con probabilidad fuera de la escala", "Causa", "Procesos internos",
             "Fraude interno", "PR-001", "Alguien", 9, 2, 1000, "Reducir"],
        ])
        r = c.post("/api/importacion/riesgos/revisar", headers=auth,
                   files={"archivo": ("mal.xlsx", io.BytesIO(archivo), EXCEL)})
        revision = r.json()
        verificar(
            "La revisión señala la fila y la columna del problema",
            revision["filas_con_error"] == 1
            and revision["puede_aplicarse"] is False
            and "Nivel de probabilidad" in revision["detalle"][1]["problemas"][0],
            revision["detalle"][1]["problemas"][0][:64] + "…",
        )
        r = c.post("/api/importacion/riesgos/aplicar", headers=auth,
                   files={"archivo": ("mal.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Aplicar un archivo con errores se rechaza por completo",
            r.status_code == 422 and "No se cargó nada" in str(r.json()["error"]),
        )
        verificar(
            "Y la fila que sí era válida tampoco se cargó",
            len(c.get("/api/riesgos", headers=auth).json()) == antes,
            f"{antes} riesgos antes y después",
        )

        archivo = armar("Controles", ["Código del riesgo", "Nombre del control"],
                        [["R-OPE-999", "Control de un riesgo que no existe"]])
        r = c.post("/api/importacion/controles/revisar", headers=auth,
                   files={"archivo": ("x.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Una referencia a un código inexistente se explica con claridad",
            r.json()["filas_con_error"] == 1
            and "no existe ningún registro" in r.json()["detalle"][0]["problemas"][0],
        )

        archivo = armar("Areas", ["Código", "Nombre", "Línea de defensa"],
                        [["OPE", "Área repetida", 1]])
        r = c.post("/api/importacion/areas/revisar", headers=auth,
                   files={"archivo": ("dup.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Un código que ya existe en el sistema se informa como error",
            r.json()["filas_con_error"] == 1
            and "ya existe en el sistema" in r.json()["detalle"][0]["problemas"][0],
        )

        archivo = armar("Areas", ["Código", "Nombre", "Línea de defensa"],
                        [["NUE", "Área nueva", 1], ["NUE", "La misma otra vez", 2]])
        r = c.post("/api/importacion/areas/revisar", headers=auth,
                   files={"archivo": ("dup2.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Un código repetido dentro del propio archivo también",
            r.json()["filas_con_error"] == 1
            and "de este mismo archivo" in r.json()["detalle"][1]["problemas"][0],
        )

        archivo = armar("Riesgos", ["Tipo", "Nombre del riesgo", "Nivel de probabilidad",
                                    "Nivel de impacto"],
                        [["OPE", "Riesgo operacional sin factor ni categoría", 3, 3]])
        r = c.post("/api/importacion/riesgos/aplicar", headers=auth,
                   files={"archivo": ("incompleto.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "La regla metodológica también se aplica al importar",
            r.status_code == 422,
            "un riesgo RO exige factor y categoría de evento",
        )

        archivo = armar("Riesgos", ["Tipo", "Nombre del riesgo"],
                        [["OPE", "Riesgo sin los niveles obligatorios"]])
        r = c.post("/api/importacion/riesgos/revisar", headers=auth,
                   files={"archivo": ("falta.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Faltar una columna obligatoria se avisa antes de leer las filas",
            r.status_code == 422 and "columnas obligatorias" in str(r.json()["error"]),
            str(r.json()["error"]["detalles"][0])[:52],
        )

        r = c.post("/api/importacion/riesgos/revisar", headers=auth,
                   files={"archivo": ("cualquiera.txt", io.BytesIO(b"no soy excel"),
                                      "text/plain")})
        verificar("Un archivo que no es Excel se rechaza", r.status_code == 422)

        libro_vacio = Workbook()
        libro_vacio.active.title = "Riesgos"
        flujo = io.BytesIO()
        libro_vacio.save(flujo)
        r = c.post("/api/importacion/riesgos/revisar", headers=auth,
                   files={"archivo": ("vacio.xlsx", io.BytesIO(flujo.getvalue()), EXCEL)})
        verificar(
            "Un archivo sin encabezados se explica en vez de fallar de forma confusa",
            r.status_code == 422 and "encabezados" in str(r.json()["error"]),
        )

        print("\n── Tolerancia con quien reordena la plantilla ───────────────────────")

        archivo = armar("Areas",
                        ["Nombre", "Línea de defensa", "Código", "Responsable"],
                        [["Auditoría Interna", 3, "AUD", "Jefatura de Auditoría"]])
        r = c.post("/api/importacion/areas/aplicar", headers=auth,
                   files={"archivo": ("reordenada.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Las columnas se localizan por su título, no por su posición",
            r.status_code == 200 and r.json()["creados"] == 1,
            "columna de código en tercera posición",
        )

        archivo = armar("HojaConOtroNombre", ["Código", "Nombre", "Línea de defensa"],
                        [["RIE", "Riesgos", 2]])
        r = c.post("/api/importacion/areas/aplicar", headers=auth,
                   files={"archivo": ("otra.xlsx", io.BytesIO(archivo), EXCEL)})
        verificar(
            "Y un libro de una sola hoja se acepta aunque tenga otro nombre",
            r.status_code == 200 and r.json()["creados"] == 1,
        )

        print("\n── Las referencias se resuelven por código o por nombre ────────────")

        import io as _io

        from openpyxl import Workbook as _Libro

        TIPO_XLSX = ("application/vnd.openxmlformats-officedocument"
                     ".spreadsheetml.sheet")
        c.post("/api/accesos/aplicativos", headers=auth,
               json={"nombre": "Sistema de Créditos"})
        # Se crea el área con un código y un nombre conocidos, para poder referirla de las dos
        # formas en la misma hoja.
        c.post("/api/areas", headers=auth, json={
            "codigo": "REFNEG", "nombre": "Negocios de referencia", "linea_defensa": 1})

        def revisar_hoja(clave, hoja, cabecera, filas):
            libro = _Libro()
            h = libro.active
            h.title = hoja
            h.append(cabecera)
            for f in filas:
                h.append(f)
            memoria = _io.BytesIO()
            libro.save(memoria)
            return c.post(f"/api/importacion/{clave}/revisar", headers=auth,
                          files={"archivo": ("x.xlsx", memoria.getvalue(), TIPO_XLSX)}).json()

        d = revisar_hoja("cargos", "Cargos", ["Nombre del cargo", "Área", "Descripción"], [
            ["Cargo por nombre", "Negocios de referencia", "ok"],
            ["Cargo por código", "REFNEG", "ok"],
            ["Cargo con área inventada", "Área que no existe", "x"],
        ])
        verificar(
            "Un área se puede indicar por su nombre o por su código, indistintamente",
            d["filas_validas"] == 2 and d["filas_con_error"] == 1,
            f"válidas {d['filas_validas']} · con error {d['filas_con_error']}",
        )
        problema = next((x for f in d["detalle"] for x in (f.get("problemas") or [])), "")
        verificar(
            "Y cuando no existe, el aviso menciona las dos formas de indicarlo",
            "código o el nombre" in problema,
            problema[:60],
        )

        # Un aplicativo NO tiene código: si la referencia exigiera código, cargar sus pantallas
        # sería imposible. Es el caso que motivó el cambio.
        pa = revisar_hoja(
            "pantallas_aplicativo", "PantallasApp",
            ["Aplicativo", "Pantalla", "Sensible", "Orden", "Descripción"],
            [["Sistema de Créditos", "Aprobación de desembolsos", "Sí", 10, "Autoriza."]])
        verificar(
            "Las pantallas de un aplicativo se cargan con su nombre, lo único que tiene",
            pa["filas_validas"] == 1 and pa["puede_aplicarse"],
            "exigir código hacía imposible esta carga",
        )

        from app.modules.importacion.lector import MODELOS
        from app.modules.importacion.plantillas import PLANTILLAS as _P

        usados = {col.referencia[0] for pl in _P.values()
                  for col in pl.columnas if col.referencia}
        verificar(
            "Todo catálogo al que una plantilla se refiere está registrado en el lector",
            not (usados - set(MODELOS)),
            f"{len(usados)} catálogos referenciados" if not (usados - set(MODELOS))
            else f"sin registrar: {sorted(usados - set(MODELOS))}",
        )

        print("\n── Carga masiva de perfiles del sistema ────────────────────────────")

        from openpyxl import load_workbook as _abrir

        plantilla_perfiles = c.get("/api/importacion/plantilla/perfiles.xlsx", headers=auth)
        libro_p = _abrir(_io.BytesIO(plantilla_perfiles.content))
        hoja_p = libro_p["Perfiles"]
        cabecera_p = [hoja_p.cell(row=6, column=i).value
                      for i in range(1, hoja_p.max_column + 1)]
        verificar(
            "La plantilla de perfiles trae una columna por pantalla del sistema",
            # Una por pantalla, más el nombre y la descripción. La plantilla añade además su
            # columna de observaciones, así que se comprueba que estén TODAS las pantallas en
            # lugar de contar un total exacto que dependería de ese detalle.
            all(p["nombre"] in cabecera_p for p in security.PANTALLAS)
            and len(cabecera_p) >= len(security.PANTALLAS) + 2,
            f"{len(cabecera_p)} columnas, con las {len(security.PANTALLAS)} pantallas",
        )
        verificar(
            "Las columnas salen del registro de pantallas, no escritas a mano",
            all(p["nombre"] in cabecera_p for p in security.PANTALLAS),
            "así una pantalla nueva aparece en la plantilla sin que nadie la añada acá",
        )

        # Se limpia el ejemplo y se llenan tres perfiles: dos válidos y uno con el nivel mal
        # escrito, para comprobar que la revisión lo separa.
        for f in range(7, hoja_p.max_row + 1):
            for i in range(1, hoja_p.max_column + 1):
                hoja_p.cell(row=f, column=i).value = None

        def poner_perfil(fila, nombre, descripcion, niveles):
            hoja_p.cell(row=fila, column=1, value=nombre)
            hoja_p.cell(row=fila, column=2, value=descripcion)
            for indice, titulo in enumerate(cabecera_p, start=1):
                for prefijo, valor in niveles.items():
                    if titulo and titulo.lower().startswith(prefijo.lower()):
                        hoja_p.cell(row=fila, column=indice, value=valor)

        poner_perfil(7, "CISO cargado", "Oficial de seguridad", {
            "Riesgos": "Solo lectura", "Matriz de accesos": "Lectura y escritura"})
        poner_perfil(8, "Registrador cargado", "Reporta avances", {
            "Riesgos": "Solo lectura", "Planes": "Registro", "Indicadores": "Registro"})
        poner_perfil(9, "Perfil con nivel inventado", "x", {"Riesgos": "todo"})
        memoria_p = _io.BytesIO()
        libro_p.save(memoria_p)

        rev_p = c.post("/api/importacion/perfiles/revisar", headers=auth,
                       files={"archivo": ("p.xlsx", memoria_p.getvalue(), TIPO_XLSX)}).json()
        verificar(
            "Un nivel de acceso mal escrito se rechaza y las demás filas siguen",
            rev_p["filas_validas"] == 2 and rev_p["filas_con_error"] == 1,
            f"válidas {rev_p['filas_validas']} · con error {rev_p['filas_con_error']}",
        )

        # Sin la fila inválida, se aplica
        for i in range(1, hoja_p.max_column + 1):
            hoja_p.cell(row=9, column=i).value = None
        memoria_ok = _io.BytesIO()
        libro_p.save(memoria_ok)
        ap = c.post("/api/importacion/perfiles/aplicar", headers=auth,
                    files={"archivo": ("p.xlsx", memoria_ok.getvalue(), TIPO_XLSX)})
        verificar(
            "Los perfiles se crean con el alcance que declara la hoja",
            ap.status_code == 200,
            (ap.json().get("mensaje") or "")[:56],
        )

        creados = {
            r["nombre"]: r for r in c.get("/api/admin/roles", headers=auth).json()
        }
        registrador = creados.get("Registrador cargado", {})
        verificar(
            "Y el nivel «registro» se traduce a los permisos que añaden, no a los que modifican",
            "plan:avanzar" in (registrador.get("permisos") or [])
            and "plan:editar" not in (registrador.get("permisos") or []),
            f"registro: {registrador.get('alcance', {}).get('registro')}",
        )
        ciso = creados.get("CISO cargado", {})
        verificar(
            "Y «Lectura y escritura» concede la escritura de esa pantalla",
            "acceso:administrar" in (ciso.get("permisos") or []),
            f"escritura: {ciso.get('alcance', {}).get('escritura')}",
        )
        verificar(
            "Un perfil repetido se rechaza en lugar de sobrescribir el que existe",
            c.post("/api/importacion/perfiles/aplicar", headers=auth,
                   files={"archivo": ("p.xlsx", memoria_ok.getvalue(),
                                      TIPO_XLSX)}).status_code in (400, 409, 422),
            "la plantilla crea perfiles; cambiar uno existente se hace en Roles y accesos",
        )

        print("\n── Carga masiva del mapeo perfil × pantalla ────────────────────────")

        app_mapeo = c.post("/api/accesos/aplicativos", headers=auth,
                           json={"nombre": "Sistema de Precios"}).json()
        perfil_mapeo = c.post("/api/accesos/perfiles", headers=auth,
                              json={"nombre": "CISO de precios"}).json()
        cargo_mapeo = c.post("/api/accesos/cargos", headers=auth,
                             json={"nombre": "CISO de precios"}).json()
        c.put("/api/accesos/matriz", headers=auth, json={
            "cargo_id": cargo_mapeo["id"], "aplicativo_id": app_mapeo["id"],
            "perfil_id": perfil_mapeo["id"]})
        for nombre_p in ("CONSULTA DE PRECIOS", "PARAMETRIZACION DE TASAS",
                         "MANEJO DE IMPRESORAS"):
            c.post(f"/api/accesos/aplicativos/{app_mapeo['id']}/pantallas", headers=auth,
                   json={"nombre": nombre_p,
                         "sensible": nombre_p.startswith("PARAM")})

        libro_m = _abrir(_io.BytesIO(c.get(
            "/api/importacion/plantilla/accesos_perfil_pantalla.xlsx",
            headers=auth).content))
        hoja_m = libro_m["PerfilPantalla"]
        for f in range(7, hoja_m.max_row + 1):
            for i in range(1, hoja_m.max_column + 1):
                hoja_m.cell(row=f, column=i).value = None
        for indice, fila_m in enumerate([
            ("Sistema de Precios", "CISO de precios", "CONSULTA DE PRECIOS", "Lectura", "x"),
            ("Sistema de Precios", "CISO de precios", "PARAMETRIZACION DE TASAS",
             "Escritura", "Ajusta tasas"),
            ("Sistema de Precios", "CISO de precios", "PANTALLA INVENTADA", "Lectura", ""),
        ], start=7):
            for j, v in enumerate(fila_m, start=1):
                hoja_m.cell(row=indice, column=j, value=v)
        mem_m = _io.BytesIO()
        libro_m.save(mem_m)

        rev_m = c.post("/api/importacion/accesos_perfil_pantalla/revisar", headers=auth,
                       files={"archivo": ("m.xlsx", mem_m.getvalue(), TIPO_XLSX)}).json()
        verificar(
            "Una pantalla que no existe en ESE aplicativo se detecta al revisar, no al aplicar",
            rev_m["filas_validas"] == 2 and rev_m["filas_con_error"] == 1
            and rev_m["puede_aplicarse"] is False,
            "una revisión que da por válido lo que fallará es peor que un error",
        )
        aviso_m = next(
            (x for f in rev_m["detalle"] for x in (f.get("problemas") or [])), "")
        verificar(
            "Y el aviso lista las pantallas que sí existen, para ver el error de tecleo",
            "CONSULTA DE PRECIOS" in aviso_m,
            aviso_m[:74],
        )

        for i in range(1, hoja_m.max_column + 1):
            hoja_m.cell(row=9, column=i).value = None
        mem_ok = _io.BytesIO()
        libro_m.save(mem_ok)
        ap_m = c.post("/api/importacion/accesos_perfil_pantalla/aplicar", headers=auth,
                      files={"archivo": ("m.xlsx", mem_ok.getvalue(), TIPO_XLSX)})
        mapeo = c.get(f"/api/accesos/aplicativos/{app_mapeo['id']}/mapeo",
                      headers=auth).json()
        fila_perfil = next(f for f in mapeo["filas"]
                           if f["perfil"] == "CISO de precios")
        niveles = {
            p["nombre"]: x["nivel"]
            for x, p in zip(fila_perfil["accesos"], mapeo["pantallas"])
        }
        verificar(
            "El mapeo queda cargado con el nivel de cada fila",
            ap_m.status_code == 200
            and niveles.get("CONSULTA DE PRECIOS") == "lectura"
            and niveles.get("PARAMETRIZACION DE TASAS") == "escritura"
            and niveles.get("MANEJO DE IMPRESORAS") is None,
            "los cruces que no aparecen en la hoja quedan sin acceso",
        )

        # Volver a cargar con «Sin acceso» retira lo concedido: es la forma de corregir.
        hoja_m.cell(row=7, column=4, value="Sin acceso")
        for i in range(1, hoja_m.max_column + 1):
            hoja_m.cell(row=8, column=i).value = None
        mem_quitar = _io.BytesIO()
        libro_m.save(mem_quitar)
        c.post("/api/importacion/accesos_perfil_pantalla/aplicar", headers=auth,
               files={"archivo": ("m.xlsx", mem_quitar.getvalue(), TIPO_XLSX)})
        mapeo2 = c.get(f"/api/accesos/aplicativos/{app_mapeo['id']}/mapeo",
                       headers=auth).json()
        fila2 = next(f for f in mapeo2["filas"] if f["perfil"] == "CISO de precios")
        niveles2 = {
            p["nombre"]: x["nivel"]
            for x, p in zip(fila2["accesos"], mapeo2["pantallas"])
        }
        verificar(
            "Y con «Sin acceso» se retira lo concedido, que es cómo se corrige una carga",
            niveles2.get("CONSULTA DE PRECIOS") is None
            and niveles2.get("PARAMETRIZACION DE TASAS") == "escritura",
            "lo que no aparece en la hoja nueva no se toca",
        )

        print("\n── Permisos y constancia ────────────────────────────────────────────")

        roles = {x["nombre"]: x["id"] for x in c.get("/api/admin/roles", headers=auth).json()}
        CLAVE = "Trebol#Marino47x"
        creado = c.post("/api/admin/usuarios", headers=auth, json={
            "usuario": "consulta.import", "nombre": "Usuario de consulta",
            "clave": CLAVE, "roles": [roles["Consulta"]], "debe_cambiar_clave": False,
        })
        if creado.status_code == 201:
            token = c.post("/api/auth/ingresar",
                           json={"usuario": "consulta.import", "clave": CLAVE}).json()
            lector_auth = {"Authorization": f"Bearer {token['token']}"}
            r = c.get("/api/importacion/plantilla/riesgos.xlsx", headers=lector_auth)
            verificar("Un perfil de consulta puede descargar la plantilla",
                      r.status_code == 200)
            archivo = armar("Areas", ["Código", "Nombre", "Línea de defensa"],
                            [["XXX", "Área que no debería crearse", 1]])
            r = c.post("/api/importacion/areas/aplicar", headers=lector_auth,
                       files={"archivo": ("x.xlsx", io.BytesIO(archivo), EXCEL)})
            verificar("Pero no puede aplicar una carga", r.status_code == 403)
        else:
            verificar("Un perfil de consulta puede descargar la plantilla", False)
            verificar("Pero no puede aplicar una carga", False)

        asientos = c.get("/api/auditoria", headers=auth,
                         params={"accion": "importar"}).json()["filas"]
        verificar(
            "Cada carga queda asentada con lo que creó",
            len(asientos) >= 6
            and all("se crearon" in a["descripcion"] for a in asientos),
            asientos[0]["descripcion"][:76] + "…",
        )

        actividad = c.get("/api/actividad", headers=auth,
                          params={"operacion": "Import", "limite": 200}).json()["filas"]
        cargas = [x for x in actividad
                  if x["naturaleza"] == "escritura" and x["estado_http"] < 400]
        rechazadas = [x for x in actividad if x["estado_http"] >= 400]
        verificar(
            "Y el registro de actividad la anota como operación de escritura",
            len(cargas) >= 6 and all("import" in x["operacion"].lower() for x in cargas),
            f"{len(cargas)} cargas completadas",
        )
        verificar(
            "Un intento rechazado no queda nombrado como si hubiera cargado algo",
            len(rechazadas) >= 1
            and all(x["operacion"].lower().startswith(("intento rechazado", "acceso denegado"))
                    for x in rechazadas),
            rechazadas[0]["operacion"] if rechazadas else "",
        )
        descargas = c.get("/api/actividad", headers=auth,
                          params={"operacion": "plantilla", "limite": 200}).json()["filas"]
        verificar(
            "Y distingue la descarga de una plantilla de la carga de datos",
            any(x["naturaleza"] == "descarga" for x in descargas),
            f"{len(descargas)} descargas de plantilla",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de importación pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
