# Runtime del backend y frontend estático del SGR.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system --gid 10001 sgr \
    && useradd --system --uid 10001 --gid sgr --home-dir /app --shell /usr/sbin/nologin sgr \
    && mkdir -p /app/datos/evidencias \
    && chown -R sgr:sgr /app

COPY requirements-docker.txt requirements.txt ./
# pip se retira tras instalar: en ejecución no se usa y arrastra su propia copia de setuptools.
RUN python -m pip install --no-cache-dir -r requirements-docker.txt \
    && python -m pip uninstall -y pip

COPY --chown=sgr:sgr app ./app
COPY --chown=sgr:sgr scripts ./scripts
COPY --chown=sgr:sgr run.py ./run.py
# CA de Amazon RDS (us-east-1): permite sslmode=verify-full contra la base gestionada.
COPY infrastructure/certs/rds-us-east-1.pem ./certs/rds-ca.pem

# Con el sistema de archivos raíz en solo lectura, /tmp es lo único escribible fuera de datos/.
# Declararlo aquí conserva sus permisos (1777) al montarlo como volumen.
VOLUME ["/tmp"]

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/api/estado', timeout=3).read()" || exit 1

CMD ["python", "run.py", "--no-browser"]
