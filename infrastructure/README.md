# Infraestructura del SGR en AWS

Terraform y guiones para operar el SGR en la cuenta de B89 (`us-east-1`).

![Arquitectura](docs/arquitectura.png)

- [Decisiones](#decisiones) · [Costo](#costo) · [Contenido](#contenido)
- [Puesta en marcha](#puesta-en-marcha) · [Desplegar una versión](#desplegar-una-versión) · [Secretos](#secretos) · [Dominio](#dominio)
- [Operación](#operación) · [Seguridad y CI](#seguridad-y-ci) · [Límites conocidos](#límites-conocidos)

## Decisiones

| Idea inicial | Qué se hizo | Motivo |
|---|---|---|
| Lambda | Una instancia EC2 `t4g.micro` con el contenedor | Lambda exige un rol de IAM, que no se puede crear en esta cuenta. Además, detrás de un ALB limita cada petición a 1 MB (las evidencias llegan a 20 MB) y no conserva los ingresos SSO y MFA a medias, que la aplicación guarda en memoria. Fargate también exige un rol. |
| RDS | RDS PostgreSQL 17 `db.t4g.micro` | Sin cambios. |
| ALB interno con CloudFront | Igual, unidos por un *VPC origin* | El ALB no tiene IP pública y solo acepta tráfico que haya aprobado el WAF (ver [Seguridad](#seguridad-y-ci)). |
| Reutilizar el WAF del SOC | WAF propio con la misma política y una copia de su lista negra | El del SOC es regional y CloudFront solo admite los globales. |
| Secretos en GitHub | Secrets Manager y Parameter Store | GitHub no necesita ninguna credencial de AWS. |
| Redis | ElastiCache (Valkey, compatible con Redis) | Lleva la cola de correos, el límite de intentos y la caché. |

La instancia está en una subred pública solo para salir a internet sin un NAT Gateway (unos 33 USD al
mes). Su grupo de seguridad no admite ninguna conexión desde internet.

## Costo

Estimación mensual en `us-east-1`, en USD y con poco tráfico:

| Servicio | USD/mes |
|---|---:|
| ALB | 17 |
| RDS (instancia y 20 GB) | 14 |
| EC2 (reservada a 1 año), disco e IP pública | 9 |
| WAF (web ACL y 5 reglas) | 10 |
| ElastiCache | 9 |
| Secretos, DNS, registros, EFS y ECR | 2 |
| **Total** | **≈ 61** |

La instancia `t4g.micro` tiene una reserva de 1 año, sin pago inicial, hasta el 31 de diciembre de 2027.
Se paga se use o no: cambiar `instancia` a otra familia haría perder el descuento. Reservar también RDS y
Redis bajaría el total a unos 55 USD. AWS no ofrece descuento anual para el ALB.

CloudFront queda dentro de su capa gratuita con el uso previsto. Lo que más movería la factura es
`bd_multi_az = true`, que añade unos 14 USD.

## Contenido

| Ruta | Qué es |
|---|---|
| [`bootstrap/`](bootstrap) | Bucket del estado, repositorio ECR y zona DNS. Se aplica una vez. |
| [`app/`](app) | Todo lo demás: `red`, `datos`, `app` (cómputo), `borde` (CloudFront y WAF) y `observabilidad`. |
| [`desplegar.sh`](desplegar.sh) | Construye la imagen y publica la versión. |
| [`remoto.sh`](remoto.sh) | Lo que `desplegar.sh` ejecuta en la instancia; revierte si la versión nueva falla. |
| [`certs/`](certs) | Certificado público de Amazon RDS, para verificar la conexión a la base. |

## Puesta en marcha

Hace falta Terraform ≥ 1.11, AWS CLI v2, Docker con buildx, Python y una sesión en la cuenta de B89.

```bash
aws sso login --profile b89-sso
export AWS_PROFILE=b89-sso

terraform -chdir=infrastructure/bootstrap init
terraform -chdir=infrastructure/bootstrap apply

cp infrastructure/app/terraform.tfvars.example infrastructure/app/terraform.tfvars   # edítalo
terraform -chdir=infrastructure/app init
terraform -chdir=infrastructure/app apply      # unos 15 minutos

./infrastructure/desplegar.sh
```

- En una cuenta nueva, el bucket del estado aún no existe: sigue la nota de `bootstrap/versions.tf`.
- Si ElastiCache falla con `InvalidCredentialsException` la primera vez, repite el `apply`: AWS estaba
  creando su rol de servicio.
- Si `aws` apunta a la CLI v1, indica la v2 con `AWS_CLI=/ruta/a/aws`.
- Si `desplegar.sh` avisa de un desfase del reloj, sincroniza la hora del equipo: la firma del túnel
  caduca en 60 segundos.
- Confirma el correo de suscripción de SNS; hasta entonces no llegan alarmas.

## Desplegar una versión

Haz commit y ejecuta `./infrastructure/desplegar.sh`. Solo construye la imagen si la aplicación cambió. El corte dura lo que tarda en arrancar la
aplicación, en torno a un minuto. Si la versión nueva no responde, vuelve la anterior.

Para volver a una versión publicada: `git checkout <commit>` y `./infrastructure/desplegar.sh`.

## Secretos

Las contraseñas se generan durante el `apply` y no quedan en el estado de Terraform. La excepción es el
token del WAF, porque ni el WAF ni el ALB admiten valores de solo escritura; el estado está cifrado y
no es público.

En la consola de Secrets Manager está lo que edita una persona, en `sgr/prod/credenciales`:

| Clave | Valor inicial | Qué hacer |
|---|---|---|
| `ADMIN_USUARIO`, `ADMIN_CLAVE` | `admin` y una clave generada | Primer ingreso; el sistema obliga a cambiarla. |
| `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID` | `REEMPLAZAR` | Identificadores de la aplicación en Entra ID. |
| `ENTRA_CLIENT_SECRET` | `REEMPLAZAR` | El **valor** del secreto de esa aplicación, no su identificador. |
| `SMTP_USER` | Relleno | Buzón que envía los avisos. |
| `SMTP_PASSWORD` | Relleno | Solo para Gmail: su [contraseña de aplicación](https://myaccount.google.com/apppasswords). |

Tras editarlo, aplica los cambios con `./infrastructure/desplegar.sh`. El correo se
activa por Microsoft 365 si están los tres datos de Entra ID (la aplicación necesita el permiso
`Mail.Send`) y, si no, por Gmail si hay una contraseña de aplicación.

Parameter Store guarda, en `/sgr/prod/*`, lo que gestiona Terraform. Para rotar la clave de la base o de
Redis, sube `version_clave_bd` o `version_clave_redis`, aplica y despliega.

> **`/sgr/prod/secret-key` no se rota.** Cambiarla inutiliza todas las contraseñas y los secretos
> cifrados en la base.

## Dominio

Con `dominio_listo = false` el sistema se publica en `*.cloudfront.net` y el tramo entre CloudFront y el
ALB va por HTTP, dentro de la red privada de AWS. Para usar `sgr.b89.io`:

1. En la zona `b89.io`, crea cuatro registros `NS` con nombre `sgr`. Los valores salen de
   `terraform -chdir=infrastructure/bootstrap output servidores_de_nombres`.
2. Comprueba que responden: `nslookup -type=NS sgr.b89.io 8.8.8.8`.
3. Pon `dominio_listo = true`, aplica y ejecuta `desplegar.sh`.

Terraform emite entonces el certificado y cifra también el tramo hasta el ALB. Hazlo antes de registrar
llaves de seguridad: quedan ligadas al dominio y no sirven en otro.

## Operación

**Entrar a la instancia y ver los registros**

```bash
aws ec2-instance-connect ssh --connection-type eice --os-user ec2-user \
  --instance-id "$(terraform -chdir=infrastructure/app output -raw instancia)"
sudo docker logs --tail 100 -f sgr
```

**Actualizar la lista negra del SOC.** Se copia en cada `terraform apply`; no hay sincronización
automática.

**Parchear el sistema operativo.** Se reemplaza la instancia por una con la imagen más reciente. Los
datos están en RDS y EFS.

```bash
terraform -chdir=infrastructure/app apply -replace=aws_instance.app
./infrastructure/desplegar.sh
```

**Restaurar.** RDS permite volver a cualquier momento de los últimos 14 días y AWS Backup guarda 35 días
de evidencias. Ambos restauran en un recurso nuevo, que hay que incorporar a Terraform. No se ha hecho
un simulacro de restauración.

**Cola de correos.** Los avisos y las contraseñas temporales que se piden por correo se envían en
segundo plano, con hasta 5 intentos separados por 3 minutos. Cada aviso muestra su resultado en la
bandeja. El motivo de un fallo sale en los registros: `sudo docker logs sgr | grep sgr.cola`. Si Redis no
está disponible, los correos se envían en el momento.

## Seguridad y CI

Nada llega a la aplicación sin pasar por el WAF. Lo garantizan dos controles independientes:

- **Red.** El ALB solo admite conexiones del grupo de seguridad que AWS asigna al *VPC origin*.
- **Token.** El WAF añade una cabecera secreta (`x-amzn-waf-sgr-token`) a cada petición que aprueba, y el
  ALB responde 403 si falta. Si alguien desasociara el WAF, el sitio dejaría de responder en lugar de
  quedar expuesto. Se rota con `terraform apply -replace=random_password.token_waf`, con unos segundos
  de corte.

[`infra.yml`](../.github/workflows/infra.yml) comprueba formato y validez de Terraform y ejecuta Trivy
sobre Terraform, los Dockerfile y la imagen. Un hallazgo alto o crítico bloquea el cambio; en la imagen,
solo si ya existe corrección. Las excepciones están justificadas junto a cada recurso y en
[`.trivyignore`](.trivyignore).

El CI no despliega. Hacerlo exigiría un rol de IAM para GitHub.

## Límites conocidos

- **Una sola instancia.** Si cae, el servicio se detiene hasta que se recupere o se reemplace. Escalar a
  dos exige antes sacar de la memoria los ingresos SSO y MFA pendientes.
- **Base en una sola zona.** Se corrige con `bd_multi_az = true`.
- **Los registros de la aplicación quedan en la instancia** y se pierden al reemplazarla: enviarlos a
  CloudWatch exige un rol. La auditoría funcional está en la base de datos.
