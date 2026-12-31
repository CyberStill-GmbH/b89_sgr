#!/bin/bash
# Se ejecuta EN la instancia; lo envía desplegar.sh. Cambia el contenedor y, si falla, lo revierte.
set -euo pipefail
imagen=$1
registro=$2

trap 'docker logout "$registro" >/dev/null 2>&1 || true' EXIT
docker pull -q "$imagen"

docker rm -f sgr-anterior >/dev/null 2>&1 || true
if docker inspect sgr >/dev/null 2>&1; then
  docker stop -t 30 sgr >/dev/null
  docker rename sgr sgr-anterior
fi

docker run -d --name sgr --restart unless-stopped \
  --env-file /opt/sgr/entorno.nuevo \
  --read-only --tmpfs /tmp:mode=1777,size=128m \
  --cap-drop ALL --security-opt no-new-privileges \
  --memory 700m --pids-limit 256 \
  -v /mnt/sgr:/app/datos -p 8000:8000 "$imagen" >/dev/null

for _ in $(seq 60); do
  if curl -fsS -m 5 http://127.0.0.1:8000/api/estado >/dev/null 2>&1; then
    docker rm sgr-anterior >/dev/null 2>&1 || true
    docker image prune -af >/dev/null
    rm -f /opt/sgr/entorno.nuevo
    echo "Desplegado: $imagen"
    docker logs sgr 2>&1 | grep -iE "redis|warning|error" | tail -5 || true
    exit 0
  fi
  sleep 2
done

echo "La versión nueva no responde. Últimas líneas:"
docker logs --tail 40 sgr 2>&1
docker rm -f sgr >/dev/null
rm -f /opt/sgr/entorno.nuevo
if docker inspect sgr-anterior >/dev/null 2>&1; then
  docker rename sgr-anterior sgr
  docker start sgr >/dev/null
  echo "Se restauró la versión anterior."
fi
exit 1
