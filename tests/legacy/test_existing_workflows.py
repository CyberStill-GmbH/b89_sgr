"""Puente pytest para ejecutar cada flujo existente con almacenamiento desechable.

Los guiones legacy usan TestClient y aserciones propias. Cada uno corre en proceso separado
con base y archivos temporales, evitando contaminación entre suites y datos del usuario.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted(
    path for path in (ROOT / "scripts").glob("prueba_*.py")
    if path.name != "pentest.py"
)


@pytest.mark.integration
@pytest.mark.legacy
@pytest.mark.parametrize("script", WORKFLOWS, ids=lambda path: path.stem)
def test_existing_domain_workflow(script: Path):
    """Preserva cobertura de negocio mientras los scripts se migran a pytest nativo."""
    tmp_path = ROOT / ".test-artifacts" / f"legacy-{script.stem}-{uuid4().hex}"
    tmp_path.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "DATABASE_URL": f"sqlite:///{(tmp_path / 'domain-test.db').as_posix()}",
            "DIR_EVIDENCIAS": str(tmp_path / "evidencias"),
            "SCHEDULER_ENABLED": "false",
            "REDIS_HABILITADO": "false",
            "SMTP_ENABLED": "false",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    if script.stem == "prueba_llaves":
        env["PROXY_CONFIABLE"] = "true"
        env["PROXY_SALTOS_CONFIABLES"] = "1"
    try:
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
        )
    finally:
        shutil.rmtree(tmp_path, ignore_errors=True)
    assert result.returncode == 0, (
        f"{script.name} falló (exit={result.returncode})\n"
        f"STDOUT:\n{result.stdout[-12000:]}\nSTDERR:\n{result.stderr[-12000:]}"
    )
