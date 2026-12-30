"""Infraestructura pytest aislada de cualquier instalación y datos locales."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest


# La configuración y el motor SQLAlchemy se construyen al importar la aplicación.
# Fijamos rutas temporales antes de cualquier import de app para no tocar datos reales.
_ARTIFACTS = Path(__file__).resolve().parents[1] / ".test-artifacts"
_ARTIFACTS.mkdir(exist_ok=True)
_ROOT = _ARTIFACTS / "runtime"
_ROOT.mkdir(exist_ok=True)
os.environ["DATABASE_URL"] = f"sqlite:///{(_ROOT / 'sgr-test.db').as_posix()}"
os.environ["DIR_EVIDENCIAS"] = str(_ROOT / "evidencias")
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["REDIS_HABILITADO"] = "false"
os.environ["SMTP_ENABLED"] = "false"
os.environ["ENTRA_CLIENT_SECRET"] = ""
os.environ["SECRET_KEY"] = "pytest-only-secret-key-never-use-outside-tests"
os.environ["REGISTRO_ACTIVIDAD"] = "true"


@pytest.fixture
def client():
    """Cliente FastAPI con esquema nuevo por prueba y almacenamiento temporal."""
    from fastapi.testclient import TestClient

    from app.domain import models as _models  # noqa: F401
    from app.core.database import Base, engine
    from app.main import app

    Base.metadata.drop_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def admin_headers(client):
    from app.core.config import settings

    from scripts._sesion import CLAVE_OPERATIVA

    response = client.post(
        "/api/auth/ingresar",
        json={"usuario": settings.ADMIN_USUARIO, "clave": settings.ADMIN_CLAVE},
    )
    assert response.status_code == 200, response.text
    token = response.json().get("token")
    assert token
    if response.json().get("debe_cambiar_clave"):
        headers = {"Authorization": f"Bearer {token}"}
        changed = client.post(
            "/api/auth/cambiar-clave",
            headers=headers,
            json={"clave_actual": settings.ADMIN_CLAVE, "clave_nueva": CLAVE_OPERATIVA},
        )
        assert changed.status_code == 200, changed.text
        response = client.post(
            "/api/auth/ingresar",
            json={"usuario": settings.ADMIN_USUARIO, "clave": CLAVE_OPERATIVA},
        )
        assert response.status_code == 200, response.text
        token = response.json().get("token")
        assert token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session", autouse=True)
def _remove_test_artifacts():
    yield
    try:
        from app.core.database import engine

        engine.dispose()
    except ImportError:
        pass
    shutil.rmtree(_ROOT, ignore_errors=True)
