"""
Prueba funcional de la Fase 3: eventos de pérdida, indicadores, seguimiento y avisos.

Verifica que la base de eventos realimente la matriz, que los umbrales de los indicadores
se validen y semaforicen correctamente, que las revisiones dejen rastro y que el motor de
reglas emita avisos sin duplicarlos.

Uso:  PYTHONPATH=. python scripts/prueba_fase3.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.modules.notificaciones.service import REGLAS_BASE

from scripts._sesion import ingresar_admin

fallos: list[str] = []
paso = 0


def verificar(descripcion: str, condicion: bool, detalle: str = "") -> None:
    global paso
    paso += 1
    print(f"  {'✓' if condicion else '✗'} {paso:2d}. {descripcion}" + (f"  →  {detalle}" if detalle else ""))
    if not condicion:
        fallos.append(descripcion)


CALIF = {
    "d_segun_diseno": 80, "d_oportunidad": 80, "d_periodicidad": 80,
    "d_asignacion": 80, "d_documentacion": 80, "d_constancia": 80,
    "e_materializacion": 80, "e_diseno_cobertura": 80, "e_evidencia": 80,
}


def main() -> int:
    with TestClient(app) as cliente:
        auth = ingresar_admin(cliente)

        proceso = cliente.post(
            "/api/procesos", headers=auth,
            json={"codigo": "PR-020", "nombre": "Recaudación en agencias", "critico": True},
        ).json()

        # Riesgo base: probabilidad Media (4) × impacto Medio (10) = 40 → Alto
        riesgo = cliente.post(
            "/api/riesgos", headers=auth,
            json={
                "tipo": "OPE", "nombre": "Faltante de efectivo en caja de agencia",
                "factor_ro": "Personal",
                "tipo_evento": "Fraude interno",
                "proceso_id": proceso["id"],
                "responsable": "Jefatura de Agencias",
                "correo_responsable": "agencias@b89.io",
                "nivel_probabilidad": 3, "nivel_impacto": 3, "impacto_soles": 30000,
            },
        ).json()
        rid = riesgo["id"]

        print("\n── Base de eventos de pérdida ───────────────────────────────────────")

        r = cliente.post(
            "/api/eventos", headers=auth,
            json={
                "titulo": "Faltante de efectivo en agencia Centro",
                "descripcion": "Diferencia detectada en el arqueo de cierre",
                "riesgo_id": rid,
                "fecha_ocurrencia": (date.today() - timedelta(days=40)).isoformat(),
                "fecha_descubrimiento": (date.today() - timedelta(days=39)).isoformat(),
                "perdida_bruta": 12000,
                "recuperacion": 4000,
                "perdida_potencial": 20000,
            },
        )
        verificar("Registro de evento de pérdida", r.status_code == 201, r.text[:120])
        evento = r.json()["evento"]
        eid = evento["id"]
        verificar("Código de evento generado", evento["codigo"] == "EV-001", evento["codigo"])
        verificar(
            "Pérdida neta = bruta − recuperación",
            evento["perdida_neta"] == 8000, f"S/ {evento['perdida_neta']:,.0f}",
        )
        verificar(
            "Severidad derivada del importe, no declarada",
            evento["severidad"] == "Baja", evento["severidad"],
        )
        verificar(
            "El evento hereda la clasificación de su riesgo",
            evento["factor_ro"] == "Personal" and evento["tipo_evento"] == "Fraude interno",
            f"{evento['factor_ro']} · {evento['tipo_evento']}",
        )

        r = cliente.post(
            "/api/eventos", headers=auth,
            json={
                "titulo": "Evento con recuperación mayor a la pérdida",
                "perdida_bruta": 1000, "recuperacion": 5000,
            },
        )
        verificar(
            "Recuperación mayor que la pérdida bruta se rechaza",
            r.status_code == 422 and "recuperación" in str(r.json()["error"]).lower(),
        )

        r = cliente.post(
            "/api/eventos", headers=auth,
            json={
                "titulo": "Evento con fechas incoherentes",
                "fecha_ocurrencia": date.today().isoformat(),
                "fecha_descubrimiento": (date.today() - timedelta(days=10)).isoformat(),
            },
        )
        verificar(
            "Descubrimiento anterior a la ocurrencia se rechaza", r.status_code == 422
        )

        r = cliente.post(
            "/api/eventos", headers=auth,
            json={"titulo": "Evento con ocurrencia futura",
                  "fecha_ocurrencia": (date.today() + timedelta(days=5)).isoformat()},
        )
        verificar("Fecha de ocurrencia futura se rechaza", r.status_code == 422)

        # Segundo y tercer evento: exceden la frecuencia estimada (Media = 1 vez al año)
        for n in (2, 3):
            r = cliente.post(
                "/api/eventos", headers=auth,
                json={
                    "titulo": f"Faltante de efectivo en agencia Norte, caso {n}",
                    "riesgo_id": rid,
                    "fecha_ocurrencia": (date.today() - timedelta(days=20 * n)).isoformat(),
                    "fecha_descubrimiento": (date.today() - timedelta(days=20 * n - 1)).isoformat(),
                    "perdida_bruta": 15000,
                },
            )
        verificar(
            "La frecuencia observada contradice la probabilidad estimada y el sistema avisa",
            r.status_code == 201 and len(r.json()["alertas_de_matriz"]) >= 1,
            (r.json()["alertas_de_matriz"] or [""])[0][:80],
        )

        r = cliente.get(f"/api/eventos/riesgo/{rid}/historial", headers=auth)
        hist = r.json()
        verificar(
            "Historial acumulado por riesgo",
            hist["acumulado"]["eventos"] == 3 and hist["acumulado"]["perdida_neta"] == 38000,
            f"{hist['acumulado']['eventos']} eventos · S/ {hist['acumulado']['perdida_neta']:,.0f}",
        )
        verificar(
            "El historial advierte que la pérdida acumulada supera el impacto estimado",
            any("impacto" in a for a in hist["alertas"]),
            f"{len(hist['alertas'])} alerta(s)",
        )

        r = cliente.post(f"/api/eventos/{eid}/cerrar", headers=auth, json={"causa_raiz": "corta"})
        verificar("El cierre exige una causa raíz sustantiva", r.status_code == 422)

        r = cliente.post(
            f"/api/eventos/{eid}/cerrar", headers=auth,
            json={
                "causa_raiz": "Ausencia de arqueo intermedio en el turno de tarde",
                "leccion_aprendida": "Incorporar arqueo obligatorio al cambio de turno",
            },
        )
        verificar(
            "Cierre con causa raíz y lección aprendida",
            r.status_code == 200 and r.json()["estado"] == "Cerrado"
            and r.json()["fecha_cierre"] == date.today().isoformat(),
        )

        r = cliente.get("/api/eventos/resumen", headers=auth)
        res = r.json()
        verificar(
            "Resumen agrupa por categoría de Basilea",
            res["totales"]["eventos"] == 3
            and res["por_categoria_basilea"][0]["categoria"] == "Fraude interno",
            f"pérdida neta S/ {res['totales']['perdida_neta']:,.0f}",
        )
        verificar(
            "El resumen señala los pendientes de gestión",
            res["pendientes"]["sin_causa_raiz"] == 2
            and res["pendientes"]["sin_reportar_sbs"] == 3,
            f"sin causa raíz {res['pendientes']['sin_causa_raiz']}",
        )
        verificar(
            "Se registra la pérdida evitada por los controles",
            res["totales"]["perdida_evitada_por_controles"] == 20000,
        )

        print("\n── Indicadores clave de riesgo ──────────────────────────────────────")

        r = cliente.post(
            "/api/kris", headers=auth,
            json={
                "nombre": "Faltantes de caja detectados en el mes",
                "tipo": "OPE", "unidad": "casos", "sentido": "ascendente",
                "umbral_verde": 2, "umbral_ambar": 3, "umbral_rojo": 4,
                "frecuencia": "Mensual", "riesgo_id": rid,
                "responsable": "Jefatura de Agencias",
                "correo_responsable": "agencias@b89.io",
                "formula": "Número de arqueos con diferencia / mes",
            },
        )
        verificar("Definición de indicador ascendente", r.status_code == 201, r.text[:100])
        kri = r.json()
        kid = kri["id"]
        verificar("Código de indicador generado", kri["codigo"] == "KRI-01", kri["codigo"])
        verificar("Indicador nuevo sin medición", kri["estado_actual"] == "Sin medición")

        r = cliente.post(
            "/api/kris", headers=auth,
            json={
                "nombre": "Umbrales mal ordenados", "unidad": "%", "sentido": "ascendente",
                "umbral_verde": 10, "umbral_ambar": 5, "umbral_rojo": 1,
            },
        )
        verificar(
            "Umbrales incoherentes con el sentido se rechazan",
            r.status_code == 422 and "ascendente" in str(r.json()["error"]),
            str(r.json().get("error", {}).get("esperado", ""))[:60],
        )

        r = cliente.post(
            "/api/kris", headers=auth,
            json={
                "nombre": "Disponibilidad del core bancario", "tipo": "FIN", "unidad": "%",
                "sentido": "descendente",
                "umbral_verde": 99.5, "umbral_ambar": 99.0, "umbral_rojo": 98.0,
                "frecuencia": "Mensual", "responsable": "Jefatura de TI",
            },
        )
        verificar(
            "Indicador descendente con umbrales invertidos es válido",
            r.status_code == 201, r.json().get("codigo", r.text[:60]),
        )
        kid_cn = r.json()["id"]

        # Mediciones del indicador ascendente
        base = date.today().replace(day=1)
        semaforos: list[str] = []
        for meses, valor in ((4, 1), (3, 2), (2, 3)):
            fecha = (base - timedelta(days=31 * meses)).isoformat()
            r = cliente.post(
                f"/api/kris/{kid}/medicion", headers=auth,
                json={"valor": valor, "fecha": fecha},
            )
            semaforos.append(
                r.json()["medicion"]["estado"] if r.status_code == 200 else f"error {r.status_code}"
            )
        verificar(
            "Cada medición recibe el semáforo que le corresponde",
            semaforos == ["Verde", "Verde", "Ámbar"], " · ".join(semaforos),
        )

        # El borde, que es donde se discute. Se comprueba sobre la REGLA y no creando otro
        # indicador: una medición en rojo de más alteraría el tablero del conjunto y el
        # recuento de avisos que estas mismas pruebas verifican después. La regla es una
        # función pura del valor y los umbrales, así que no necesita pasar por la base.
        from app.domain.models import Kri as _Kri

        _asc = _Kri(nombre="x", sentido="ascendente",
                    umbral_verde=2, umbral_ambar=3, umbral_rojo=4)
        _desc = _Kri(nombre="x", sentido="descendente",
                     umbral_verde=99.5, umbral_ambar=99.0, umbral_rojo=98.0)
        verificar(
            "Un valor IGUAL al umbral rojo todavía es ámbar; pasarlo es rojo",
            _asc.semaforo(4) == "Ámbar" and _asc.semaforo(5) == "Rojo"
            and _desc.semaforo(98.0) == "Ámbar" and _desc.semaforo(97.9) == "Rojo",
            "ascendente 4→Ámbar 5→Rojo · descendente 98→Ámbar 97.9→Rojo  ·  "
            "«el límite es 4» significa que 4 está dentro",
        )
        verificar(
            "Semaforización según umbrales (3 casos, con verde hasta 2 → Ámbar)",
            r.status_code == 200 and r.json()["medicion"]["estado"] == "Ámbar",
            f"{r.json()['medicion']['valor']:g} → {r.json()['medicion']['estado']}",
        )
        verificar(
            "La tendencia se expresa en términos de riesgo",
            r.json()["indicador"]["tendencia"] == "Deteriora",
            r.json()["indicador"]["tendencia"],
        )

        r = cliente.post(
            f"/api/kris/{kid}/medicion", headers=auth,
            json={"valor": 6, "comentario": "Tres agencias con diferencias reiteradas"},
        )
        verificar(
            "Medición en umbral rojo se detecta y exige acción",
            r.json()["medicion"]["estado"] == "Rojo" and r.json()["entro_en_rojo"] is True
            and r.json()["accion_requerida"] is not None,
            r.json()["accion_requerida"] or "",
        )

        r = cliente.post(f"/api/kris/{kid}/medicion", headers=auth, json={"valor": 5})
        verificar(
            "Dos mediciones del mismo periodo se bloquean",
            r.status_code == 409 and "sobrescribir" in str(r.json()["error"]),
        )

        r = cliente.post(
            f"/api/kris/{kid}/medicion", headers=auth,
            json={"valor": 5, "sobrescribir": True, "comentario": "Corrección de conteo"},
        )
        verificar("Con sobrescribir se corrige la medición", r.status_code == 200)

        r = cliente.post(
            f"/api/kris/{kid}/medicion", headers=auth,
            json={"valor": 1, "fecha": (date.today() + timedelta(days=10)).isoformat()},
        )
        verificar("Medición con fecha futura se rechaza", r.status_code == 422)

        r = cliente.post(f"/api/kris/{kid_cn}/medicion", headers=auth, json={"valor": 99.7})
        verificar(
            "En un indicador descendente, un valor alto es Verde",
            r.json()["medicion"]["estado"] == "Verde",
            f"99.7 % → {r.json()['medicion']['estado']}",
        )
        r = cliente.post(
            f"/api/kris/{kid_cn}/medicion", headers=auth,
            json={"valor": 97.5, "fecha": (date.today() - timedelta(days=40)).isoformat()},
        )
        verificar(
            "En un indicador descendente, un valor bajo es Rojo",
            r.json()["medicion"]["estado"] == "Rojo",
            f"97.5 % → {r.json()['medicion']['estado']}",
        )
        verificar(
            "Una medición retroactiva en rojo no alerta si el estado vigente es verde",
            r.json()["entro_en_rojo"] is False
            and r.json()["indicador"]["estado_actual"] == "Verde",
            f"estado vigente {r.json()['indicador']['estado_actual']}",
        )

        r = cliente.get(f"/api/kris/{kid}/serie", headers=auth)
        serie = r.json()
        verificar(
            "Serie histórica en orden cronológico con umbrales",
            len(serie["mediciones"]) == 4  # 1, 2, 3 y la del mes corriente
            and serie["mediciones"][0]["valor"] <= serie["mediciones"][-1]["valor"]
            and serie["umbrales"]["rojo"] == 4,
            f"{len(serie['mediciones'])} mediciones",
        )

        r = cliente.get("/api/kris/tablero", headers=auth)
        tab = r.json()
        verificar(
            "Tablero de indicadores con semaforización del conjunto",
            tab["total"] == 2 and len(tab["en_alerta"]) >= 1,
            f"{tab['por_estado']}",
        )

        print("\n── Seguimiento y revisiones ─────────────────────────────────────────")

        cid = cliente.post(
            f"/api/riesgos/{rid}/controles", headers=auth,
            json={"nombre": "Arqueo de caja al cierre de cada turno",
                  "tipo": "Detectivo", "frecuencia": "Diaria"},
        ).json()["id"]
        cliente.post(f"/api/controles/{cid}/evaluar", headers=auth, json=CALIF)

        r = cliente.post(
            "/api/seguimiento", headers=auth,
            json={
                "riesgo_id": rid, "tipo": "Revisión por evento",
                "hallazgo": "Tres faltantes en el semestre pese al arqueo diario vigente",
                "conclusion": "El control detecta pero no previene; se requiere arqueo intermedio",
                "requiere_accion": True,
            },
        )
        verificar("Registro de revisión con hallazgo", r.status_code == 201, r.text[:100])
        seg = r.json()
        verificar(
            "La revisión captura el score vigente del riesgo",
            seg["score_nuevo"] is not None, f"score {seg['score_nuevo']}",
        )
        verificar(
            "La próxima revisión se calcula según la frecuencia del riesgo",
            seg["proxima_revision"] is not None, seg["proxima_revision"],
        )

        r = cliente.post(
            "/api/seguimiento", headers=auth,
            json={"riesgo_id": rid, "tipo": "Tipo inventado", "hallazgo": "Texto suficiente aquí"},
        )
        verificar("Tipo de revisión fuera del catálogo se rechaza", r.status_code == 422)

        # Segunda revisión, tras mejorar el riesgo
        cliente.post(
            f"/api/riesgos/{rid}/reevaluar", headers=auth,
            json={"nivel_probabilidad": 2, "nivel_impacto": 3,
                  "justificacion": "Arqueo intermedio implementado en todas las agencias"},
        )
        cliente.post(
            "/api/seguimiento", headers=auth,
            json={"riesgo_id": rid, "tipo": "Revisión periódica",
                  "hallazgo": "Sin faltantes en los dos últimos meses tras el nuevo arqueo"},
        )

        r = cliente.get(f"/api/seguimiento/riesgo/{rid}/evolucion", headers=auth)
        evo = r.json()
        verificar(
            "La evolución muestra la serie de revisiones y su variación",
            evo["revisiones"] == 2 and evo["variacion_total"] is not None,
            f"variación {evo['variacion_total']} · {evo['tendencia']}",
        )
        verificar(
            "La tendencia del riesgo se calcula sobre la serie",
            evo["tendencia"] == "Mejora", evo["tendencia"],
        )

        print("\n── Agenda de pendientes ─────────────────────────────────────────────")

        cliente.post(
            "/api/planes", headers=auth,
            json={"riesgo_id": rid, "accion": "Instalar caja fuerte temporizada en agencias",
                  "fecha_compromiso": (date.today() + timedelta(days=10)).isoformat()},
        )

        r = cliente.get("/api/seguimiento/agenda", headers=auth)
        ag = r.json()
        verificar(
            "La agenda reúne los pendientes en una sola consulta",
            r.status_code == 200 and ag["total_pendientes"] >= 1,
            f"{ag['total_pendientes']} pendientes",
        )
        verificar(
            "La agenda separa lo vencido de lo próximo",
            "vencido" in ag and "proximo" in ag
            and len(ag["proximo"]["planes_por_vencer"]) == 1,
        )
        verificar(
            "La agenda incluye los eventos sin causa raíz",
            len(ag["vencido"]["eventos_sin_causa_raiz"]) == 2,
            f"{len(ag['vencido']['eventos_sin_causa_raiz'])} eventos",
        )
        verificar(
            "La agenda incluye los indicadores en alerta",
            len(ag["alertas"]["indicadores_en_alerta"]) >= 1,
        )

        print("\n── Motor de reglas y avisos ─────────────────────────────────────────")

        r = cliente.get("/api/notificaciones/reglas", headers=auth)
        reglas = {x["codigo"]: x for x in r.json()}
        # Nueve desde que se agregó la vigilancia del apetito de pérdida
        verificar(
            "Todas las reglas de vigilancia quedan sembradas",
            len(reglas) == len(REGLAS_BASE) and "perdida_sobre_apetito" in reglas,
            ", ".join(sorted(reglas)[:4]) + "…",
        )
        verificar(
            "La regla de plan por vencer tiene 15 días de antelación",
            reglas["plan_por_vencer"]["dias_antelacion"] == 15,
        )

        r = cliente.post("/api/notificaciones/vigilancia/ejecutar", headers=auth)
        primera = r.json()
        verificar(
            "La vigilancia emite avisos al ejecutarse",
            r.status_code == 200 and primera["avisos_emitidos"] >= 2,
            f"{primera['avisos_emitidos']} avisos · {primera['detalle_por_regla']}",
        )
        # El aviso del indicador en rojo ya se emitió al registrar la medición, así que la
        # regla no debe volver a emitirlo: se verifica que exista y que no esté duplicado.
        r_kri = cliente.get("/api/notificaciones?entidad=kri", headers=auth)
        avisos_kri = [a for a in r_kri.json() if a["regla_codigo"] == "kri_en_rojo"]
        verificar(
            "El indicador en rojo genera un único aviso, emitido al medir",
            len(avisos_kri) == 1
            and primera["detalle_por_regla"].get("kri_en_rojo", 0) == 0,
            f"{len(avisos_kri)} aviso · criticidad {avisos_kri[0]['criticidad'] if avisos_kri else '—'}",
        )
        verificar(
            "Detecta el plan por vencer dentro de la ventana",
            primera["detalle_por_regla"].get("plan_por_vencer", 0) == 1,
        )
        verificar(
            "Detecta los eventos sin causa raíz",
            primera["detalle_por_regla"].get("evento_sin_causa_raiz", 0) == 2,
        )

        r = cliente.post("/api/notificaciones/vigilancia/ejecutar", headers=auth)
        verificar(
            "Una segunda ejecución no duplica los avisos ya emitidos",
            r.json()["avisos_emitidos"] == 0,
            f"{r.json()['avisos_emitidos']} avisos nuevos",
        )

        r = cliente.get("/api/notificaciones/contador", headers=auth)
        verificar(
            "Contador de avisos sin leer, desglosado por criticidad",
            r.json()["sin_leer"] >= 2, f"{r.json()['por_criticidad']}",
        )

        r = cliente.get("/api/notificaciones?solo_no_leidas=true", headers=auth)
        avisos = r.json()
        verificar(
            "La bandeja lista los avisos con su entidad de origen",
            len(avisos) >= 2 and all(a["entidad"] for a in avisos),
            f"{len(avisos)} avisos",
        )
        primer_id = avisos[0]["id"]

        r = cliente.post(f"/api/notificaciones/{primer_id}/leer", headers=auth)
        verificar("Marcar un aviso como leído", r.status_code == 200)

        r = cliente.post("/api/notificaciones/leer-todas", headers=auth)
        verificar("Marcar todos como leídos", r.status_code == 200, r.json()["mensaje"])
        r = cliente.get("/api/notificaciones/contador", headers=auth)
        verificar("El contador queda en cero", r.json()["sin_leer"] == 0)

        r = cliente.patch(
            f"/api/notificaciones/reglas/{reglas['plan_por_vencer']['id']}", headers=auth,
            json={"dias_antelacion": 5, "activa": False},
        )
        verificar(
            "Las reglas se ajustan sin tocar el código",
            r.status_code == 200 and r.json()["dias_antelacion"] == 5
            and r.json()["activa"] is False,
        )

        r = cliente.get("/api/notificaciones/vigilancia", headers=auth)
        verificar(
            "Estado del vigilante consultable",
            # Una regla se desactivó antes en esta misma prueba, así que se esperan todas
            # menos esa. La cifra sale del registro y no de un número fijo.
            r.status_code == 200 and r.json()["reglas_activas"] == len(REGLAS_BASE) - 1,
            f"{r.json()['reglas_activas']} de {r.json()['reglas_totales']} activas",
        )

        r = cliente.post(
            "/api/notificaciones/aviso", headers=auth,
            json={"titulo": "Taller anual de riesgos",
                  "mensaje": "El taller de identificación de riesgos se realizará el 15 de agosto.",
                  "criticidad": "Informativa"},
        )
        verificar("Aviso manual del administrador", r.status_code == 201)

        print("\n── Auditoría de la fase ─────────────────────────────────────────────")

        from sqlalchemy import func, select

        from app.core.database import SessionLocal
        from app.domain.models import Auditoria, Notificacion

        with SessionLocal() as db:
            entidades = ("evento_riesgo", "kri", "seguimiento", "regla_notificacion")
            total = db.execute(
                select(func.count(Auditoria.id)).where(Auditoria.entidad.in_(entidades))
            ).scalar_one()
            acciones = sorted(
                a for (a,) in db.execute(
                    select(Auditoria.accion).where(Auditoria.entidad.in_(entidades)).distinct()
                ).all()
            )
            avisos_totales = db.execute(select(func.count(Notificacion.id))).scalar_one()
            sin_correo = db.execute(
                select(func.count(Notificacion.id)).where(
                    Notificacion.enviada_correo.is_(False)
                )
            ).scalar_one()

        verificar(
            "La pista de auditoría cubre eventos, indicadores y revisiones",
            total >= 10, f"{total} asientos · acciones: {', '.join(acciones)}",
        )
        verificar(
            "Los avisos quedan registrados aunque el correo esté deshabilitado",
            avisos_totales >= 6 and sin_correo == avisos_totales,
            f"{avisos_totales} avisos en bandeja, ninguno enviado por correo",
        )

        # ── Configuración del correo ─────────────────────────────────────────
        print("\n── El envío por correo se puede configurar y comprobar ─────────────")

        estado = cliente.get("/api/notificaciones/vigilancia", headers=auth).json()
        verificar(
            "El estado de vigilancia informa cómo está montado el correo",
            "correo" in estado,
        )

        r = cliente.post("/api/notificaciones/probar-correo", headers=auth, json={})
        verificar(
            "Con el correo apagado, la prueba lo dice en vez de fallar al enviar",
            r.status_code == 409, f"HTTP {r.status_code}",
        )

        # ── El servidor se configura desde la pantalla ────────────────────────
        SECRETA = "Buzon#Compartido2026"

        r = cliente.put("/api/notificaciones/correo", headers=auth, json={
            "habilitado": True, "servidor": "smtp.office365.com", "puerto": 587,
            "usuario": "svc-sgr@b89.io", "contrasena": SECRETA,
            "remitente": "riesgos@b89.io", "tls": True,
        })
        verificar("El servidor de correo se configura desde la pantalla",
                  r.status_code == 200, f"HTTP {r.status_code} {r.text[:80]}")
        verificar("La respuesta confirma que hay contraseña, sin devolverla",
                  r.json()["contrasena"] == {"configurada": True, "origen": "base",
                                             "ilegible": False})

        lectura = cliente.get("/api/notificaciones/correo", headers=auth)
        verificar(
            "La contraseña NO viaja al navegador, ni siquiera enmascarada",
            SECRETA not in lectura.text and "•" not in lectura.text,
            "devolver el largo real ya sería información",
        )

        from sqlalchemy import select as _select
        from app.core.database import SessionLocal as _Sesion
        from app.domain.models import Configuracion as _Cfg

        _db = _Sesion()
        guardada = _db.execute(
            _select(_Cfg).where(_Cfg.clave == "correo_contrasena")
        ).scalar_one().valor
        _db.close()

        verificar(
            "En la base de datos la contraseña está CIFRADA, no en claro",
            SECRETA not in guardada and guardada.startswith("cif$v1$"),
            "un respaldo de la base, por sí solo, no la entrega",
        )

        from app.core import secretos as _secretos

        verificar("Pero el sistema la puede recuperar para enviar",
                  _secretos.descifrar(guardada) == SECRETA)

        _antes = _secretos.settings.SECRET_KEY
        _secretos.settings.SECRET_KEY = "otra-pimienta-completamente-distinta-0123456789"
        try:
            _secretos.descifrar(guardada)
            ilegible = False
        except _secretos.SecretoIlegible:
            ilegible = True
        finally:
            _secretos.settings.SECRET_KEY = _antes
        verificar(
            "Con otra SECRET_KEY la contraseña deja de ser legible",
            ilegible,
            "hacen falta la base Y el archivo del servidor, y no suelen estar juntos",
        )

        estado = cliente.get("/api/notificaciones/vigilancia", headers=auth).json()
        verificar("El cambio surte efecto sin reiniciar el sistema",
                  estado["correo"]["servidor"] == "smtp.office365.com:587",
                  estado["correo"]["servidor"] or "—")
        verificar(
            "Y el resumen sigue sin filtrar la contraseña",
            SECRETA not in str(estado),
        )

        auditados = cliente.get("/api/auditoria", headers=auth,
                                params={"entidad": "configuracion", "tamano": 20}).json()["filas"]
        verificar(
            "El cambio queda en la pista de auditoría, sin el valor de la contraseña",
            SECRETA not in str(auditados)
            and any("correo" in str(a.get("descripcion", "")).lower()
                    for a in (auditados if isinstance(auditados, list)
                              else auditados.get("filas", []))),
            "interesa que se rotó y quién, nunca cuál era",
        )

        r = cliente.put("/api/notificaciones/correo", headers=auth, json={"contrasena": ""})
        verificar("Se puede borrar la contraseña guardada",
                  r.status_code == 200 and r.json()["contrasena"]["configurada"] is False)

        r = cliente.put("/api/notificaciones/correo", headers=auth, json={"puerto": 99999})
        verificar("Un puerto imposible se rechaza", r.status_code == 422)

        reglas = cliente.get("/api/notificaciones/reglas", headers=auth).json()
        objetivo = reglas[0]
        r = cliente.patch(
            f"/api/notificaciones/reglas/{objetivo['id']}", headers=auth,
            json={"destinatarios": ["riesgos@b89.io", "comite@b89.io"],
                  "notificar_responsable": False},
        )
        verificar(
            "Una regla puede dirigirse a un área y no a una persona",
            r.status_code == 200 and len(r.json()["destinatarios"]) == 2,
            "hace falta para las reglas que no tienen un responsable concreto",
        )

        r = cliente.patch(f"/api/notificaciones/reglas/{objetivo['id']}", headers=auth,
                          json={"destinatarios": [], "notificar_responsable": True})
        verificar("Y se puede volver a dejar en el responsable", r.status_code == 200)

        # ── Ninguna comprobación puede dejar la pantalla colgada ─────────────
        print("\n── Las comprobaciones de correo siempre responden ──────────────────")

        import time as _time
        from app.modules.notificaciones.service import _con_plazo as _plazo

        # El plazo se ejercita con un trabajo que SÍ lo supera. Es el único camino que importa
        # y es el que no se probaba: contra un servidor real el socket se rinde antes que el
        # plazo, así que la rama de vencimiento nunca corría. Escrito con
        # `with ThreadPoolExecutor(...)`, al salir del bloque se esperaba igual al hilo
        # abandonado y el plazo no servía de nada: el código parecía protegido y no lo estaba.
        _t0 = _time.monotonic()
        _r = _plazo(lambda: (_time.sleep(20), "terminó")[1], 2, lambda: "se agotó")
        _tardanza = _time.monotonic() - _t0
        verificar(
            "Un trabajo que supera el plazo se abandona, no se espera",
            _r == "se agotó" and _tardanza < 5,
            f"{_tardanza:.1f} s con un plazo de 2 s sobre un trabajo de 20 s",
        )
        verificar(
            "Y el camino normal sigue devolviendo su resultado",
            _plazo(lambda: "listo", 5, lambda: "no debería") == "listo",
        )

        # Se limpia el usuario: una prueba anterior borró su contraseña, y la comprobación
        # corta antes de conectar cuando hay usuario sin clave —con razón, pero acá lo que se
        # quiere medir es el plazo de red.
        cliente.put("/api/notificaciones/correo", headers=auth, json={
            "habilitado": True, "servidor": "10.255.255.1", "puerto": 587, "tls": True,
            "remitente": "sgr@b89.io", "usuario": "",
        })

        _t0 = _time.monotonic()
        r = cliente.post("/api/notificaciones/probar-conexion", headers=auth)
        _tarda = _time.monotonic() - _t0
        verificar(
            "Contra una dirección que descarta paquetes, la conexión responde igual",
            r.status_code == 200 and _tarda < 40,
            f"{_tarda:.0f} s",
        )
        verificar(
            "Y señala el cortafuegos como causa probable",
            any("cortafuegos" in p["detalle"] for p in r.json()["pasos"] if not p["ok"]),
            "descartar paquetes tarda; rechazarlos es inmediato",
        )

        _t0 = _time.monotonic()
        r = cliente.post("/api/notificaciones/probar-correo", headers=auth,
                         json={"destino": "prueba@b89.io"})
        _tarda = _time.monotonic() - _t0
        verificar(
            "El envío de prueba también tiene plazo y no cuelga la pantalla",
            r.status_code in (200, 502) and _tarda < 40,
            f"{_tarda:.0f} s",
        )

        cliente.put("/api/notificaciones/correo", headers=auth,
                    json={"habilitado": False, "servidor": "smtp.office365.com"})

        # ── Envío por Microsoft Graph ────────────────────────────────────────
        print("\n── El correo puede salir por Graph, sin SMTP ───────────────────────")

        import base64 as _b64, json as _js, urllib.parse as _up
        from app.modules.directorio import graph as _graph

        _enviados = []
        _consentido = {"mail": True}
        _real = _graph._pedir

        def _falso(url, **kw):
            camino = _up.urlsplit(url).path
            if camino.endswith("/oauth2/v2.0/token"):
                roles = list(_graph.PERMISOS_REQUERIDOS)
                if _consentido["mail"]:
                    roles.append(_graph.PERMISO_CORREO)
                def _b(d):
                    return _b64.urlsafe_b64encode(_js.dumps(d).encode()).decode().rstrip("=")
                return {"access_token": f"{_b({'alg': 'RS256'})}.{_b({'roles': roles})}.f",
                        "expires_in": 3600}
            if camino.endswith("/sendMail"):
                _enviados.append(kw.get("json_cuerpo"))
                return {}
            if "/users/" in camino:
                return {"id": "x", "mail": "sgr@b89.io", "displayName": "SGR"}
            raise AssertionError(url)

        # El secreto vive en el .env y la suite corre sin él. Se fija en memoria mientras dura
        # la prueba: sin secreto, la conexión con Entra figura incompleta y el envío por Graph
        # ni se intenta.
        from app.core.config import settings as _ajustes
        _secreto_previo = _ajustes.ENTRA_CLIENT_SECRET
        _ajustes.ENTRA_CLIENT_SECRET = "secreto-solo-para-esta-prueba"

        _graph._pedir = _falso
        try:
            cliente.put("/api/directorio/configuracion", headers=auth, json={
                "tenant_id": "inquilino", "client_id": "aplicacion", "grupo_id": "grupo",
            })
            r = cliente.put("/api/notificaciones/correo", headers=auth, json={
                "habilitado": True, "metodo": "graph", "remitente": "sgr@b89.io",
            })
            verificar(
                "El correo se puede enviar por Graph en vez de por SMTP",
                r.status_code == 200 and r.json()["metodo"] == "graph",
                "reutiliza la aplicación de Entra ID: sin servidor, puerto ni contraseña",
            )

            r = cliente.post("/api/notificaciones/probar-conexion", headers=auth).json()
            verificar(
                "La comprobación no pide servidor SMTP cuando se envía por Graph",
                r["conecta"] is True,
                " · ".join(p["paso"] for p in r["pasos"]),
            )

            r = cliente.post("/api/notificaciones/probar-correo", headers=auth,
                             json={"destino": "prueba@b89.io"})
            verificar(
                "Y el mensaje sale por Graph",
                r.status_code == 200 and len(_enviados) == 1,
                f"HTTP {r.status_code}",
            )
            verificar(
                "Sin guardar copia en Elementos enviados",
                _enviados and _enviados[0]["saveToSentItems"] is False,
                "son avisos automáticos: llenarían el buzón con copias que nadie lee",
            )

            _consentido["mail"] = False
            _graph.limpiar_cache()
            r = cliente.post("/api/notificaciones/probar-conexion", headers=auth).json()
            fallo = next((p for p in r["pasos"] if not p["ok"]), None)
            verificar(
                "Si falta Mail.Send, lo dice mirando el testigo y no el portal",
                fallo is not None and _graph.PERMISO_CORREO in fallo["detalle"],
                "el portal puede mostrarlo en verde y el testigo llegar sin él",
            )
        finally:
            _ajustes.ENTRA_CLIENT_SECRET = _secreto_previo
            _graph._pedir = _real
            _graph.limpiar_cache()
            cliente.put("/api/notificaciones/correo", headers=auth,
                        json={"metodo": "smtp", "habilitado": False})

        # ── El texto del aviso ───────────────────────────────────────────────
        print("\n── El texto del aviso se puede redactar ────────────────────────────")

        pv = next(x for x in reglas if x["disparador"] == "plan_vencido")
        vista = cliente.get(f"/api/notificaciones/reglas/{pv['id']}/plantilla",
                            headers=auth).json()
        verificar(
            "Cada regla dice qué texto envía y con qué variables se puede armar",
            vista["usa_texto_de_fabrica"] is True and len(vista["variables"]) >= 6,
            f"{len(vista['variables'])} variables",
        )
        verificar(
            "Y muestra la vista previa con datos de ejemplo, sin esperar a que dispare",
            "vencido hace" in vista["vista_previa"]["asunto"],
            vista["vista_previa"]["asunto"],
        )

        r = cliente.patch(f"/api/notificaciones/reglas/{pv['id']}", headers=auth, json={
            "asunto_plantilla": "[{entidad}] {codigo} vencido — requiere su acción",
            "cuerpo_plantilla": "Estimado(a) {responsable}:\n\nEl plan «{accion}» venció "
                                "el {fecha}, con {dias} día(s) de atraso.",
        })
        verificar("La entidad puede redactar el suyo", r.status_code == 200)
        verificar(
            "Y el sistema deja de usar el de fábrica para esa regla",
            r.json()["asunto_plantilla"] is not None,
        )

        r = cliente.patch(f"/api/notificaciones/reglas/{pv['id']}", headers=auth,
                          json={"cuerpo_plantilla": "Hola {responsble}, vence {fecha_limite}"})
        verificar(
            "Una variable mal escrita se rechaza AL GUARDAR, no al enviar",
            r.status_code == 422,
            "descubrirlo al enviar significa que ya salió en el correo de una jefatura",
        )

        r = cliente.patch(f"/api/notificaciones/reglas/{pv['id']}", headers=auth,
                          json={"asunto_plantilla": None, "cuerpo_plantilla": None})
        vuelta = cliente.get(f"/api/notificaciones/reglas/{pv['id']}/plantilla",
                             headers=auth).json()
        verificar(
            "Vaciando la plantilla se vuelve al texto de fábrica",
            vuelta["usa_texto_de_fabrica"] is True,
            "el de fábrica no se copia a la base, así mejora con cada versión",
        )

    print("\n" + "─" * 72)
    if fallos:
        print(f"  {len(fallos)} verificación(es) fallida(s) de {paso}:")
        for f in fallos:
            print(f"    · {f}")
        return 1
    print(f"  Las {paso} verificaciones de la Fase 3 pasaron.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
