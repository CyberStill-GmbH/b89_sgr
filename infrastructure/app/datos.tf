# ─────────────────────────────────────────────────────────────────────────────
# Datos: PostgreSQL (RDS), evidencias (EFS) y secretos (SSM Parameter Store).
# ─────────────────────────────────────────────────────────────────────────────

# ── Secretos ─────────────────────────────────────────────────────────────────
# Se generan durante el apply y se entregan por argumentos write-only (*_wo): no quedan en el
# estado, ni en el plan, ni en GitHub. Los internos van a SSM, que no cuesta; los que edita una
# persona, a Secrets Manager.

ephemeral "random_password" "bd" {
  length  = 40
  special = false # Va dentro de una URL.
}

ephemeral "random_password" "redis" {
  length  = 64
  special = false
}

# Relleno: Gmail solo acepta la contraseña de aplicación que genera Google.
ephemeral "random_password" "smtp" {
  length  = 32
  special = false
}

ephemeral "random_password" "secret_key" {
  length  = 64
  special = false
}

ephemeral "random_password" "admin" {
  length           = 24
  min_upper        = 2
  min_lower        = 2
  min_numeric      = 2
  min_special      = 2
  override_special = "#*-_"
}

# Pimienta de las contraseñas y clave de cifrado de credenciales. NO SE ROTA: cambiarla deja
# inservibles todas las contraseñas. Por eso su versión es fija y no se puede destruir.
resource "aws_ssm_parameter" "secret_key" {
  name             = "/sgr/prod/secret-key"
  description      = "SGR: SECRET_KEY. No rotar."
  type             = "SecureString"
  value_wo         = ephemeral.random_password.secret_key.result
  value_wo_version = 1

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_ssm_parameter" "database_url" {
  name        = "/sgr/prod/database-url"
  description = "SGR: conexión a PostgreSQL con verificación del certificado."
  type        = "SecureString"
  value_wo = join("", [
    "postgresql+psycopg://${aws_db_instance.sgr.username}:${ephemeral.random_password.bd.result}",
    "@${aws_db_instance.sgr.endpoint}/${aws_db_instance.sgr.db_name}",
    "?sslmode=verify-full&sslrootcert=/app/certs/rds-ca.pem",
  ])
  value_wo_version = var.version_clave_bd
}

resource "aws_ssm_parameter" "redis_url" {
  name             = "/sgr/prod/redis-url"
  description      = "SGR: conexión a Redis, con TLS."
  type             = "SecureString"
  value_wo         = "rediss://:${ephemeral.random_password.redis.result}@${aws_elasticache_replication_group.sgr.primary_endpoint_address}:6379/0"
  value_wo_version = var.version_clave_redis
}

# Las credenciales que administra una persona. Nacen con claves fuertes ya puestas y se editan en la
# consola de Secrets Manager; Terraform no las vuelve a escribir (la versión queda fija en 1).
#
#   ADMIN_USUARIO / ADMIN_CLAVE   primer ingreso; el sistema obliga a cambiar la clave.
#   SMTP_USER                     buzón que envía los avisos.
#   SMTP_PASSWORD                 solo para Gmail: su «contraseña de aplicación» (la da Google).
#   ENTRA_*                       aplicación de Microsoft Entra ID: ingreso y correo.
resource "aws_secretsmanager_secret" "credenciales" {
  name        = "sgr/prod/credenciales"
  description = "SGR: administrador inicial, Gmail y Entra ID. Se edita aqui."
}

resource "aws_secretsmanager_secret_version" "credenciales" {
  secret_id                = aws_secretsmanager_secret.credenciales.id
  secret_string_wo_version = 1

  secret_string_wo = jsonencode({
    ADMIN_USUARIO       = "admin"
    ADMIN_CLAVE         = ephemeral.random_password.admin.result
    SMTP_USER           = "REEMPLAZAR@gmail.com"
    SMTP_PASSWORD       = ephemeral.random_password.smtp.result
    ENTRA_TENANT_ID     = "REEMPLAZAR"
    ENTRA_CLIENT_ID     = "REEMPLAZAR"
    ENTRA_CLIENT_SECRET = "REEMPLAZAR"
  })
}

# ── PostgreSQL ───────────────────────────────────────────────────────────────

resource "aws_db_subnet_group" "sgr" {
  name       = local.nombre
  subnet_ids = aws_subnet.privada[*].id
}

resource "aws_db_parameter_group" "sgr" {
  name   = "${local.nombre}-pg17"
  family = "postgres17"

  parameter {
    name         = "rds.force_ssl"
    value        = "1"
    apply_method = "pending-reboot" # Es su valor de fábrica; así lo registra RDS.
  }

  parameter {
    name  = "log_min_duration_statement"
    value = "1000" # Deja constancia de las consultas de más de un segundo.
  }

  lifecycle {
    create_before_destroy = true
  }
}

