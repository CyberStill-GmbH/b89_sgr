# Estrategia de pruebas

Las pruebas se organizan en `unit`, `integration` y `e2e` mediante marcadores pytest.
Todas usan una SQLite temporal y una carpeta temporal de evidencias; nunca deben apuntar a
`.env`, `datos/` ni al servidor de una entidad.

## Cobertura por capas

- `unit/`: fechas, metodología y seguridad criptográfica sin servicios externos.
- `integration/`: contrato OpenAPI, montaje de routers, autenticación, validación y persistencia.
- `e2e/`: recorrido de usuario desde sesión hasta consulta de matriz y tablero.
- `legacy/test_existing_workflows.py` ejecuta cada `scripts/prueba_*.py` en un proceso
  independiente con SQLite y evidencias temporales. Ese puente conserva cobertura de dominio
  mientras los casos se convierten a pytest nativo. `scripts/pentest.py` y `pentest/` se excluyen
  del repositorio público y de CI por decisión del propietario.

## Comandos

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -m unit
python -m pytest -m integration
python -m pytest -m e2e
python -m pytest --cov=app --cov-report=term-missing --cov-report=xml
```
