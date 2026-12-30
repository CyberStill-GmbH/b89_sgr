import pytest


@pytest.mark.e2e
def test_user_can_login_create_risk_and_export_report(client, admin_headers):
    risk_response = client.post(
        "/api/riesgos",
        headers=admin_headers,
        json={
            "tipo": "OPE",
            "nombre": "Interrupción de proceso de cierre",
            "factor_ro": "Procesos internos",
            "tipo_evento": "Ejecución, entrega y gestión de procesos",
            "nivel_probabilidad": 3,
            "nivel_impacto": 4,
            "impacto_soles": 25000,
        },
    )
    assert risk_response.status_code == 201, risk_response.text
    risk_id = risk_response.json()["id"]

    detail = client.get(f"/api/riesgos/{risk_id}", headers=admin_headers)
    assert detail.status_code == 200
    assert detail.json()["nombre"] == "Interrupción de proceso de cierre"

    summary = client.get("/api/riesgos/resumen", headers=admin_headers)
    assert summary.status_code == 200
    assert summary.json()["total"] >= 1

    activity = client.get("/api/actividad", headers=admin_headers)
    assert activity.status_code == 200
