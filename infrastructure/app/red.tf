# ─────────────────────────────────────────────────────────────────────────────
# Red: VPC propia, separada de la del SOC.
#
#   públicas  → la instancia de aplicación. Sale directo a internet, sin NAT Gateway (que costaría
#               más que todo el cómputo). Tiene IP pública pero ninguna entrada desde internet.
#   privadas  → ALB interno, RDS, Redis y EFS. Sin ruta de salida.
# ─────────────────────────────────────────────────────────────────────────────

locals {
  nombre = "sgr-prod"
  zonas  = slice(data.aws_availability_zones.disponibles.names, 0, 2)
}

data "aws_availability_zones" "disponibles" {
  state = "available"

  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

#trivy:ignore:AWS-0178 Sin flow logs: el tráfico de entrada ya queda en los registros del WAF.
resource "aws_vpc" "sgr" {
  cidr_block           = var.cidr_vpc
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = local.nombre }
}

# El grupo por defecto se deja sin reglas: nada puede apoyarse en él por descuido.
resource "aws_default_security_group" "vacio" {
  vpc_id = aws_vpc.sgr.id
}

# CloudFront VPC origins lo exige aunque el tráfico hacia el ALB no pase por él.
resource "aws_internet_gateway" "sgr" {
  vpc_id = aws_vpc.sgr.id

  tags = { Name = local.nombre }
}

resource "aws_subnet" "publica" {
  count = 2

  vpc_id            = aws_vpc.sgr.id
  availability_zone = local.zonas[count.index]
  cidr_block        = cidrsubnet(var.cidr_vpc, 2, count.index)

  tags = { Name = "${local.nombre}-publica-${local.zonas[count.index]}" }
}

resource "aws_subnet" "privada" {
  count = 2

  vpc_id            = aws_vpc.sgr.id
  availability_zone = local.zonas[count.index]
  cidr_block        = cidrsubnet(var.cidr_vpc, 2, count.index + 2)

  tags = { Name = "${local.nombre}-privada-${local.zonas[count.index]}" }
}

resource "aws_route_table" "publica" {
  vpc_id = aws_vpc.sgr.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.sgr.id
  }

  tags = { Name = "${local.nombre}-publica" }
}

resource "aws_route_table_association" "publica" {
  count = 2

  subnet_id      = aws_subnet.publica[count.index].id
  route_table_id = aws_route_table.publica.id
}

resource "aws_route_table" "privada" {
  vpc_id = aws_vpc.sgr.id

  tags = { Name = "${local.nombre}-privada" }
}

resource "aws_route_table_association" "privada" {
  count = 2

  subnet_id      = aws_subnet.privada[count.index].id
  route_table_id = aws_route_table.privada.id
}

# ── Grupos de seguridad: CloudFront → ALB → app → (RDS | Redis | EFS) ────────────────

# Lo crea AWS junto con el VPC origin. Es más estricto que la lista de direcciones de CloudFront,
# que incluye las distribuciones de cualquier cliente.
data "aws_security_group" "vpc_origin" {
  vpc_id = aws_vpc.sgr.id
  name   = "CloudFront-VPCOrigins-Service-SG"

  depends_on = [aws_cloudfront_vpc_origin.alb]
}

resource "aws_security_group" "alb" {
  name        = "${local.nombre}-alb"
  description = "ALB interno: solo CloudFront"
  vpc_id      = aws_vpc.sgr.id
}

resource "aws_security_group" "app" {
  name        = "${local.nombre}-app"
  description = "SGR: ALB y tunel de administracion"
  vpc_id      = aws_vpc.sgr.id
}

resource "aws_security_group" "bd" {
  name        = "${local.nombre}-bd"
  description = "PostgreSQL: solo el SGR"
  vpc_id      = aws_vpc.sgr.id
}

resource "aws_security_group" "redis" {
  name        = "${local.nombre}-redis"
  description = "Redis: solo el SGR"
  vpc_id      = aws_vpc.sgr.id
}

