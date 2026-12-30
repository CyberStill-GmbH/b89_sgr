"""Ejecuta las verificaciones de dominio con almacenamiento desechable."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SUITES = (
    ("prueba_humo.py", "Núcleo: acceso, permisos, catálogos y cálculo"),
    ("prueba_fase2.py", "Riesgos, controles y planes"),
    ("prueba_vinculos.py", "Encadenamiento riesgo → control → plan"),
    ("prueba_seguridad.py", "Valoración de riesgo de seguridad por activo"),
    ("prueba_fase3.py", "Eventos, indicadores, seguimiento y avisos"),
    ("prueba_calibracion.py", "Calibración metodológica"),
    ("prueba_apetito.py", "Apetito de pérdida"),
    ("prueba_fase5.py", "Reportes y exportación a Excel"),
    ("prueba_evidencias.py", "Carga y verificación de documentos"),
    ("prueba_accesos.py", "Roles y registro de actividad"),
    ("prueba_importacion.py", "Plantillas e importación"),
    ("prueba_gerencial.py", "Reporte gerencial en Word"),
    ("prueba_proyectos.py", "Cartera de proyectos"),
    ("prueba_tareas.py", "Tareas de planes y proyectos"),
    ("prueba_llaves.py", "Llaves de seguridad WebAuthn / FIDO2"),
    ("prueba_mfa.py", "Segundo factor de autenticación"),
    ("prueba_recuperacion.py", "Restablecimiento de contraseña"),
    ("prueba_asignaciones.py", "Responsables de gestión"),
    ("prueba_perfiles.py", "Perfiles y aprobaciones"),
    ("prueba_matriz_accesos.py", "Matriz de accesos y permisos temporales"),
    ("prueba_directorio.py", "Directorio corporativo"),
    ("prueba_registros.py", "Desestimación y retiro de registros"),
    ("prueba_apariencia.py", "Personalización de apariencia"),
    ("prueba_contrato.py", "Contrato entre interfaz y API"),
    ("demostracion.py", "Interfaz y datos de demostración"),
)


def main() -> int:
    print("\nVERIFICACIÓN DEL SISTEMA DE GESTIÓN DE RIESGOS\n")
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "SCHEDULER_ENABLED": "false",
            "REDIS_HABILITADO": "false",
            "SMTP_ENABLED": "false",
        }
    )

    artifacts = ROOT / ".test-artifacts" / "verificar"
    artifacts.mkdir(parents=True, exist_ok=True)
    total = 0
    failed: list[str] = []
    started = time.monotonic()

    for script, description in SUITES:
        isolated = artifacts / Path(script).stem
        if isolated.exists():
            shutil.rmtree(isolated)
        isolated.mkdir()
        env["DATABASE_URL"] = f"sqlite:///{(isolated / 'test.db').as_posix()}"
        env["DIR_EVIDENCIAS"] = str(isolated / "evidencias")
        print(f"  {description}")
        try:
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / script)],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                check=False,
            )
        except subprocess.TimeoutExpired:
            failed.append(script)
            print(f"    ✗ {script} excedió 300 segundos")
        else:
            output = result.stdout + result.stderr
            count = re.search(r"Las (\d+) (?:verificaciones|pruebas)", output)
            if result.returncode == 0 and count:
                total += int(count.group(1))
                print(f"    ✓ {count.group(1)} verificaciones")
            else:
                failed.append(script)
                print(f"    ✗ {script} no pasó")
                for line in output.splitlines():
                    if "✗" in line or "Error" in line or "Traceback" in line:
                        print(f"      {line.strip()[:180]}")
        finally:
            shutil.rmtree(isolated, ignore_errors=True)

    elapsed = time.monotonic() - started
    if failed:
        print(f"\nRESULTADO: {len(failed)} conjunto(s) con problemas: {', '.join(failed)}")
        return 1

    print(f"\nRESULTADO: las {total} verificaciones pasaron, en {elapsed:.0f} segundos.")
    print("La base y los adjuntos configurados en .env no fueron modificados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
