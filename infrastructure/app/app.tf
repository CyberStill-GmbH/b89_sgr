# ─────────────────────────────────────────────────────────────────────────────
# Cómputo: ALB interno y una instancia EC2 (ARM) que ejecuta el contenedor.
#
# Por qué EC2 y no Fargate o Lambda: los dos exigen un rol de IAM para leer secretos, y este
# despliegue se hace sin permiso para crear roles. La instancia no tiene credenciales de AWS: la
# imagen y los secretos se los entrega desplegar.sh por un túnel, con la sesión del operador.
# ─────────────────────────────────────────────────────────────────────────────

# ── ALB interno ──────────────────────────────────────────────────────────────

resource "aws_lb" "sgr" {
  name                       = local.nombre
  internal                   = true
  load_balancer_type         = "application"
  subnets                    = aws_subnet.privada[*].id
  security_groups            = [aws_security_group.alb.id]
  drop_invalid_header_fields = true
  enable_deletion_protection = true
}

resource "aws_lb_target_group" "app" {
  name                 = "${local.nombre}-app"
  vpc_id               = aws_vpc.sgr.id
  target_type          = "instance"
  protocol             = "HTTP"
  port                 = 8000
  deregistration_delay = 30

  health_check {
    path                = "/api/estado"
    interval            = 30
    timeout             = 10
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_listener" "app" {
  load_balancer_arn = aws_lb.sgr.arn
  port              = local.origen_puerto
  protocol          = var.dominio_listo ? "HTTPS" : "HTTP"
  ssl_policy        = var.dominio_listo ? "ELBSecurityPolicy-TLS13-1-2-2021-06" : null
  certificate_arn   = local.certificado

  # Lo que no venga con nuestro dominio y con el token del WAF no llega a la aplicación.
  default_action {
    type = "fixed-response"

    fixed_response {
      content_type = "text/plain"
      status_code  = "403"
    }
  }
}

resource "aws_lb_listener_rule" "sgr" {
  listener_arn = aws_lb_listener.app.arn
  priority     = 10

  condition {
    host_header {
      values = [local.anfitrion]
    }
  }

  condition {
    http_header {
      http_header_name = local.token_waf_header
      values           = [random_password.token_waf.result]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}

resource "aws_lb_target_group_attachment" "app" {
  target_group_arn = aws_lb_target_group.app.arn
  target_id        = aws_instance.app.id
  port             = 8000
}

# ── Instancia ────────────────────────────────────────────────────────────────
# Es desechable: los datos están en RDS y EFS. Si se pierde, `terraform apply` crea otra y
# `desplegar.sh` la deja operativa.

data "aws_ssm_parameter" "ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_instance" "app" {
  ami                         = data.aws_ssm_parameter.ami.insecure_value
  instance_type               = var.instancia
  subnet_id                   = aws_subnet.publica[0].id
  vpc_security_group_ids      = [aws_security_group.app.id]
  associate_public_ip_address = true # Sustituye al NAT Gateway; no hay entrada desde internet.

  # No contiene secretos: solo instala Docker y monta el disco de evidencias.
  user_data = templatefile("${path.module}/arranque.sh.tftpl", {
    efs    = aws_efs_file_system.datos.id
    acceso = aws_efs_access_point.datos.id
  })
  user_data_replace_on_change = true

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1 # El contenedor no alcanza el servicio de metadatos.
  }

  credit_specification {
    cpu_credits = "standard" # «unlimited» puede generar cargos extra.
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 12
    encrypted   = true
  }

  tags = { Name = local.nombre }

  lifecycle {
    ignore_changes = [ami] # Actualizar el sistema es una decisión: ver README, «Parchear».
  }

  depends_on = [aws_efs_mount_target.datos, aws_efs_file_system_policy.datos, aws_route_table_association.publica]
}