resource "aws_security_group" "efs" {
  name        = "${local.nombre}-efs"
  description = "Evidencias: solo el SGR"
  vpc_id      = aws_vpc.sgr.id
}

resource "aws_vpc_security_group_ingress_rule" "alb_cloudfront" {
  security_group_id            = aws_security_group.alb.id
  description                  = "Solo desde el VPC origin de CloudFront"
  referenced_security_group_id = data.aws_security_group.vpc_origin.id
  ip_protocol                  = "tcp"
  from_port                    = local.origen_puerto
  to_port                      = local.origen_puerto
}

resource "aws_vpc_security_group_egress_rule" "alb_app" {
  security_group_id            = aws_security_group.alb.id
  description                  = "Hacia el SGR"
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

resource "aws_vpc_security_group_ingress_rule" "app_alb" {
  security_group_id            = aws_security_group.app.id
  description                  = "Desde el ALB"
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

#trivy:ignore:AWS-0104 Las direcciones de Microsoft Graph y ECR cambian; solo se abre 443.
resource "aws_vpc_security_group_egress_rule" "app_https" {
  security_group_id = aws_security_group.app.id
  description       = "HTTPS: ECR, paquetes del sistema y Microsoft Graph"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "app_bd" {
  security_group_id            = aws_security_group.app.id
  description                  = "PostgreSQL"
  referenced_security_group_id = aws_security_group.bd.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_vpc_security_group_egress_rule" "app_efs" {
  security_group_id            = aws_security_group.app.id
  description                  = "NFS"
  referenced_security_group_id = aws_security_group.efs.id
  ip_protocol                  = "tcp"
  from_port                    = 2049
  to_port                      = 2049
}

resource "aws_vpc_security_group_ingress_rule" "bd_app" {
  security_group_id            = aws_security_group.bd.id
  description                  = "PostgreSQL desde el SGR"
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_vpc_security_group_ingress_rule" "efs_app" {
  security_group_id            = aws_security_group.efs.id
  description                  = "NFS desde el SGR"
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 2049
  to_port                      = 2049
}

resource "aws_vpc_security_group_egress_rule" "app_redis" {
  security_group_id            = aws_security_group.app.id
  description                  = "Redis"
  referenced_security_group_id = aws_security_group.redis.id
  ip_protocol                  = "tcp"
  from_port                    = 6379
  to_port                      = 6379
}

resource "aws_vpc_security_group_ingress_rule" "redis_app" {
  security_group_id            = aws_security_group.redis.id
  description                  = "Redis desde el SGR"
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 6379
  to_port                      = 6379
}

#trivy:ignore:AWS-0104 Gmail no publica un rango fijo; solo se abre 587.
resource "aws_vpc_security_group_egress_rule" "app_smtp" {
  security_group_id = aws_security_group.app.id
  description       = "SMTP con STARTTLS hacia Gmail"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 587
  to_port           = 587
}

# ── Administración ───────────────────────────────────────────────────────────
# SSH solo por EC2 Instance Connect Endpoint: un túnel autenticado con tu sesión de AWS, sin
# puertos abiertos ni claves permanentes. No tiene costo.

resource "aws_security_group" "tunel" {
  name        = "${local.nombre}-tunel"
  description = "Endpoint de administracion: solo SSH hacia el SGR"
  vpc_id      = aws_vpc.sgr.id
}

resource "aws_vpc_security_group_egress_rule" "tunel_app" {
  security_group_id            = aws_security_group.tunel.id
  description                  = "SSH hacia el SGR"
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 22
  to_port                      = 22
}

resource "aws_vpc_security_group_ingress_rule" "app_tunel" {
  security_group_id            = aws_security_group.app.id
  description                  = "SSH desde el tunel"
  referenced_security_group_id = aws_security_group.tunel.id
  ip_protocol                  = "tcp"
  from_port                    = 22
  to_port                      = 22
}

resource "aws_ec2_instance_connect_endpoint" "sgr" {
  subnet_id          = aws_subnet.privada[0].id
  security_group_ids = [aws_security_group.tunel.id]
  preserve_client_ip = false

  tags = { Name = local.nombre }
}
