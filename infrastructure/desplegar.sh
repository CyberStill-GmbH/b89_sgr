#!/usr/bin/env bash
# Publica la versión actual del SGR en la instancia.
#
#   AWS_PROFILE=b89-sso ./infrastructure/desplegar.sh
#
# Construye la imagen ARM si aún no existe, la sube a ECR y entrega imagen y secretos a la instancia por un túnel
# privado. Los secretos se leen con TU sesión de AWS y viajan por SSH: no pasan por el disco local,
# por GitHub ni por el estado de Terraform. Si la versión nueva no responde, vuelve la anterior.
set -euo pipefail

CUENTA=061098277310
export AWS_REGION=us-east-1 AWS_PAGER="" MSYS_NO_PATHCONV=1
AWS=${AWS_CLI:-aws}
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
REGISTRO=$CUENTA.dkr.ecr.$AWS_REGION.amazonaws.com

# Unas claves caducadas en el entorno tendrían prioridad sobre el perfil.
[ -n "${AWS_PROFILE:-}" ] && unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN

actual=$("$AWS" sts get-caller-identity --query Account --output text | tr -d '\r')
[ "$actual" = "$CUENTA" ] || { echo "La sesión es de la cuenta $actual, no de B89 ($CUENTA)."; exit 1; }

# El túnel se firma con la hora local y caduca en 60 segundos.
desfase=$(($(date +%s) - $(date -d "$(curl -sI "https://sts.$AWS_REGION.amazonaws.com" | tr -d '\r' | sed -n 's/^[Dd]ate: //p')" +%s)))
[ "${desfase#-}" -lt 45 ] || { echo "El reloj del equipo difiere ${desfase#-} s de la hora real. Sincronízalo y repite."; exit 1; }

TMP=$(mktemp -d)
command -v cygpath >/dev/null && TMP=$(cygpath -m "$TMP")
trap 'rm -rf "$TMP"' EXIT

cd "$RAIZ"
APP=(app scripts run.py Dockerfile .dockerignore requirements.txt requirements-docker.txt infrastructure/certs)
[ -z "$(git status --porcelain -- "${APP[@]}")" ] ||
  { echo "Hay cambios sin confirmar en la aplicación: haz commit para saber qué se desplegó."; exit 1; }
VERSION=$(git log -1 --abbrev=12 --format=%h -- "${APP[@]}") # Último commit que cambió la aplicación.
IMAGEN=$REGISTRO/sgr:$VERSION

echo "▸ Imagen $VERSION"
# Configuración de Docker temporal: el token no queda guardado en el equipo (y el almacén de
# credenciales de Windows no lo admite, por su longitud).
DOCKER_HOST=${DOCKER_HOST:-$(docker context inspect --format '{{.Endpoints.docker.Host}}')}
mkdir "$TMP/docker"
token=$("$AWS" ecr get-login-password | tr -d '\r\n')
printf '{"auths":{"%s":{"auth":"%s"}}}' "$REGISTRO" \
  "$(printf 'AWS:%s' "$token" | base64 | tr -d '\r\n')" > "$TMP/docker/config.json"
export DOCKER_HOST DOCKER_CONFIG="$TMP/docker"
if ! docker manifest inspect "$IMAGEN" >/dev/null 2>&1; then
  docker buildx build --platform linux/arm64 --provenance=false --push -t "$IMAGEN" .
fi

echo "▸ Túnel"
salida() { terraform -chdir=infrastructure/app output -raw "$1"; }
INSTANCIA=$(salida instancia)
ANFITRION=$(salida anfitrion)

ssh-keygen -q -t ed25519 -N '' -f "$TMP/clave" # Efímera: AWS la acepta durante 60 segundos.

remoto() {
  "$AWS" ec2-instance-connect send-ssh-public-key --instance-id "$INSTANCIA" \
    --instance-os-user ec2-user --ssh-public-key "$(cat "$TMP/clave.pub")" >/dev/null
  ssh -o LogLevel=ERROR -i "$TMP/clave" -o IdentitiesOnly=yes -o ConnectTimeout=20 \
    -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$TMP/conocidos" \
    -o ProxyCommand="\"$AWS\" ec2-instance-connect open-tunnel --instance-id $INSTANCIA" \
    "ec2-user@$INSTANCIA" "$@"
}

parametro() { "$AWS" ssm get-parameter --name "/sgr/prod/$1" --with-decryption --query Parameter.Value --output text | tr -d '\r'; }

entorno() {
  cat <<FIN
HOST=0.0.0.0
PORT=8000
DOCS_HABILITADAS=false
COOKIE_SECURE=true
DIR_EVIDENCIAS=/app/datos/evidencias
REDIS_HABILITADO=true
PROXY_CONFIABLE=true
PROXY_SALTOS_CONFIABLES=2
RP_ID_WEBAUTHN=$ANFITRION
ORIGEN_WEBAUTHN=https://$ANFITRION
ENTRA_REDIRECT_URI=https://$ANFITRION/api/auth/entra/retorno
SECRET_KEY=$1
DATABASE_URL=$2
REDIS_URL=$3
FIN
  # Lo que siga en REEMPLAZAR no se entrega. El correo se activa solo cuando está completo: por
  # Microsoft 365 si hay conexión con Entra ID y, si no, por Gmail.
  "$AWS" secretsmanager get-secret-value --secret-id sgr/prod/credenciales --query SecretString --output text |
    tr -d '\r' | python -c '
import json, sys
c = {k: v for k, v in json.load(sys.stdin).items() if v and "REEMPLAZAR" not in v}
usuario, clave = c.pop("SMTP_USER", ""), c.pop("SMTP_PASSWORD", "")
if usuario and all(c.get("ENTRA_" + k) for k in ("TENANT_ID", "CLIENT_ID", "CLIENT_SECRET")):
    c.update(SMTP_ENABLED="true", CORREO_METODO="graph", SMTP_FROM=usuario)
elif usuario and len(clave.replace(" ", "")) == 16:  # Así son las contraseñas de aplicación de Google.
    c.update(SMTP_ENABLED="true", SMTP_HOST="smtp.gmail.com", SMTP_PORT="587",
             SMTP_USER=usuario, SMTP_PASSWORD=clave, SMTP_FROM=usuario)
sys.stdout.write("".join(f"{k}={v}\n" for k, v in c.items()))'
}

for i in $(seq 30); do
  remoto sudo test -f /opt/sgr/listo && break
  [ "$i" = 30 ] && { echo "La instancia no terminó de prepararse: revisa /var/log/cloud-init-output.log"; exit 1; }
  sleep 10
done

echo "▸ Secretos"
# En variables y no dentro de la tubería: así un fallo al leerlos detiene el despliegue.
SECRET_KEY=$(parametro secret-key); DATABASE_URL=$(parametro database-url); REDIS_URL=$(parametro redis-url)
ENTORNO=$(entorno "$SECRET_KEY" "$DATABASE_URL" "$REDIS_URL")
remoto sudo install -m 600 /dev/stdin /opt/sgr/entorno.nuevo <<<"$ENTORNO"

echo "▸ Despliegue"
"$AWS" ecr get-login-password | remoto sudo docker login --username AWS --password-stdin "$REGISTRO" >/dev/null
remoto sudo bash -s -- "$IMAGEN" "$REGISTRO" < infrastructure/remoto.sh
