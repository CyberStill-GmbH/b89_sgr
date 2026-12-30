"""
Reporte gerencial en Word.

Genera un documento con **texto explicativo** y no solo cuadros, para que el área de riesgos
lo tome como borrador, lo ajuste y lo lleve al Comité. Esa es la diferencia con la
exportación a Excel: el Excel entrega los datos, este documento entrega la lectura.

Se arma por secciones, así que sirve tanto para un reporte de un solo tema —indicadores,
controles, planes— como para uno general con todo, o cualquier combinación. El periodo acota
lo que ocurrió dentro de él: eventos de pérdida, mediciones, avances y revisiones. Lo que es
estado a una fecha —la matriz vigente, el inventario de controles— se reporta al cierre del
periodo, porque un riesgo no «ocurre» dentro de un mes.

El texto se redacta a partir de las cifras reales, no de plantillas con huecos: si no hay
planes vencidos, el párrafo lo dice; si un indicador se deterioró tres periodos seguidos, lo
señala con sus valores. Un texto que se escribe igual haya o no hallazgos no sirve de nada.
"""
from __future__ import annotations

import io
from datetime import date

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import fechas, metodologia
from app.core.config import settings
from app.domain.models import (
    AvancePlan, Control, EventoRiesgo, Kri, MedicionKri, PlanAccion, Proyecto, Riesgo,
    Seguimiento, Tarea,
)
from app.modules.catalogos import service as cfg
from app.modules.kri import service as kri_svc

# ─────────────────────────────────────────────────────────────────────────────
# Identidad visual — colores corporativos de la entidad
# ─────────────────────────────────────────────────────────────────────────────

TINTA = RGBColor(0x0B, 0x0B, 0x0D)
ACENTO = "FF5999"
GRIS = "F7F7F8"
GRAFITO = RGBColor(0x63, 0x63, 0x6C)

# Satoshi es la familia de B89 (manual pág. 09) y el documento la pide por nombre. NO viene
# con Windows ni con macOS: si el equipo que abre el reporte no la tiene instalada, Word
# sustituye por otra. Instalarla en los equipos que generan y reciben estos documentos es
# parte del despliegue; ver FUENTES.md.
TIPOGRAFIA = "Satoshi"

# Tintes del manual (pág. 07) para el relleno de cada nivel del semáforo.
TONO_CRITICIDAD = {
    "Bajo": "CFFBF3", "Moderado": "FFF2CF", "Alto": "FFE4E9", "Muy alto": "FFD4DC",
}

SECCIONES = {
    "resumen": "Resumen ejecutivo",
    "perfil": "Perfil de riesgo",
    "riesgos": "Matriz de riesgos",
    "controles": "Ambiente de control",
    "planes": "Planes de acción",
    "proyectos": "Cartera de proyectos",
    "eventos": "Eventos de pérdida",
    "indicadores": "Indicadores clave de riesgo",
    "apetito": "Apetito de pérdida",
    "seguimiento": "Seguimiento y revisiones",
    "metodologia": "Metodología aplicada",
}


# ─────────────────────────────────────────────────────────────────────────────
# Piezas del documento
# ─────────────────────────────────────────────────────────────────────────────


def _preparar(documento: Document) -> None:
    """Márgenes, tipografía base y estilos de encabezado."""
    for seccion in documento.sections:
        seccion.top_margin = Cm(2.2)
        seccion.bottom_margin = Cm(2.2)
        seccion.left_margin = Cm(2.4)
        seccion.right_margin = Cm(2.4)

    normal = documento.styles["Normal"]
    normal.font.name = TIPOGRAFIA
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = TINTA
    normal.paragraph_format.space_after = Pt(8)
    normal.paragraph_format.line_spacing = 1.15

    for nivel, tamano in ((1, 16), (2, 13), (3, 11.5)):
        estilo = documento.styles[f"Heading {nivel}"]
        estilo.font.name = TIPOGRAFIA
        estilo.font.size = Pt(tamano)
        estilo.font.bold = True
        estilo.font.color.rgb = TINTA
        estilo.paragraph_format.space_before = Pt(16 if nivel == 1 else 12)
        estilo.paragraph_format.space_after = Pt(6)


def _sombrear(celda, color: str) -> None:
    relleno = OxmlElement("w:shd")
    relleno.set(qn("w:val"), "clear")
    relleno.set(qn("w:fill"), color)
    celda._tc.get_or_add_tcPr().append(relleno)


def _filete(parrafo, color: str = "FF5999", grosor: int = 12) -> None:
    """Línea inferior de un párrafo, para el filete amarillo del membrete."""
    bordes = OxmlElement("w:pBdr")
    linea = OxmlElement("w:bottom")
    linea.set(qn("w:val"), "single")
    linea.set(qn("w:sz"), str(grosor))
    linea.set(qn("w:space"), "4")
    linea.set(qn("w:color"), color)
    bordes.append(linea)
    parrafo._p.get_or_add_pPr().append(bordes)


def _parrafo(documento: Document, texto: str, *, cursiva=False, gris=False,
             tamano: float | None = None):
    p = documento.add_paragraph()
    corrida = p.add_run(texto)
    corrida.italic = cursiva
    if gris:
        corrida.font.color.rgb = GRAFITO
    if tamano:
        corrida.font.size = Pt(tamano)
    return p


def _viñetas(documento: Document, puntos: list[str]) -> None:
    for punto in puntos:
        documento.add_paragraph(punto, style="List Bullet")


def _cuadro(documento: Document, cabeceras: list[str], filas: list[list],
            anchos: list[float] | None = None, tono_por_fila=None) -> None:
    """
    Cuadro con cabecera negra y filas alternadas.

    Los anchos se fijan por columna: sin eso, Word reparte a su criterio y una columna de
    códigos queda igual de ancha que una de descripciones.
    """
    if not filas:
        _parrafo(documento, "Sin registros en este apartado.", cursiva=True, gris=True)
        return

    tabla = documento.add_table(rows=1, cols=len(cabeceras))
    tabla.style = "Table Grid"
    tabla.alignment = WD_TABLE_ALIGNMENT.CENTER
    tabla.autofit = False

    disponible = 16.2   # cm útiles con los márgenes definidos
    if anchos:
        total = sum(anchos)
        anchos_cm = [Cm(disponible * a / total) for a in anchos]
    else:
        anchos_cm = [Cm(disponible / len(cabeceras))] * len(cabeceras)

    for indice, texto in enumerate(cabeceras):
        celda = tabla.rows[0].cells[indice]
        celda.text = ""
        corrida = celda.paragraphs[0].add_run(texto)
        corrida.bold = True
        corrida.font.size = Pt(8.5)
        corrida.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        corrida.font.name = TIPOGRAFIA
        _sombrear(celda, "0B0B0D")
        celda.width = anchos_cm[indice]

    for numero, fila in enumerate(filas):
        celdas = tabla.add_row().cells
        for indice, valor in enumerate(fila):
            celda = celdas[indice]
            celda.text = ""
            corrida = celda.paragraphs[0].add_run("" if valor is None else str(valor))
            corrida.font.size = Pt(8.5)
            corrida.font.name = TIPOGRAFIA
            celda.width = anchos_cm[indice]
        tono = tono_por_fila(fila) if tono_por_fila else None
        if tono:
            _sombrear(celdas[0], tono)
        elif numero % 2 == 1:
            for celda in celdas:
                _sombrear(celda, "FBFAF8")


