# ─────────────────────────────────────────────────────────────────────────────
# Lo que tiene que existir ANTES del primer despliegue: estado, registro de
# imágenes y zona DNS.
# ─────────────────────────────────────────────────────────────────────────────

# ── Estado de Terraform ──────────────────────────────────────────────────────
# Bucket propio: no se comparte ninguno de los b89-* existentes.

resource "aws_s3_bucket" "estado" {
  bucket = "sgr-tfstate-${var.cuenta_aws}"

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "estado" {
  bucket = aws_s3_bucket.estado.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "estado" {
  bucket = aws_s3_bucket.estado.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "estado" {
  bucket                  = aws_s3_bucket.estado.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "estado" {
  bucket = aws_s3_bucket.estado.id

  rule {
    id     = "versiones-antiguas"
    status = "Enabled"
    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 90
    }
  }

}

data "aws_iam_policy_document" "estado" {
  statement {
    sid       = "SoloTLS"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.estado.arn, "${aws_s3_bucket.estado.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "estado" {
  bucket = aws_s3_bucket.estado.id
  policy = data.aws_iam_policy_document.estado.json
}

# ── Imágenes ─────────────────────────────────────────────────────────────────

resource "aws_ecr_repository" "app" {
  name                 = "sgr"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name

  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Conservar las 10 últimas: alcanza para volver atrás"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 10 }
      action       = { type = "expire" }
    }]
  })
}

# ── DNS ──────────────────────────────────────────────────────────────────────
# b89.io vive en Cloudflare. Delegar solo el subdominio (como ya se hace con
# security.b89.io) evita tener aquí un token sobre el DNS corporativo.

resource "aws_route53_zone" "sgr" {
  name    = var.dominio
  comment = "SGR. Delegada desde Cloudflare."

  lifecycle {
    prevent_destroy = true
  }
}
