"""La cola contra un Redis de verdad. Se omiten si REDIS_PRUEBAS no indica uno."""
from __future__ import annotations

import os
import time

import pytest

URL = os.environ.get("REDIS_PRUEBAS")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="REDIS_PRUEBAS sin definir"),
]


@pytest.fixture
def cola(client, monkeypatch):
    """La cola encendida, vacía y con el correo habilitado pero interceptado."""
    from app.core import cola as modulo
    from app.core import redis_cliente
    from app.core.config import settings
    from app.modules.notificaciones import service

    monkeypatch.setattr(settings, "REDIS_HABILITADO", True)
    monkeypatch.setattr(settings, "REDIS_URL", URL)
    monkeypatch.setattr(redis_cliente, "_cliente", None)
    monkeypatch.setattr(redis_cliente, "_proximo_intento", 0.0)
    monkeypatch.setattr(modulo, "PAUSA_SEGUNDOS", 0.02)
    monkeypatch.setattr(service, "_correo_habilitado", lambda db: True)
    redis_cliente.cliente().delete(modulo.CLAVE)
    modulo.iniciar()
    yield modulo
    modulo.detener()
    redis_cliente.cliente().delete(modulo.CLAVE)
    monkeypatch.setattr(redis_cliente, "_cliente", None)


@pytest.fixture
def buzon(monkeypatch):
    """Sustituye el envío real. `fallos` indica cuántos intentos fallan antes de funcionar."""
    from app.modules.notificaciones import service

    estado = {"enviados": [], "fallos": 0}

    def enviar(destino, asunto, cuerpo, db=None, plazo=None):
        if estado["fallos"] > 0:
            estado["fallos"] -= 1
            return False, "servidor caído"
        estado["enviados"].append((destino, asunto, cuerpo))
        return True, None

    monkeypatch.setattr(service, "enviar_correo", enviar)
    return estado


def _esperar(condicion, segundos=8):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    return False


def _emitir(db):
    from app.modules.notificaciones import service

    return service.emitir(db, titulo="Plan vencido", mensaje="x", correo="a@example.com")


def _aviso(identificador):
    from app.core.database import SessionLocal
    from app.domain.models import Notificacion

    with SessionLocal() as db:
        return db.get(Notificacion, identificador)


def test_el_aviso_sale_solo_despues_de_confirmar(cola, buzon):
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        aviso = _emitir(db)
        with db.begin_nested():  # Un punto de guardado no cuenta como confirmación.
            pass
        time.sleep(0.3)
        assert buzon["enviados"] == []
        db.commit()
    assert _esperar(lambda: _aviso(aviso.id).enviada_correo)
    assert _aviso(aviso.id).error_envio is None
    assert len(buzon["enviados"]) == 1


def test_si_se_deshace_no_sale_nada(cola, buzon):
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        _emitir(db)
        db.rollback()
        db.commit()
    time.sleep(0.4)
    assert buzon["enviados"] == []


def test_reintenta_hasta_lograrlo(cola, buzon, monkeypatch):
    from app.core.database import SessionLocal

    monkeypatch.setattr(cola, "REINTENTO_MS", 50)
    buzon["fallos"] = 2
    with SessionLocal() as db:
        aviso = _emitir(db)
        db.commit()
    assert _esperar(lambda: _aviso(aviso.id).enviada_correo)


def test_abandona_tras_el_ultimo_intento_y_lo_anota(cola, buzon, monkeypatch):
    from app.core import redis_cliente
    from app.core.database import SessionLocal

    monkeypatch.setattr(cola, "REINTENTO_MS", 50)
    buzon["fallos"] = 99
    with SessionLocal() as db:
        aviso = _emitir(db)
        db.commit()
    assert _esperar(lambda: _aviso(aviso.id).error_envio == "servidor caído")
    assert _esperar(lambda: redis_cliente.cliente().xlen(cola.CLAVE) == 0)
    assert buzon["fallos"] == 99 - cola.INTENTOS


def test_recoge_lo_que_dejo_a_medias_un_proceso_muerto(cola, buzon, monkeypatch):
    from app.core import redis_cliente

    cola.detener()
    r = redis_cliente.cliente()
    cola._crear_grupo(r)
    monkeypatch.setattr(cola, "activa", lambda: True)
    assert cola.encolar("correo", {"destino": "a@example.com", "asunto": "s", "cuerpo": "c"})
    assert r.xreadgroup(cola.GRUPO, "proceso-muerto", {cola.CLAVE: ">"}, count=1)

    monkeypatch.setattr(cola, "REINTENTO_MS", 50)
    cola.iniciar()
    assert _esperar(lambda: len(buzon["enviados"]) == 1)


def test_el_contenido_va_cifrado_y_lo_caducado_no_se_envia(cola, buzon, monkeypatch):
    from app.core import redis_cliente

    cola.detener()
    monkeypatch.setattr(cola, "activa", lambda: True)
    datos = {"destino": "a@example.com", "asunto": "s", "cuerpo": "Temporal-123"}
    assert cola.encolar("correo", datos, vigencia=-1)
    assert "Temporal-123" not in str(redis_cliente.cliente().xrange(cola.CLAVE))

    cola.iniciar()
    assert _esperar(lambda: redis_cliente.cliente().xlen(cola.CLAVE) == 0)
    assert buzon["enviados"] == []


def test_recupera_los_avisos_si_redis_se_vacia(cola, buzon):
    from datetime import timedelta

    from app.core.database import SessionLocal, ahora
    from app.domain.models import Notificacion
    from app.modules.notificaciones import service

    with SessionLocal() as db:
        aviso = Notificacion(
            titulo="t", mensaje="m", criticidad="Informativa",
            destinatario_correo="a@example.com", error_envio=service.EN_COLA,
            creado_en=ahora() - timedelta(hours=2),
        )
        db.add(aviso)
        db.commit()
        assert service.reencolar_olvidados(db) == 1
    assert _esperar(lambda: _aviso(aviso.id).enviada_correo)


def test_sin_redis_se_envia_en_el_momento(client, buzon, monkeypatch):
    from app.core.database import SessionLocal
    from app.modules.notificaciones import service

    monkeypatch.setattr(service, "_correo_habilitado", lambda db: True)
    with SessionLocal() as db:
        aviso = _emitir(db)
        assert aviso.enviada_correo
        db.commit()
    assert len(buzon["enviados"]) == 1