def _soles(valor) -> str:
    if valor is None:
        return "—"
    return f"S/ {valor:,.2f}"


def _pct(valor, decimales=1) -> str:
    return "—" if valor is None else f"{valor:.{decimales}f} %"


def _num(valor) -> str:
    if valor is None:
        return "—"
    return f"{valor:,.2f}".rstrip("0").rstrip(".") if isinstance(valor, float) else f"{valor:,}"


def _fecha(valor) -> str:
    return "—" if not valor else valor.strftime("%d/%m/%Y")


def _fecha_hora(valor) -> str:
    """Instante en la hora de la entidad. Las marcas de la base son UTC."""
    return fechas.texto_local(valor)


def _plural(cantidad: int, singular: str, plural: str | None = None) -> str:
    return singular if cantidad == 1 else (plural or singular + "s")


def _verbo(cantidad: int, singular: str, plural: str) -> str:
    """
    Concordancia del verbo con la cantidad.

    Sin esto el documento escribe «quedan 1 riesgo», que en un texto que va al Comité
    delata de inmediato que lo generó una máquina sin cuidado.
    """
    return singular if cantidad == 1 else plural


# ─────────────────────────────────────────────────────────────────────────────
# Portada y cierre
# ─────────────────────────────────────────────────────────────────────────────


def _portada(documento: Document, db: Session, titulo: str, desde: date, hasta: date,
             secciones: list[str], autor: str) -> None:
    entidad = cfg.leer(db, "entidad", settings.ENTIDAD)

    membrete = documento.add_paragraph()
    corrida = membrete.add_run(entidad.upper())
    corrida.bold = True
    corrida.font.size = Pt(22)
    corrida.font.color.rgb = TINTA
    _filete(membrete)

    _parrafo(documento, "Sistema de Gestión de Riesgos", gris=True, tamano=11)

    encabezado = documento.add_paragraph()
    encabezado.paragraph_format.space_before = Pt(30)
    corrida = encabezado.add_run(titulo)
    corrida.bold = True
    corrida.font.size = Pt(19)

    _parrafo(documento,
             f"Periodo reportado: del {_fecha(desde)} al {_fecha(hasta)}",
             tamano=11)

    documento.add_paragraph()
    _cuadro(
        documento,
        ["Dato", "Detalle"],
        [
            ["Emitido", fechas.ahora_local().strftime("%d/%m/%Y %H:%M")],
            ["Elaborado por", autor],
            ["Metodología", cfg.leer(db, "metodologia",
                                     metodologia.resumen()["metodologia"])],
            ["Contenido", ", ".join(SECCIONES[s] for s in secciones if s in SECCIONES)],
        ],
        anchos=[1, 3.2],
    )

    _parrafo(
        documento,
        "Este documento lo genera el sistema a partir de la información registrada al "
        "momento de su emisión. El texto es una lectura preliminar de las cifras, pensada "
        "para que el área de riesgos la revise, la complete con el contexto que el sistema "
        "no conoce y le dé la forma definitiva antes de presentarla.",
        cursiva=True, gris=True, tamano=9,
    )

    documento.add_page_break()


