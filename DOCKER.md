# Despliegue Docker

El stack ejecuta la aplicación FastAPI y el frontend estático en el contenedor `app`, con
PostgreSQL para datos, Redis para caché y control de intentos, y volúmenes persistentes para
la base, Redis y adjuntos/configuración de apariencia.

## Preparación

1. Copia los valores de `.env.docker.example` a `.env`. Si ya tienes `.env`, conserva sus
   parámetros institucionales y agrega `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`,
   `DATABASE_URL`, `SECRET_KEY` y `APP_PORT`.
2. Cambia `POSTGRES_PASSWORD` y `SECRET_KEY` por valores largos, aleatorios y únicos. La
   contraseña de `DATABASE_URL` debe coincidir con `POSTGRES_PASSWORD`; codifica caracteres
   especiales de URI como `%40` para `@`.
3. Para un proxy con HTTPS, configura `COOKIE_SECURE=true` en `.env`.

## Arrancar

```powershell
docker compose -f compose.yml up --build -d
docker compose -f compose.yml ps
docker compose -f compose.yml logs -f app
```

La aplicación espera a que PostgreSQL y Redis estén saludables. Al arrancar crea o migra el
esquema y siembra catálogos y el administrador inicial. Publica la interfaz en
`http://localhost:8000` (o en el puerto definido por `APP_PORT`). Las evidencias quedan en el
volumen `sgr_data`; PostgreSQL y Redis tienen volúmenes separados.

## Parar y respaldar

```powershell
docker compose -f compose.yml down
docker compose -f compose.yml exec -T db pg_dump -U sgr sgr > sgr-backup.sql
```

`down` conserva los volúmenes. `down -v` los elimina junto con los datos persistentes.

## Pruebas en contenedor

```powershell
docker compose -f compose.test.yml run --build --rm test
```

El contenedor de pruebas usa SQLite y almacenamiento efímero. No monta `.env`, `datos/` ni los
volúmenes del stack de la aplicación.

GitHub Actions corre la suite dentro de Docker para Python 3.12, 3.13 y 3.14. CodeQL analiza
Python y los workflows; Gitleaks revisa el historial completo; Dependabot propone actualizaciones
para dependencias Python y Actions.
