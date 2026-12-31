"""
Vigilante periódico.

Un hilo en segundo plano que evalúa las reglas de notificación cada cierto tiempo, para
que los vencimientos se detecten sin que nadie tenga que abrir una pantalla. Es un hilo
simple y no un planificador externo a propósito: el sistema debe seguir siendo un
ejecutable local sin servicios que instalar.
"""
from __future__ import annotations

import logging
import threading

from app.core.config import settings
from app.core.database import SessionLocal

log = logging.getLogger("sgr.vigilante")

_detener = threading.Event()
_hilo: threading.Thread | None = None


def _ciclo() -> None:
    """Ejecuta la vigilancia y vuelve a dormir hasta el próximo intervalo."""
    from app.modules.actividad import service as actividad
    from app.modules.auth import service as auth
    from app.modules.notificaciones import service as notificaciones
    from app.modules.tareas import service as tareas

    intervalo = max(1, settings.SCHEDULER_INTERVAL_MIN) * 60

    # Primera pasada al arrancar, para que el tablero refleje el estado real de inmediato.
    while not _detener.is_set():
        db = SessionLocal()
        try:
            # Antes de evaluar los avisos: si el mes acaba de abrir, la ocurrencia de este
            # periodo tiene que existir para que el aviso de «tarea vencida» pueda verla.
            # Es idempotente, así que repetirlo cada intervalo no crea nada de más.
            nuevas = tareas.generar_ocurrencias(db)
            if nuevas:
                db.commit()
                log.info("Se generaron %s ocurrencia(s) de tareas periódicas.", len(nuevas))

            notificaciones.evaluar_reglas(db)
            olvidados = notificaciones.reencolar_olvidados(db)
            if olvidados:
                log.warning("Se recuperaron %s aviso(s) sin enviar.", olvidados)
            auth.purgar_sesiones_expiradas(db)
            # El registro de actividad crece rápido porque anota también las consultas
            borradas = actividad.purgar(db, settings.RETENCION_ACTIVIDAD_DIAS)
            if borradas:
                log.info("Se depuraron %s registro(s) de actividad antiguos.", borradas)

            # Los avisos leídos también se acumulan. La función existía desde el principio y
            # no estaba cableada: nadie la llamaba, así que la tabla crecía indefinidamente.
            # Es el mismo patrón que ya apareció con otros controles del sistema, y la razón
            # por la que conviene revisar periódicamente qué se definió y no se conectó.
            avisos = notificaciones.purgar_leidas(db, settings.RETENCION_AVISOS_DIAS)
            if avisos:
                log.info("Se depuraron %s aviso(s) leído(s) antiguos.", avisos)
        except Exception as exc:
            # Un fallo en la vigilancia no debe tumbar la aplicación.
            log.warning("La vigilancia periódica falló: %s", exc)
        finally:
            db.close()
        _detener.wait(intervalo)


def iniciar() -> None:
    global _hilo
    if not settings.SCHEDULER_ENABLED:
        log.info("Vigilancia periódica desactivada por configuración.")
        return
    if _hilo and _hilo.is_alive():
        return
    _detener.clear()
    _hilo = threading.Thread(target=_ciclo, name="sgr-vigilante", daemon=True)
    _hilo.start()
    log.info(
        "Vigilancia periódica activa, cada %s minuto(s).", settings.SCHEDULER_INTERVAL_MIN
    )


def detener() -> None:
    _detener.set()
    if _hilo and _hilo.is_alive():
        _hilo.join(timeout=5)


def activo() -> bool:
    return bool(_hilo and _hilo.is_alive())
