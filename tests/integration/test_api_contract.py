import pytest


@pytest.mark.integration
def test_health_openapi_and_static_shell(client):
    health = client.get("/api/estado")
    assert health.status_code == 200
    assert health.json()["estado"] == "operativo"

    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    assert "/api/auth/ingresar" in paths
    assert "/api/riesgos" in paths
    assert any(path.startswith("/api/reportes/") for path in paths)

    shell = client.get("/")
    assert shell.status_code == 200
    assert "<html" in shell.text.lower()


@pytest.mark.integration
def test_every_business_router_is_mounted(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    expected_prefixes = {
        "/api/accesos", "/api/actividad", "/api/apariencia", "/api/apetito",
        "/api/asignaciones", "/api/auditoria", "/api/auth", "/api/admin",
        "/api/areas", "/api/catalogos", "/api/controles", "/api/directorio",
        "/api/eventos", "/api/evidencias", "/api/importacion", "/api/kris",
        "/api/mfa", "/api/notificaciones", "/api/perfiles", "/api/planes",
        "/api/proyectos", "/api/recuperacion", "/api/registros", "/api/reportes",
        "/api/riesgos", "/api/seguimiento", "/api/tareas",
    }
    missing = sorted(prefix for prefix in expected_prefixes if not any(
        path == prefix or path.startswith(prefix + "/") for path in paths
    ))
    assert not missing, f"Routers no montados: {missing}"


@pytest.mark.integration
def test_unauthenticated_api_rejects_private_data(client):
    response = client.get("/api/riesgos")
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


@pytest.mark.integration
def test_admin_can_read_and_create_risk_without_trusting_calculated_fields(
    client, admin_headers
):
    payload = {
        "tipo": "OPE",
        "nombre": "Riesgo de prueba automatizada",
        "factor_ro": "Procesos internos",
        "tipo_evento": "Ejecución, entrega y gestión de procesos",
        "nivel_probabilidad": 2,
        "nivel_impacto": 3,
        "score_inherente": 999,
    }
    created = client.post("/api/riesgos", headers=admin_headers, json=payload)
    assert created.status_code == 201, created.text
    assert created.json()["score_inherente"] != 999

    listed = client.get("/api/riesgos", headers=admin_headers)
    assert listed.status_code == 200
    assert any(row["id"] == created.json()["id"] for row in listed.json())


@pytest.mark.integration
def test_validation_errors_have_stable_user_facing_shape(client, admin_headers):
    response = client.post(
        "/api/riesgos",
        headers=admin_headers,
        json={"tipo": "OPE", "nombre": "x" * 100_000},
    )
    assert response.status_code == 422
    assert response.json()["error"] == "Revisa los datos enviados."
    assert response.json()["detalles"]
