from datetime import date, datetime, timezone

import pytest

from app.core import fechas, metodologia, security


@pytest.mark.unit
@pytest.mark.parametrize(
    ("source", "months", "expected"),
    [
        (date(2024, 1, 31), 1, date(2024, 2, 29)),
        (date(2025, 1, 31), 1, date(2025, 2, 28)),
        (date(2025, 11, 30), 3, date(2026, 2, 28)),
    ],
)
def test_sumar_meses_respeta_fin_de_mes(source, months, expected):
    assert fechas.sumar_meses(source, months) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    ("frequency", "expected"),
    [
        ("diaria", "2026-12-30"),
        ("semanal", "2026-W53"),
        ("trimestral", "2026-T4"),
        ("semestral", "2026-S2"),
        ("anual", "2026"),
        ("mensual", "2026-12"),
    ],
)
def test_periodo_de_es_estable_por_frecuencia(frequency, expected):
    assert fechas.periodo_de(date(2026, 12, 30), frequency) == expected


@pytest.mark.unit
def test_metodologia_rechaza_escalas_no_monotonas():
    escala = [
        {"etiqueta": f"Nivel {n}", "factor": factor}
        for n, factor in enumerate((1, 2, 2, 8, 16), start=1)
    ]
    errores = metodologia.validar_escala(escala, "probabilidad")
    assert any("deben crecer" in error for error in errores)


@pytest.mark.unit
def test_motor_calcula_factores_y_clasifica_limites():
    assert metodologia.factor_probabilidad(5) == 32
    assert metodologia.factor_impacto(5) == 26
    assert metodologia.criticidad(832) == "Muy alto"


@pytest.mark.unit
def test_password_hash_roundtrip_y_rechazo_de_hash_malformado():
    stored = security.hashear_clave("RiesgoSeguro-2026#")
    assert stored.startswith("pbkdf2_sha256_hmac$")
    assert security.verificar_clave("RiesgoSeguro-2026#", stored)
    assert not security.verificar_clave("incorrecta", stored)
    assert not security.verificar_clave("anything", "not-a-hash")


@pytest.mark.unit
def test_huella_token_no_es_el_token_y_es_determinista():
    token = security.generar_token()
    assert token
    assert security.huella_token(token) != token
    assert security.huella_token(token) == security.huella_token(token)


@pytest.mark.unit
def test_conversion_utc_a_hora_entidad():
    utc = datetime(2026, 12, 30, 17, 0, tzinfo=timezone.utc)
    assert fechas.a_local(utc).hour == 12


@pytest.mark.unit
@pytest.mark.parametrize(
    ("confiable", "esperada"),
    [(True, "198.51.100.7"), (False, "10.90.0.130")],
)
def test_origen_real_detras_de_cloudfront_y_alb(monkeypatch, confiable, esperada):
    """Con dos saltos se toma la IP que añadió CloudFront, no la que envía el cliente."""
    import asyncio

    from app.core import red

    monkeypatch.setattr(red.settings, "PROXY_CONFIABLE", confiable)
    monkeypatch.setattr(red.settings, "PROXY_SALTOS_CONFIABLES", 2)
    visto = {}

    async def app(scope, _receive, _send):
        visto["ip"] = scope["client"][0]

    scope = {
        "type": "http",
        "client": ("10.90.0.130", 4321),
        "headers": [(b"x-forwarded-for", b"1.2.3.4, 198.51.100.7, 10.90.0.140")],
    }
    asyncio.run(red.OrigenReal(app)(scope, None, None))
    assert visto["ip"] == esperada