#trivy:ignore:AWS-0133 Performance Insights no aporta a este tamaño; hay alarmas de CPU y disco.
#trivy:ignore:AWS-0176 La aplicación usa usuario y clave; la base no es alcanzable fuera de la VPC.
resource "aws_db_instance" "sgr" {
  identifier = local.nombre

  engine                      = "postgres"
  engine_version              = "17"
  instance_class              = var.bd_clase
  multi_az                    = var.bd_multi_az
  parameter_group_name        = aws_db_parameter_group.sgr.name
  auto_minor_version_upgrade  = true
  allow_major_version_upgrade = false

  db_name             = "sgr"
  username            = "sgr_admin"
  password_wo         = ephemeral.random_password.bd.result
  password_wo_version = var.version_clave_bd

  storage_type          = "gp3"
  allocated_storage     = 20
  max_allocated_storage = 50
  storage_encrypted     = true

  db_subnet_group_name   = aws_db_subnet_group.sgr.name
  vpc_security_group_ids = [aws_security_group.bd.id]
  publicly_accessible    = false
  ca_cert_identifier     = "rds-ca-rsa2048-g1"

  # Horarios en UTC: madrugada en Lima.
  backup_retention_period   = 14
  backup_window             = "07:00-07:30"
  maintenance_window        = "sun:08:00-sun:08:30"
  copy_tags_to_snapshot     = true
  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.nombre}-final"

  enabled_cloudwatch_logs_exports = ["postgresql"]

  depends_on = [aws_cloudwatch_log_group.bd]
}

# ── Redis (ElastiCache, motor Valkey) ────────────────────────────────────────
# Cola de correos, límite de intentos y caché. Si se cae, la aplicación sigue con la memoria del
# proceso y vuelve a encolar los avisos que quedaran sin enviar. Por eso un solo nodo y sin copias.

resource "aws_elasticache_subnet_group" "sgr" {
  name       = local.nombre
  subnet_ids = aws_subnet.privada[*].id
}

resource "aws_elasticache_replication_group" "sgr" {
  replication_group_id = local.nombre
  description          = "SGR: limite de intentos y cache"
  engine               = "valkey" # Compatible con Redis y 20 % más barato.
  engine_version       = "8.0"
  node_type            = var.redis_clase
  num_cache_clusters   = 1
  port                 = 6379

  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  auth_token_wo              = ephemeral.random_password.redis.result
  auth_token_wo_version      = var.version_clave_redis
  auth_token_update_strategy = "ROTATE"

  subnet_group_name  = aws_elasticache_subnet_group.sgr.name
  security_group_ids = [aws_security_group.redis.id]
  maintenance_window = "sun:08:30-sun:09:30"
  apply_immediately  = true
}

# ── Evidencias ───────────────────────────────────────────────────────────────
# EFS y no S3: la aplicación guarda los adjuntos como archivos, así no hay que modificarla.

resource "aws_efs_file_system" "datos" {
  creation_token  = local.nombre
  encrypted       = true
  throughput_mode = "elastic"

  lifecycle_policy {
    transition_to_ia = "AFTER_30_DAYS"
  }

  lifecycle_policy {
    transition_to_primary_storage_class = "AFTER_1_ACCESS"
  }

  tags = { Name = local.nombre }

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_efs_backup_policy" "datos" {
  file_system_id = aws_efs_file_system.datos.id

  backup_policy {
    status = "ENABLED" # Copia diaria, 35 días.
  }
}

resource "aws_efs_mount_target" "datos" {
  count = 2

  file_system_id  = aws_efs_file_system.datos.id
  subnet_id       = aws_subnet.privada[count.index].id
  security_groups = [aws_security_group.efs.id]
}

resource "aws_efs_access_point" "datos" {
  file_system_id = aws_efs_file_system.datos.id

  # El mismo usuario sin privilegios con el que corre el contenedor (ver Dockerfile).
  posix_user {
    uid = 10001
    gid = 10001
  }

  root_directory {
    path = "/sgr"

    creation_info {
      owner_uid   = 10001
      owner_gid   = 10001
      permissions = "0750"
    }
  }
}

# Solo por su punto de acceso, desde dentro de la VPC y cifrado. No hay rol que nombrar (la
# instancia no tiene credenciales); quién llega al puerto lo decide el grupo de seguridad.
data "aws_iam_policy_document" "efs" {
  statement {
    actions   = ["elasticfilesystem:ClientMount", "elasticfilesystem:ClientWrite"]
    resources = [aws_efs_file_system.datos.arn]

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    condition {
      test     = "StringEquals"
      variable = "elasticfilesystem:AccessPointArn"
      values   = [aws_efs_access_point.datos.arn]
    }

    condition {
      test     = "Bool"
      variable = "elasticfilesystem:AccessedViaMountTarget"
      values   = ["true"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["true"]
    }
  }
}

resource "aws_efs_file_system_policy" "datos" {
  file_system_id = aws_efs_file_system.datos.id
  policy         = data.aws_iam_policy_document.efs.json
}