def _cierre(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Constancia de emisión", level=2)
    calibracion = cfg.calibracion(db)
    _parrafo(
        documento,
        "Las criticidades y valoraciones de este reporte se obtuvieron con la calibración "
        f"metodológica vigente al momento de emitirlo: escala «{calibracion['escala_criticidad']}» "
        f"(score máximo {_num(calibracion['score_maximo'])}), umbrales "
        f"{_num(calibracion['umbrales']['moderado'])} / {_num(calibracion['umbrales']['alto'])} / "
        f"{_num(calibracion['umbrales']['muy_alto'])}, agregación de controles "
        f"«{calibracion['agregacion_controles']}» y factor de mitigación "
        f"{_num(calibracion['factor_mitigacion'])}. "
        "Cambiar cualquiera de esos parámetros altera la clasificación de toda la matriz, así "
        "que un reporte emitido con otra calibración no es comparable con este sin advertirlo.",
        tamano=9, gris=True,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Secciones
# ─────────────────────────────────────────────────────────────────────────────


def _riesgos_vigentes(db: Session) -> list[Riesgo]:
    return list(db.execute(
        select(Riesgo).where(Riesgo.activo == True, Riesgo.estado != "Cerrado")
        .order_by(Riesgo.codigo)
    ).scalars().unique().all())


def _seccion_perfil(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Perfil de riesgo", level=1)
    riesgos = _riesgos_vigentes(db)

    if not riesgos:
        _parrafo(documento,
                 "La matriz no tiene riesgos vigentes registrados, así que no hay perfil que "
                 "reportar. Es el primer paso antes de cualquier análisis.")
        return

    por_criticidad: dict[str, int] = {}
    por_valoracion: dict[str, int] = {}
    for r in riesgos:
        clave = r.criticidad_residual or "Sin evaluar"
        por_criticidad[clave] = por_criticidad.get(clave, 0) + 1
        v = r.valoracion or "Sin valorar"
        por_valoracion[v] = por_valoracion.get(v, 0) + 1

    inaceptables = por_valoracion.get("Inaceptable", 0)
    sin_evaluar = por_criticidad.get("Sin evaluar", 0)
    severos = por_criticidad.get("Alto", 0) + por_criticidad.get("Muy alto", 0)

    # ── El texto se construye a partir de las cifras, no al revés ──
    frases = [
        f"La matriz registra {len(riesgos)} "
        f"{_plural(len(riesgos), 'riesgo vigente', 'riesgos vigentes')}."
    ]
    if severos:
        frases.append(
            f"De ellos, {severos} {_plural(severos, 'permanece', 'permanecen')} en criticidad "
            f"residual alta o muy alta, es decir después de considerar los controles vigentes."
        )
    else:
        frases.append(
            "Ninguno permanece en criticidad residual alta o muy alta después de considerar "
            "los controles vigentes."
        )
    if inaceptables:
        frases.append(
            f"{inaceptables} {_plural(inaceptables, 'supera', 'superan')} la tolerancia "
            "aprobada, lo que exige decisión del Comité: aceptar formalmente la exposición, "
            "reforzar los controles o dejar de realizar la actividad que la origina."
        )
    else:
        frases.append("Ninguno supera la tolerancia aprobada.")
    if sin_evaluar:
        frases.append(
            f"{_verbo(sin_evaluar, 'Queda', 'Quedan')} {sin_evaluar} "
            f"{_plural(sin_evaluar, 'riesgo', 'riesgos')} cuyo residual no se puede calcular "
            "porque sus controles no tienen evaluación completa; hasta que la tengan, su "
            f"exposición real se desconoce y el perfil está incompleto."
        )
    _parrafo(documento, " ".join(frases))

    documento.add_heading("Distribución por criticidad residual", level=2)
    orden = ["Muy alto", "Alto", "Moderado", "Bajo", "Sin evaluar"]
    _cuadro(
        documento,
        ["Criticidad residual", "Riesgos", "Participación"],
        [[nivel, por_criticidad[nivel],
          _pct(por_criticidad[nivel] / len(riesgos) * 100)]
         for nivel in orden if nivel in por_criticidad],
        anchos=[2, 1, 1],
        tono_por_fila=lambda f: TONO_CRITICIDAD.get(f[0]),
    )

    documento.add_heading("Valoración frente al apetito", level=2)
    ap, tol = cfg.apetito_tolerancia(db)
    _parrafo(
        documento,
        f"La valoración compara el score residual de cada riesgo con el apetito ({_num(ap)}) y "
        f"la tolerancia ({_num(tol)}) definidos por la entidad. Por debajo del apetito el riesgo "
        "se asume sin acción adicional; entre el apetito y la tolerancia queda sujeto a "
        "monitoreo; por encima de la tolerancia es inaceptable y requiere tratamiento.",
    )
    _cuadro(
        documento,
        ["Valoración", "Riesgos"],
        [[v, c] for v, c in sorted(por_valoracion.items(),
                                   key=lambda x: -x[1])],
        anchos=[2, 1],
    )

    # Exposición económica, solo si hay riesgos que la tengan
    exp_inh = sum(r.exposicion_inherente or 0 for r in riesgos)
    exp_res = sum(r.exposicion_residual or 0 for r in riesgos)
    if exp_inh:
        documento.add_heading("Exposición económica", level=2)
        reduccion = exp_inh - exp_res
        _parrafo(
            documento,
            f"La exposición inherente del portafolio asciende a {_soles(exp_inh)} y la residual "
            f"a {_soles(exp_res)}, de modo que el ambiente de control evita "
            f"{_soles(reduccion)} de exposición esperada, un "
            f"{_pct(reduccion / exp_inh * 100)} del total. "
            "La cifra corresponde solo a los riesgos operacionales y de continuidad: los de "
            "seguridad de la información se valoran por el daño al activo afectado y no en "
            "términos monetarios.",
        )


def _seccion_riesgos(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Matriz de riesgos", level=1)
    riesgos = _riesgos_vigentes(db)
    if not riesgos:
        _parrafo(documento, "No hay riesgos vigentes registrados.")
        return

    severos = [r for r in riesgos
               if (r.criticidad_residual or "") in ("Alto", "Muy alto")]
    _parrafo(
        documento,
        f"Se listan los {len(riesgos)} riesgos vigentes con su valoración inherente, la solidez "
        f"del conjunto de controles que los mitiga y el residual resultante. "
        + (f"Los {len(severos)} de criticidad alta o muy alta aparecen sombreados y son los que "
           "concentran la atención del período."
           if severos else "Ninguno queda en criticidad alta o muy alta.")
    )

    _cuadro(
        documento,
        ["Código", "Riesgo", "Tipo", "P", "I", "Inherente", "Solidez", "Residual",
         "Criticidad", "Valoración"],
        [[r.codigo, r.nombre[:78], r.tipo, r.nivel_probabilidad, r.nivel_impacto,
          _num(r.score_inherente),
          _pct(r.solidez_controles) if r.solidez_controles is not None else "—",
          _num(r.score_residual) if r.score_residual is not None else "—",
          r.criticidad_residual or "Sin evaluar", r.valoracion or "Sin valorar"]
         for r in riesgos],
        anchos=[1.1, 4.2, 0.7, 0.5, 0.5, 1.1, 1, 1.1, 1.4, 1.5],
        tono_por_fila=lambda f: TONO_CRITICIDAD.get(f[8]),
    )

    if severos:
        documento.add_heading("Riesgos que concentran la atención", level=2)
        for r in severos[:8]:
            p = documento.add_paragraph()
            p.add_run(f"{r.codigo} — {r.nombre}. ").bold = True
            partes = [
                f"Criticidad residual {(r.criticidad_residual or '').lower()} "
                f"(score {_num(r.score_residual)})"
            ]
            if r.causa:
                partes.append(f"Su causa registrada es: {r.causa.rstrip('.').lower()}")
            if r.solidez_controles is None:
                partes.append(
                    "No tiene controles con evaluación completa, así que este residual no "
                    "refleja mitigación alguna"
                )
            else:
                partes.append(
                    f"el conjunto de controles alcanza una solidez de "
                    f"{_pct(r.solidez_controles)} ({r.efectividad or 'sin clasificar'})"
                )
            abiertos = [x for x in r.planes
                        if x.estado not in ("Cerrado", "Cancelado")]
            partes.append(
                f"tiene {len(abiertos)} {_plural(len(abiertos), 'plan', 'planes')} de acción "
                "en curso" if abiertos else
                "no tiene ningún plan de acción abierto, lo que conviene revisar dado su nivel"
            )
            p.add_run(". ".join(partes) + ".")


def _seccion_controles(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Ambiente de control", level=1)
    controles = list(db.execute(
        select(Control).where(Control.activo == True).order_by(Control.codigo)
    ).scalars().unique().all())

    if not controles:
        _parrafo(documento,
                 "No hay controles registrados. Sin controles evaluados no es posible calcular "
                 "el riesgo residual de ningún riesgo, así que la matriz solo muestra "
                 "exposición inherente.")
        return

    evaluados = [c for c in controles if c.solidez is not None]
    sin_evaluar = len(controles) - len(evaluados)
    por_efectividad: dict[str, int] = {}
    for c in evaluados:
        por_efectividad[c.efectividad or "—"] = por_efectividad.get(c.efectividad or "—", 0) + 1
    debiles = [c for c in evaluados if c.efectividad == "Débil"]
    vencidos = [c for c in controles
                if c.fecha_proxima_evaluacion and c.fecha_proxima_evaluacion < hasta]

    frases = [
        f"El inventario registra {len(controles)} "
        f"{_plural(len(controles), 'control', 'controles')} vigentes, de los cuales "
        f"{len(evaluados)} cuentan con la evaluación completa de sus nueve variables."
    ]
    if sin_evaluar:
        frases.append(
            f"Los {sin_evaluar} restantes no tienen evaluación completa y por lo tanto no "
            "reducen el riesgo residual de ningún riesgo: figuran en el inventario pero no "
            "cuentan para el cálculo."
        )
    if debiles:
        frases.append(
            f"{len(debiles)} {_plural(len(debiles), 'control resultó', 'controles resultaron')} "
            "de efectividad débil, es decir con solidez igual o menor al 50 %, lo que en "
            "términos prácticos significa que aportan poco a la mitigación y conviene "
            "rediseñarlos antes que reforzar su ejecución."
        )
    if vencidos:
        frases.append(
            f"{len(vencidos)} {_plural(len(vencidos), 'control tiene', 'controles tienen')} la "
            "reevaluación atrasada al cierre del periodo, de modo que su calificación actual "
            "descansa en evidencia antigua."
        )
    _parrafo(documento, " ".join(frases))

    documento.add_heading("Distribución por efectividad", level=2)
    _parrafo(
        documento,
        "La solidez de un control es el promedio de su nivel de diseño —seis variables— y su "
        "nivel de ejecución —tres variables—. Se clasifica como fuerte por encima del 95 %, "
        "moderada por encima del 50 % y débil hasta el 50 %.",
    )
    _cuadro(
        documento,
        ["Efectividad", "Controles"],
        [[k, v] for k, v in sorted(por_efectividad.items(), key=lambda x: -x[1])]
        + ([["Sin evaluar", sin_evaluar]] if sin_evaluar else []),
        anchos=[2, 1],
    )

    documento.add_heading("Diseño frente a ejecución", level=2)
    mal_ejecutados = [c for c in evaluados
                      if (c.nivel_diseno or 0) >= 75 and (c.nivel_ejecucion or 0) < 60]
    mal_disenados = [c for c in evaluados
                     if (c.nivel_diseno or 0) < 60 and (c.nivel_ejecucion or 0) >= 75]
    _parrafo(
        documento,
        "Separar el diseño de la ejecución permite distinguir dos problemas que exigen "
        "respuestas opuestas. Un control bien diseñado que no se ejecuta como corresponde es un "
        "problema de disciplina operativa: el control sirve y hay que hacerlo cumplir. Uno mal "
        "diseñado que se ejecuta con esmero es esfuerzo desperdiciado: hay que rediseñarlo, "
        "porque insistir en ejecutarlo mejor no lo va a hacer efectivo.",
    )
    if mal_ejecutados:
        _parrafo(documento,
                 f"En el periodo "
                 f"{_verbo(len(mal_ejecutados), 'se identificó', 'se identificaron')} "
                 f"{len(mal_ejecutados)} "
                 f"{_plural(len(mal_ejecutados), 'control bien diseñado', 'controles bien diseñados')} "
                 "con ejecución deficiente: "
                 + ", ".join(c.codigo for c in mal_ejecutados[:10]) + ".")
    if mal_disenados:
        _parrafo(documento,
                 f"Y {len(mal_disenados)} con el problema inverso, ejecución cuidada sobre un "
                 "diseño insuficiente: "
                 + ", ".join(c.codigo for c in mal_disenados[:10]) + ".")
    if not mal_ejecutados and not mal_disenados:
        _parrafo(documento,
                 "No se identificaron controles con desequilibrio marcado entre diseño y "
                 "ejecución.")

    documento.add_heading("Inventario de controles", level=2)
    _cuadro(
        documento,
        ["Código", "Control", "Tipo", "Diseño", "Ejecución", "Solidez", "Efectividad",
         "Última evaluación"],
        [[c.codigo, c.nombre[:60], c.tipo, _num(c.nivel_diseno), _num(c.nivel_ejecucion),
          _num(c.solidez), c.efectividad or "Sin evaluar",
          _fecha(c.fecha_ultima_evaluacion)]
         for c in controles],
        anchos=[1.3, 4, 1, 0.9, 1, 0.9, 1.3, 1.4],
    )


def _seccion_planes(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Planes de acción", level=1)
    planes = list(db.execute(select(PlanAccion).order_by(PlanAccion.codigo))
                  .scalars().unique().all())
    if not planes:
        _parrafo(documento,
                 "No hay planes de acción registrados. Si la matriz tiene riesgos por encima de "
                 "la tolerancia, la ausencia de planes es en sí misma un hallazgo.")
        return

    abiertos = [p for p in planes if p.estado not in ("Cerrado", "Cancelado")]
    vencidos = [p for p in abiertos if p.fecha_compromiso < hasta]
    cerrados_periodo = [p for p in planes
                        if p.fecha_cierre_real and desde <= p.fecha_cierre_real <= hasta]
    reprogramados = [p for p in planes if p.replanteos > 0]
    avances_periodo = list(db.execute(
        select(AvancePlan).where(AvancePlan.fecha >= desde, AvancePlan.fecha <= hasta)
    ).scalars().all())

    frases = [
        f"Al cierre del periodo hay {len(abiertos)} "
        f"{_plural(len(abiertos), 'plan', 'planes')} de acción en curso, y durante el periodo "
        f"{_verbo(len(avances_periodo), 'se registró', 'se registraron')} "
        f"{len(avances_periodo)} "
        f"{_plural(len(avances_periodo), 'reporte', 'reportes')} de avance."
    ]
    if cerrados_periodo:
        frases.append(
            f"Se cerraron {len(cerrados_periodo)} "
            f"{_plural(len(cerrados_periodo), 'plan', 'planes')} con validación del resultado."
        )
    if vencidos:
        atraso_medio = sum((hasta - p.fecha_compromiso).days for p in vencidos) / len(vencidos)
        frases.append(
            f"{len(vencidos)} {_plural(len(vencidos), 'plan', 'planes')} "
            f"{_verbo(len(vencidos), 'superó', 'superaron')} su fecha de compromiso sin cerrarse, con un atraso promedio de {atraso_medio:.0f} días. "
            "El incumplimiento de plazos es el indicador más directo de que el tratamiento del "
            "riesgo no está funcionando, con independencia de lo que muestre la matriz."
        )
    else:
        frases.append("Ningún plan superó su fecha de compromiso sin cerrarse.")
    if reprogramados:
        frases.append(
            f"{len(reprogramados)} {_plural(len(reprogramados), 'plan ha', 'planes han')} sido "
            "reprogramado al menos una vez; la reprogramación reiterada suele indicar que el "
            "plazo original no era realista o que el responsable no cuenta con los recursos "
            "comprometidos."
        )
    _parrafo(documento, " ".join(frases))

    if abiertos:
        avance_medio = sum(p.avance for p in abiertos) / len(abiertos)
        documento.add_heading("Planes en curso", level=2)
        _parrafo(documento,
                 f"El avance promedio de los planes abiertos es de {_pct(avance_medio, 0)}.")
        _cuadro(
            documento,
            ["Código", "Acción", "Responsable", "Compromiso", "Avance", "Estado", "Reprog."],
            [[p.codigo, p.accion[:70], p.responsable or "—", _fecha(p.fecha_compromiso),
              _pct(p.avance, 0), p.estado, p.replanteos]
             for p in sorted(abiertos, key=lambda x: x.fecha_compromiso)],
            anchos=[1, 4.6, 1.8, 1.2, 0.9, 1.2, 0.8],
        )

    if vencidos:
        documento.add_heading("Planes vencidos", level=2)
        for p in sorted(vencidos, key=lambda x: x.fecha_compromiso)[:10]:
            parrafo = documento.add_paragraph()
            parrafo.add_run(f"{p.codigo}. ").bold = True
            parrafo.add_run(
                f"{p.accion} Comprometido para el {_fecha(p.fecha_compromiso)}, "
                f"con {_pct(p.avance, 0)} de avance y {(hasta - p.fecha_compromiso).days} días "
                f"de atraso. Responsable: {p.responsable or 'sin asignar'}."
            )

    if cerrados_periodo:
        documento.add_heading("Planes cerrados en el periodo", level=2)
        _cuadro(
            documento,
            ["Código", "Acción", "Cierre", "Validado por", "Conclusión"],
            [[p.codigo, p.accion[:50], _fecha(p.fecha_cierre_real),
              p.validado_por or "—", (p.conclusion or "—")[:70]]
             for p in cerrados_periodo],
            anchos=[1, 3, 1.1, 1.6, 3.3],
        )


def _seccion_proyectos(documento: Document, db: Session, desde: date, hasta: date) -> None:
    """
    La cartera de iniciativas bajo las que se ejecutan los planes.

    Sin esta sección el Comité ve planes sueltos y no sabe a qué iniciativa pertenecen, que es
    justo lo que hace imposible responder «¿cómo va el despliegue de MFA?» sin abrir el sistema.

    Las DOS cifras de avance van siempre juntas. Un proyecto puede figurar al 80 % porque se
    completaron ocho tareas internas mientras su único compromiso formal sigue en 20 %, y
    presentar sólo el promedio escondería exactamente lo que hay que explicar.
    """
    documento.add_heading("Cartera de proyectos", level=1)
    proyectos = list(db.execute(select(Proyecto).order_by(Proyecto.codigo))
                     .scalars().unique().all())
    if not proyectos:
        _parrafo(documento,
                 "No hay proyectos registrados. Los planes de acción, si los hay, se ejecutan "
                 "sueltos: no están agrupados bajo ninguna iniciativa.")
        return

    vivos = [y for y in proyectos if y.estado not in ("Cerrado", "Cancelado")]
    vencidos = [y for y in vivos if y.vencido]
    cerrados_periodo = [y for y in proyectos
                        if y.fecha_cierre_real and desde <= y.fecha_cierre_real <= hasta]
    reabiertos = [y for y in proyectos if y.reaperturas]
    sin_riesgos = [y for y in vivos if not y.riesgos]

    frases = [
        f"Al cierre del periodo hay {len(vivos)} "
        f"{_plural(len(vivos), 'proyecto', 'proyectos')} en curso, que "
        f"{_verbo(len(vivos), 'agrupa', 'agrupan')} "
        f"{sum(len(y.planes) for y in vivos)} "
        f"{_plural(sum(len(y.planes) for y in vivos), 'plan', 'planes')} de acción."
    ]
    if vencidos:
        frases.append(
            f"{len(vencidos)} {_verbo(len(vencidos), 'superó', 'superaron')} su fecha de fin "
            f"prevista sin cerrarse ni cancelarse: "
            + ", ".join(y.codigo for y in vencidos[:6])
            + ("…" if len(vencidos) > 6 else "") + "."
        )
    if cerrados_periodo:
        frases.append(
            f"Durante el periodo {_verbo(len(cerrados_periodo), 'se cerró', 'se cerraron')} "
            f"{len(cerrados_periodo)} {_plural(len(cerrados_periodo), 'proyecto', 'proyectos')}."
        )
    if reabiertos:
        # Es la señal que no se ve en ninguna otra parte del reporte.
        frases.append(
            f"{len(reabiertos)} {_verbo(len(reabiertos), 'ha', 'han')} sido reabierto tras "
            f"haberse dado por cerrado. Un proyecto que se cierra y se reabre varias veces no "
            f"llegó a cerrarse, y el motivo de cada reapertura está en la pista de auditoría."
        )
    if sin_riesgos:
        frases.append(
            f"{len(sin_riesgos)} {_plural(len(sin_riesgos), 'proyecto', 'proyectos')} en curso "
            f"no {_verbo(len(sin_riesgos), 'declara', 'declaran')} qué riesgos trata, así que "
            f"no se puede responder qué quedaría sin tratar si se cancelara."
        )
    _parrafo(documento, " ".join(frases))

    _cuadro(
        documento,
        ["Código", "Proyecto", "Estado", "Fin previsto", "Avance general",
         "Compromisos", "Planes", "Tareas"],
        [
            [
                y.codigo,
                y.nombre[:60],
                y.estado,
                _fecha(y.fecha_fin_prevista),
                _pct(y.avance, 0),
                _pct(y.avance_compromisos, 0) if y.avance_compromisos is not None else "—",
                f"{len(y.planes)}" + (f" ({y.planes_vencidos} venc.)" if y.planes_vencidos else ""),
                "%d de %d" % y.tareas_hechas,
            ]
            for y in proyectos
        ],
        anchos=[1.2, 4.2, 1.6, 1.4, 1.3, 1.3, 1.2, 1.2],
    )

    _parrafo(
        documento,
        "El «avance general» incluye las tareas internas de cada proyecto; el de "
        "«compromisos» sólo los planes de acción, que es lo que la entidad comprometió ante "
        "este Comité. Cuando las dos cifras se separan mucho, el trabajo avanza pero el "
        "compromiso formal no.",
        cursiva=True, gris=True, tamano=9,
    )

    # ── Las tareas, sólo cuando aportan ─────────────────────────────────────
    tareas = list(db.execute(select(Tarea)).scalars().unique().all())
    vivas = [t for t in tareas if t.estado not in ("Hecha", "Cancelada")]
    atrasadas = [t for t in vivas if t.vencida]
    con_evidencia = [t for t in tareas if t.requiere_evidencia]
    if not tareas:
        return

    documento.add_heading("Ejecución: tareas", level=2)
    detalle = [
        f"Hay {len(vivas)} {_plural(len(vivas), 'tarea', 'tareas')} de ejecución pendientes "
        f"sobre un total de {len(tareas)} registradas."
    ]
    if atrasadas:
        detalle.append(
            f"{len(atrasadas)} {_verbo(len(atrasadas), 'pasó', 'pasaron')} su fecha límite."
        )
    if con_evidencia:
        detalle.append(
            f"{len(con_evidencia)} {_verbo(len(con_evidencia), 'exige', 'exigen')} evidencia "
            f"para darse por hecha, así que su cierre queda sustentado con un archivo."
        )
    _parrafo(documento, " ".join(detalle))

    if atrasadas:
        _cuadro(
            documento,
            ["Tarea", "Pertenece a", "Responsable", "Fecha límite"],
            [
                [
                    t.titulo[:60],
                    t.plan.codigo if t.plan else (t.proyecto.codigo if t.proyecto else "—"),
                    t.responsable_nombre or "sin asignar",
                    _fecha(t.fecha_limite),
                ]
                for t in sorted(atrasadas, key=lambda x: x.fecha_limite)[:12]
            ],
            anchos=[4.6, 1.6, 2.6, 1.6],
        )


def _seccion_eventos(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Eventos de pérdida", level=1)
    eventos = list(db.execute(
        select(EventoRiesgo).where(
            EventoRiesgo.fecha_ocurrencia.is_not(None),
            EventoRiesgo.fecha_ocurrencia >= desde,
            EventoRiesgo.fecha_ocurrencia <= hasta,
        ).order_by(EventoRiesgo.fecha_ocurrencia)
    ).scalars().unique().all())

    if not eventos:
        _parrafo(
            documento,
            "No se registraron eventos de pérdida con fecha de ocurrencia dentro del periodo. "
            "Conviene distinguir dos lecturas posibles: que efectivamente no hubo pérdidas, o "
            "que hubo y no se registraron. La segunda es más frecuente de lo que parece, y una "
            "base de eventos vacía no debe leerse como ausencia de riesgo.",
        )
        return

    bruta = sum(e.perdida_bruta or 0 for e in eventos)
    recuperado = sum(e.recuperacion or 0 for e in eventos)
    neta = sum(e.perdida_neta or 0 for e in eventos)
    evitada = sum(e.perdida_potencial or 0 for e in eventos)
    sin_causa = [e for e in eventos if not e.causa_raiz]

    frases = [
        f"En el periodo {_verbo(len(eventos), 'se registró', 'se registraron')} "
        f"{len(eventos)} {_plural(len(eventos), 'evento', 'eventos')} de pérdida, con una "
        f"pérdida bruta de {_soles(bruta)} y recuperaciones por {_soles(recuperado)}, lo que "
        f"arroja una pérdida neta de {_soles(neta)}."
    ]
    if evitada:
        frases.append(
            f"Adicionalmente se estimó en {_soles(evitada)} la pérdida que los controles "
            "existentes impidieron, cifra que conviene reportar porque es la única evidencia "
            "cuantitativa del valor del ambiente de control."
        )
    if sin_causa:
        frases.append(
            f"{len(sin_causa)} {_plural(len(sin_causa), 'evento', 'eventos')} "
            f"{_verbo(len(sin_causa), 'permanece', 'permanecen')} sin análisis de causa raíz. Un evento cerrado sin causa raíz conserva el importe pero "
            "pierde el aprendizaje, que es la razón de llevar una base de eventos."
        )
    _parrafo(documento, " ".join(frases))

    # Por categoría de Basilea
    por_categoria: dict[str, list] = {}
    for e in eventos:
        por_categoria.setdefault(e.tipo_evento or "Sin clasificar", []).append(e)
    documento.add_heading("Distribución por categoría de evento", level=2)
    _parrafo(
        documento,
        "La clasificación corresponde a las siete categorías de evento de pérdida que recoge la "
        "normativa de riesgo operacional. Es la agrupación que exige el reporte regulatorio y "
        "la que permite comparar el perfil de la entidad con el del sistema.",
    )
    _cuadro(
        documento,
        ["Categoría", "Eventos", "Pérdida neta", "Participación"],
        [[cat, len(evs), _soles(sum(e.perdida_neta or 0 for e in evs)),
          _pct(sum(e.perdida_neta or 0 for e in evs) / neta * 100) if neta else "—"]
         for cat, evs in sorted(por_categoria.items(),
                                key=lambda x: -sum(e.perdida_neta or 0 for e in x[1]))],
        anchos=[3, 1, 1.4, 1.2],
    )

    documento.add_heading("Detalle de eventos", level=2)
    _cuadro(
        documento,
        ["Código", "Evento", "Ocurrencia", "Neta", "Severidad", "Causa raíz"],
        [[e.codigo, e.titulo[:55], _fecha(e.fecha_ocurrencia), _soles(e.perdida_neta),
          e.severidad, "Registrada" if e.causa_raiz else "Pendiente"]
         for e in eventos],
        anchos=[1, 3.6, 1.2, 1.4, 1.1, 1.3],
    )

    # Realimentación a la matriz: eventos que contradicen la valoración
    contradicen = []
    for e in eventos:
        if e.riesgo_id is None:
            continue
        riesgo = e.riesgo
        if riesgo and riesgo.impacto_soles and (e.perdida_neta or 0) > riesgo.impacto_soles:
            contradicen.append((e, riesgo))
    if contradicen:
        documento.add_heading("Eventos que contradicen la valoración de la matriz", level=2)
        _parrafo(
            documento,
            "Los siguientes eventos produjeron una pérdida superior al impacto que la matriz "
            "estima para el riesgo que se materializó. Es la señal más clara de que la "
            "valoración quedó desactualizada y conviene reevaluarla.",
        )
        for e, r in contradicen[:8]:
            parrafo = documento.add_paragraph(style="List Bullet")
            parrafo.add_run(
                f"{e.codigo} produjo {_soles(e.perdida_neta)} sobre el riesgo {r.codigo}, "
                f"cuyo impacto estimado es {_soles(r.impacto_soles)}."
            )


def _seccion_indicadores(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Indicadores clave de riesgo", level=1)
    kris = [kri_svc.enriquecer(k) for k in db.execute(
        select(Kri).where(Kri.activo == True).order_by(Kri.codigo)
    ).scalars().unique().all()]

    if not kris:
        _parrafo(documento,
                 "No hay indicadores definidos. Sin indicadores el sistema solo puede informar "
                 "lo que ya ocurrió; los indicadores son el único mecanismo de alerta previa a "
                 "la pérdida.")
        return

    en_rojo = [k for k in kris if k.estado_actual == "Rojo"]
    en_ambar = [k for k in kris if k.estado_actual == "Ámbar"]
    deteriorando = [k for k in kris if k.tendencia == "Deteriora"]
    sin_medir = [k for k in kris if k.medicion_vencida]
    verde_deteriorando = [k for k in kris
                         if k.estado_actual == "Verde" and k.tendencia == "Deteriora"]

    frases = [
        f"Están en seguimiento {len(kris)} {_plural(len(kris), 'indicador', 'indicadores')}."
    ]
    if en_rojo:
        frases.append(
            f"{len(en_rojo)} {_plural(len(en_rojo), 'superó', 'superaron')} su umbral rojo: "
            + ", ".join(k.codigo for k in en_rojo) + ". "
            "Un indicador en rojo exige una decisión, no solo registro."
        )
    if en_ambar:
        frases.append(f"{len(en_ambar)} se encuentra en ámbar.")
    if not en_rojo and not en_ambar:
        frases.append("Todos se encuentran dentro de su umbral verde.")
    if sin_medir:
        frases.append(
            f"{len(sin_medir)} {_plural(len(sin_medir), 'indicador tiene', 'indicadores tienen')} "
            "la medición del periodo atrasada, de modo que su semáforo no refleja la situación "
            "actual sino la del último dato disponible."
        )
    if deteriorando:
        frases.append(
            f"En conjunto, {len(deteriorando)} "
            f"{_plural(len(deteriorando), 'indicador muestra', 'indicadores muestran')} "
            "tendencia al deterioro respecto de su medición anterior."
        )
    _parrafo(documento, " ".join(frases))

    if verde_deteriorando:
        documento.add_heading("Alerta temprana", level=2)
        _parrafo(
            documento,
            f"{len(verde_deteriorando)} "
            f"{_plural(len(verde_deteriorando), 'indicador se encuentra', 'indicadores se encuentran')} "
            "en verde pero con tendencia al deterioro. Es la situación más valiosa que puede "
            "reportar un sistema de indicadores: todavía no hay alerta formal, pero la dirección "
            "del movimiento anticipa que la habrá. Actuar ahora cuesta menos que actuar cuando "
            "el umbral se cruce.",
        )
        for k in verde_deteriorando:
            serie = kri_svc.serie(k, 4)
            recorrido = " → ".join(f"{m['valor']:g}" for m in serie)
            parrafo = documento.add_paragraph(style="List Bullet")
            parrafo.add_run(f"{k.codigo} — {k.nombre}: {recorrido} {k.unidad}, "
                            f"con umbral ámbar en {k.umbral_ambar:g}.")

    documento.add_heading("Estado de los indicadores", level=2)
    _cuadro(
        documento,
        ["Código", "Indicador", "Valor", "Periodo", "V / Á / R", "Semáforo", "Tendencia"],
        [[k.codigo, k.nombre[:55],
          f"{k.valor_actual:g} {k.unidad}" if k.valor_actual is not None else "—",
          k.periodo_actual or "—",
          f"{k.umbral_verde:g} / {k.umbral_ambar:g} / {k.umbral_rojo:g}",
          k.estado_actual, k.tendencia]
         for k in kris],
        anchos=[0.9, 3.6, 1.3, 1, 1.4, 1.2, 1.3],
    )

    # Mediciones del periodo
    mediciones = list(db.execute(
        select(MedicionKri).where(MedicionKri.fecha >= desde, MedicionKri.fecha <= hasta)
        .order_by(MedicionKri.fecha)
    ).scalars().all())
    if mediciones:
        documento.add_heading("Mediciones registradas en el periodo", level=2)
        _parrafo(documento,
                 f"Se registraron {len(mediciones)} "
                 f"{_plural(len(mediciones), 'medición', 'mediciones')} dentro del periodo "
                 "reportado.")
        por_kri = {k.id: k for k in kris}
        _cuadro(
            documento,
            ["Indicador", "Periodo", "Fecha", "Valor", "Semáforo", "Comentario"],
            [[por_kri[m.kri_id].codigo if m.kri_id in por_kri else "—",
              m.periodo, _fecha(m.fecha), f"{m.valor:g}", m.estado,
              (m.comentario or "—")[:60]]
             for m in mediciones],
            anchos=[1, 1, 1.1, 0.9, 1.1, 3.4],
        )


def _seccion_apetito(documento: Document, db: Session, desde: date, hasta: date) -> None:
    from app.modules.apetito import service as apetito_svc

    documento.add_heading("Apetito de pérdida", level=1)
    consumo = apetito_svc.consumo(db, hasta.year)

    if not consumo.get("declarado"):
        _parrafo(
            documento,
            f"No hay apetito de pérdida aprobado para el ejercicio {hasta.year}. "
            f"La pérdida acumulada del ejercicio, {_soles(consumo['perdida_acumulada'])}, no "
            "puede contrastarse contra ningún límite, así que no es posible afirmar si la "
            "entidad se mantiene dentro de lo que está dispuesta a asumir.",
        )
        return

    _parrafo(
        documento,
        f"El Comité aprobó para el ejercicio {consumo['anio']} un apetito de pérdida de "
        f"{_pct(consumo['apetito_pct'], 2)} y una tolerancia de "
        f"{_pct(consumo['tolerancia_pct'], 2)} sobre {consumo['base_calculo'].lower()}, "
        f"que asciende a {_soles(consumo['monto_base'])}. En términos absolutos eso significa un "
        f"apetito de {_soles(consumo['apetito_soles'])} y una tolerancia de "
        f"{_soles(consumo['tolerancia_soles'])}.",
    )
    _parrafo(
        documento,
        f"La pérdida acumulada del ejercicio asciende a {_soles(consumo['perdida_acumulada'])}, "
        f"equivalente al {_pct(consumo['consumo_del_apetito_pct'])} del apetito aprobado. "
        f"{consumo['lectura']}",
    )
    _cuadro(
        documento,
        ["Concepto", "Monto"],
        [
            [consumo["base_calculo"], _soles(consumo["monto_base"])],
            [f"Apetito ({_pct(consumo['apetito_pct'], 2)})", _soles(consumo["apetito_soles"])],
            [f"Tolerancia ({_pct(consumo['tolerancia_pct'], 2)})",
             _soles(consumo["tolerancia_soles"])],
            ["Pérdida acumulada del ejercicio", _soles(consumo["perdida_acumulada"])],
            ["Margen hasta el apetito", _soles(consumo["margen_hasta_el_apetito"])],
            ["Margen hasta la tolerancia", _soles(consumo["margen_hasta_la_tolerancia"])],
        ],
        anchos=[2.4, 1],
    )
    if consumo.get("aprobado_por"):
        _parrafo(documento,
                 f"Aprobado por {consumo['aprobado_por']}"
                 + (f", según {consumo['acta']}" if consumo.get("acta") else "")
                 + (f", el {_fecha(consumo['fecha_aprobacion'])}"
                    if consumo.get("fecha_aprobacion") else "") + ".",
                 tamano=9, gris=True)


def _seccion_seguimiento(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Seguimiento y revisiones", level=1)
    revisiones = list(db.execute(
        select(Seguimiento).where(Seguimiento.fecha >= desde, Seguimiento.fecha <= hasta)
        .order_by(Seguimiento.fecha)
    ).scalars().unique().all())
    riesgos = _riesgos_vigentes(db)
    atrasados = [r for r in riesgos
                 if r.fecha_proxima_evaluacion and r.fecha_proxima_evaluacion < hasta]

    frases = []
    if revisiones:
        con_accion = [s for s in revisiones if s.requiere_accion]
        frases.append(
            f"Durante el periodo "
            f"{_verbo(len(revisiones), 'se registró', 'se registraron')} {len(revisiones)} "
            f"{_plural(len(revisiones), 'revisión', 'revisiones')} de riesgos."
        )
        if con_accion:
            frases.append(
                f"{len(con_accion)} {_plural(len(con_accion), 'concluyó', 'concluyeron')} que se "
                "requiere acción."
            )
    else:
        frases.append(
            "No se registraron revisiones de riesgos dentro del periodo. La revisión periódica "
            "es lo que permite demostrar ante una auditoría que el monitoreo existió y no fue "
            "solo una declaración en el papel."
        )
    if atrasados:
        frases.append(
            f"Al cierre del periodo, {len(atrasados)} "
            f"{_plural(len(atrasados), 'riesgo tiene', 'riesgos tienen')} la reevaluación "
            "atrasada."
        )
    _parrafo(documento, " ".join(frases))

    if revisiones:
        _cuadro(
            documento,
            ["Fecha", "Riesgo", "Tipo de revisión", "Hallazgo", "Acción"],
            [[_fecha(s.fecha), s.riesgo.codigo if s.riesgo else "—", s.tipo,
              (s.hallazgo or "—")[:80], "Sí" if s.requiere_accion else "No"]
             for s in revisiones],
            anchos=[1.1, 1, 1.6, 4.6, 0.8],
        )

    if atrasados:
        documento.add_heading("Riesgos con reevaluación atrasada", level=2)
        _cuadro(
            documento,
            ["Código", "Riesgo", "Criticidad", "Vencía", "Días de atraso"],
            [[r.codigo, r.nombre[:60], r.criticidad_residual or "Sin evaluar",
              _fecha(r.fecha_proxima_evaluacion),
              (hasta - r.fecha_proxima_evaluacion).days]
             for r in sorted(atrasados, key=lambda x: x.fecha_proxima_evaluacion)],
            anchos=[1, 4, 1.4, 1.2, 1.2],
        )


def _seccion_metodologia(documento: Document, db: Session, desde: date, hasta: date) -> None:
    documento.add_heading("Metodología aplicada", level=1)
    resumen = metodologia.resumen()
    calibracion = cfg.calibracion(db)
    # El nombre de la metodología lo define la entidad en sus parámetros
    nombre_metodologia = cfg.leer(db, "metodologia", resumen["metodologia"])

    _parrafo(
        documento,
        f"La valoración de riesgos sigue la metodología «{nombre_metodologia}». "
        "El riesgo inherente "
        "resulta del producto de la probabilidad por el impacto, ambos en escala de cinco "
        "niveles; el residual incorpora el efecto del conjunto de controles evaluados.",
    )

    escala_p, escala_i = cfg.escalas(db)

    documento.add_heading("Escala de probabilidad", level=2)
    _cuadro(
        documento,
        ["Nivel", "Etiqueta", "Criterio", "Factor"],
        [[n.nivel, n.etiqueta, n.criterio, _num(n.factor)] for n in escala_p],
        anchos=[0.6, 1.2, 4, 0.7],
    )

    documento.add_heading("Escala de impacto", level=2)
    _cuadro(
        documento,
        ["Nivel", "Etiqueta", "Criterio", "Factor"],
        [[n.nivel, n.etiqueta, n.criterio, _num(n.factor)] for n in escala_i],
        anchos=[0.6, 1.2, 4, 0.7],
    )

    documento.add_heading("Calibración vigente", level=2)
    _parrafo(
        documento,
        "Los siguientes parámetros no los fija la metodología sino la entidad, y determinan la "
        "clasificación de toda la matriz. Se consignan aquí porque un reporte emitido con otra "
        "calibración no es comparable con este.",
    )
    _cuadro(
        documento,
        ["Parámetro", "Valor vigente", "Qué determina"],
        [
            ["Escala de criticidad", calibracion["escala_criticidad"],
             "Si el score usa los factores de la metodología o los niveles del 1 al 5"],
            ["Umbral moderado", _num(calibracion["umbrales"]["moderado"]),
             "Score por encima del cual la criticidad es moderada"],
            ["Umbral alto", _num(calibracion["umbrales"]["alto"]), "Ídem para alta"],
            ["Umbral muy alto", _num(calibracion["umbrales"]["muy_alto"]), "Ídem para muy alta"],
            ["Agregación de controles", calibracion["agregacion_controles"],
             "Cómo se combinan varios controles sobre un mismo riesgo"],
            ["Efecto por tipo de control",
             "Sí" if calibracion["efecto_por_tipo_control"] else "No",
             "Si los preventivos reducen probabilidad y los detectivos, impacto"],
            ["Factor de mitigación", _num(calibracion["factor_mitigacion"]),
             "Proporción máxima del riesgo que los controles pueden eliminar"],
            ["Apetito", _num(calibracion["apetito"]),
             "Score residual hasta el cual el riesgo se asume"],
            ["Tolerancia", _num(calibracion["tolerancia"]),
             "Score residual por encima del cual el riesgo es inaceptable"],
        ],
        anchos=[1.8, 1.2, 3.4],
    )


def _seccion_resumen(documento: Document, db: Session, desde: date, hasta: date) -> None:
    """
    Resumen ejecutivo: lo que exige decisión, en prosa y al principio.

    Se redacta al final del proceso pero se coloca primero, porque es lo que se lee cuando
    solo hay cinco minutos.
    """
    documento.add_heading("Resumen ejecutivo", level=1)

    riesgos = _riesgos_vigentes(db)
    inaceptables = [r for r in riesgos if r.valoracion == "Inaceptable"]
    sin_controles = [r for r in riesgos if r.solidez_controles is None]
    planes = list(db.execute(select(PlanAccion)).scalars().unique().all())
    vencidos = [p for p in planes
                if p.estado not in ("Cerrado", "Cancelado") and p.fecha_compromiso < hasta]
    kris = [kri_svc.enriquecer(k) for k in db.execute(
        select(Kri).where(Kri.activo == True)).scalars().unique().all()]
    en_rojo = [k for k in kris if k.estado_actual == "Rojo"]
    eventos = list(db.execute(
        select(EventoRiesgo).where(
            EventoRiesgo.fecha_ocurrencia >= desde, EventoRiesgo.fecha_ocurrencia <= hasta,
        )).scalars().unique().all())
    neta = sum(e.perdida_neta or 0 for e in eventos)
    abiertos_resumen = len([p for p in planes
                            if p.estado not in ("Cerrado", "Cancelado")])

    _parrafo(
        documento,
        f"Este reporte cubre el periodo del {_fecha(desde)} al {_fecha(hasta)}. "
        f"La matriz mantiene {len(riesgos)} "
        f"{_plural(len(riesgos), 'riesgo vigente', 'riesgos vigentes')}, "
        f"{_verbo(len(eventos), 'se registró', 'se registraron')} {len(eventos)} "
        f"{_plural(len(eventos), 'evento', 'eventos')} de pérdida por {_soles(neta)} netos, y "
        f"{_verbo(abiertos_resumen, 'hay', 'hay')} {abiertos_resumen} "
        f"{_plural(abiertos_resumen, 'plan', 'planes')} de acción en curso.",
    )

    asuntos: list[str] = []
    if inaceptables:
        asuntos.append(
            f"{len(inaceptables)} {_plural(len(inaceptables), 'riesgo supera', 'riesgos superan')} "
            f"la tolerancia aprobada ({', '.join(r.codigo for r in inaceptables[:6])}"
            + (", entre otros" if len(inaceptables) > 6 else "")
            + "), lo que requiere decisión formal del Comité."
        )
    if vencidos:
        asuntos.append(
            f"{len(vencidos)} {_plural(len(vencidos), 'plan de acción venció', 'planes de acción vencieron')} "
            "sin cerrarse."
        )
    if en_rojo:
        asuntos.append(
            f"{len(en_rojo)} {_plural(len(en_rojo), 'indicador superó', 'indicadores superaron')} "
            f"su umbral rojo ({', '.join(k.codigo for k in en_rojo[:6])})."
        )
    if sin_controles:
        asuntos.append(
            f"{len(sin_controles)} {_plural(len(sin_controles), 'riesgo no tiene', 'riesgos no tienen')} "
            "controles con evaluación completa, de modo que su exposición real se desconoce."
        )

    if asuntos:
        documento.add_heading("Asuntos que requieren decisión", level=2)
        _viñetas(documento, asuntos)
    else:
        _parrafo(
            documento,
            "No se identificaron asuntos que requieran decisión del Comité en este periodo: no "
            "hay riesgos por encima de la tolerancia, ni planes vencidos, ni indicadores en "
            "umbral rojo, y todos los riesgos cuentan con controles evaluados.",
        )

    from app.modules.apetito import service as apetito_svc

    consumo = apetito_svc.consumo(db, hasta.year)
    if consumo.get("declarado"):
        documento.add_heading("Situación frente al apetito de pérdida", level=2)
        _parrafo(
            documento,
            f"La pérdida acumulada del ejercicio {consumo['anio']} representa el "
            f"{_pct(consumo['consumo_del_apetito_pct'])} del apetito aprobado. "
            f"{consumo['lectura']}",
        )


CONSTRUCTORES = {
    "resumen": _seccion_resumen,
    "perfil": _seccion_perfil,
    "riesgos": _seccion_riesgos,
    "controles": _seccion_controles,
    "planes": _seccion_planes,
    "proyectos": _seccion_proyectos,
    "eventos": _seccion_eventos,
    "indicadores": _seccion_indicadores,
    "apetito": _seccion_apetito,
    "seguimiento": _seccion_seguimiento,
    "metodologia": _seccion_metodologia,
}


# ─────────────────────────────────────────────────────────────────────────────
# Generación
# ─────────────────────────────────────────────────────────────────────────────


def titulo_sugerido(secciones: list[str]) -> str:
    """Título que corresponde a la combinación de secciones elegida."""
    contenido = [s for s in secciones if s not in ("resumen", "metodologia")]
    if len(contenido) >= 6:
        return "Reporte integral de gestión de riesgos"
    if len(contenido) == 1:
        return f"Reporte de {SECCIONES[contenido[0]].lower()}"
    if contenido:
        return "Reporte de " + ", ".join(SECCIONES[s].lower() for s in contenido[:-1]) \
               + " y " + SECCIONES[contenido[-1]].lower()
    return "Reporte de gestión de riesgos"


def generar(
    db: Session,
    secciones: list[str],
    desde: date,
    hasta: date,
    autor: str,
    titulo: str | None = None,
) -> bytes:
    """Arma el documento con las secciones pedidas, en el orden canónico."""
    orden = list(SECCIONES)
    elegidas = [s for s in orden if s in secciones]
    if not elegidas:
        elegidas = ["resumen"]

    documento = Document()
    _preparar(documento)
    _portada(documento, db, titulo or titulo_sugerido(elegidas), desde, hasta, elegidas, autor)

    for indice, clave in enumerate(elegidas):
        if indice:
            documento.add_page_break()
        CONSTRUCTORES[clave](documento, db, desde, hasta)

    documento.add_page_break()
    _cierre(documento, db, desde, hasta)

    flujo = io.BytesIO()
    documento.save(flujo)
    flujo.seek(0)
    return flujo.read()
