# ─────────────────────────────────────────────────────────────────────────────
# Borde: DNS, certificado, CloudFront y WAF.
# ─────────────────────────────────────────────────────────────────────────────

locals {
  propio        = var.dominio_listo ? 1 : 0
  anfitrion     = var.dominio_listo ? var.dominio : aws_cloudfront_distribution.sgr.domain_name
  certificado   = one(aws_acm_certificate_validation.sgr[*].certificate_arn)
  origen_puerto = var.dominio_listo ? 443 : 80
}

data "aws_route53_zone" "sgr" {
  count = local.propio

  name = var.dominio
}

# Un solo certificado para CloudFront y para el ALB: el tramo interno también va cifrado.
resource "aws_acm_certificate" "sgr" {
  count = local.propio

  domain_name       = var.dominio
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "validacion" {
  for_each = {
    for o in flatten(aws_acm_certificate.sgr[*].domain_validation_options) : o.domain_name => o
  }

  zone_id = data.aws_route53_zone.sgr[0].zone_id
  name    = each.value.resource_record_name
  type    = each.value.resource_record_type
  records = [each.value.resource_record_value]
  ttl     = 300
}

# Espera a que ACM lo emita. Si se queda aquí, falta la delegación NS.
resource "aws_acm_certificate_validation" "sgr" {
  count = local.propio

  certificate_arn         = aws_acm_certificate.sgr[0].arn
  validation_record_fqdns = [for r in aws_route53_record.validacion : r.fqdn]

  timeouts {
    create = "15m"
  }
}

resource "aws_route53_record" "sgr" {
  for_each = toset(var.dominio_listo ? ["A", "AAAA"] : [])

  zone_id = data.aws_route53_zone.sgr[0].zone_id
  name    = var.dominio
  type    = each.value

  alias {
    name                   = aws_cloudfront_distribution.sgr.domain_name
    zone_id                = aws_cloudfront_distribution.sgr.hosted_zone_id
    evaluate_target_health = false
  }
}

# ── CloudFront ───────────────────────────────────────────────────────────────

# AWS no deja modificar un VPC origin en uso: al cambiar el protocolo se crea otro, CloudFront pasa a
# usarlo y después se borra el anterior.
resource "terraform_data" "protocolo_origen" {
  input = var.dominio_listo ? "https-only" : "http-only"
}

resource "aws_cloudfront_vpc_origin" "alb" {
  vpc_origin_endpoint_config {
    name                   = "${local.nombre}-${terraform_data.protocolo_origen.output}"
    arn                    = aws_lb.sgr.arn
    http_port              = 80
    https_port             = 443
    origin_protocol_policy = terraform_data.protocolo_origen.output

    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }

  lifecycle {
    create_before_destroy = true
    replace_triggered_by  = [terraform_data.protocolo_origen]
  }

  depends_on = [aws_internet_gateway.sgr, aws_lb_listener.app]
}

data "aws_cloudfront_cache_policy" "sin_cache" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "todo" {
  name = "Managed-AllViewer"
}

# La aplicación solo envía HSTS si ve HTTPS en su tramo; aquí se envía siempre. El resto de cabeceras
# de seguridad las pone ella.
resource "aws_cloudfront_response_headers_policy" "hsts" {
  name = "${local.nombre}-hsts"

  security_headers_config {
    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = true
      override                   = true
    }
  }
}

#trivy:ignore:AWS-0010 El registro de accesos es el del WAF, que ve todas las peticiones.
resource "aws_cloudfront_distribution" "sgr" {
  comment         = "SGR"
  enabled         = true
  is_ipv6_enabled = true
  http_version    = "http2and3"
  aliases         = var.dominio_listo ? [var.dominio] : []
  web_acl_id      = aws_wafv2_web_acl.sgr.arn
  price_class     = "PriceClass_All" # La única que incluye los puntos de presencia de Sudamérica.

  origin {
    origin_id   = "alb"
    domain_name = aws_lb.sgr.dns_name

    vpc_origin_config {
      vpc_origin_id            = aws_cloudfront_vpc_origin.alb.id
      origin_read_timeout      = 60 # Los reportes consolidados tardan.
      origin_keepalive_timeout = 30
    }
  }

  # Sin caché: la API responde datos por usuario y la interfaz ya se revalida con ETag. Se reenvía
  # todo, incluido Host, que es lo que valida el certificado y la regla del ALB.
  default_cache_behavior {
    target_origin_id           = "alb"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = data.aws_cloudfront_cache_policy.sin_cache.id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.todo.id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.hsts.id
  }

  viewer_certificate {
    acm_certificate_arn            = local.certificado
    ssl_support_method             = var.dominio_listo ? "sni-only" : null
    minimum_protocol_version       = var.dominio_listo ? "TLSv1.2_2021" : null
    cloudfront_default_certificate = !var.dominio_listo
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }
}

# ── WAF ──────────────────────────────────────────────────────────────────────
# Misma política que el WAF del SOC (b89-soc-dev-alb). No se puede compartir el objeto: aquel es
# REGIONAL y CloudFront solo acepta los de ámbito CLOUDFRONT. Lo que sí se comparte es su lista
# negra: se lee la del SOC (sin modificarla) y se copia en cada `terraform apply`.

data "aws_wafv2_ip_set" "soc" {
  name  = "soc-blacklist"
  scope = "REGIONAL"
}

resource "aws_wafv2_ip_set" "lista_negra" {
  name               = "${local.nombre}-lista-negra-soc"
  description        = "Copia de soc-blacklist. La actualiza Terraform, no editar."
  scope              = "CLOUDFRONT"
  ip_address_version = "IPV4"
  addresses          = data.aws_wafv2_ip_set.soc.addresses
}

# Prueba de que una petición pasó por el WAF. Lo inserta el WAF y lo comprueba el ALB: si alguien
# desasocia el WAF o llega por otra vía, recibe un 403. Ninguno de los dos recursos admite
# argumentos write-only, así que este valor sí queda en el estado (cifrado y privado).
resource "random_password" "token_waf" {
  length  = 48
  special = false
}

locals {
  token_waf_nombre = "sgr-token"                            # Nombre en la regla del WAF...
  token_waf_header = "x-amzn-waf-${local.token_waf_nombre}" # ...al que AWS antepone este prefijo.
}

resource "aws_wafv2_web_acl" "sgr" {
  name        = local.nombre
  description = "SGR: politica equivalente a la del SOC"
  scope       = "CLOUDFRONT"

  # A lo que pasa todas las reglas, el WAF le añade el token que exige el ALB.
  default_action {
    allow {
      custom_request_handling {
        insert_header {
          name  = local.token_waf_nombre
          value = random_password.token_waf.result
        }
      }
    }
  }

  rule {
    name     = "lista-negra-soc"
    priority = 1

    action {
      block {}
    }

    statement {
      ip_set_reference_statement {
        arn = aws_wafv2_ip_set.lista_negra.arn
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "lista-negra-soc"
      sampled_requests_enabled   = true
    }
  }

  dynamic "rule" {
    for_each = {
      AWSManagedRulesAmazonIpReputationList = 2
      AWSManagedRulesKnownBadInputsRuleSet  = 3
      AWSManagedRulesCommonRuleSet          = 10
    }

    content {
      name     = rule.key
      priority = rule.value

      override_action {
        none {}
      }

      statement {
        managed_rule_group_statement {
          vendor_name = "AWS"
          name        = rule.key

          # Rechaza cuerpos de más de 8 KB: impediría adjuntar evidencias. Solo cuenta.
          dynamic "rule_action_override" {
            for_each = rule.key == "AWSManagedRulesCommonRuleSet" ? ["SizeRestrictions_BODY"] : []

            content {
              name = rule_action_override.value

              action_to_use {
                count {}
              }
            }
          }
        }
      }

      visibility_config {
        cloudwatch_metrics_enabled = true
        metric_name                = rule.key
        sampled_requests_enabled   = true
      }
    }
  }

  rule {
    name     = "limite-por-ip"
    priority = 11

    action {
      block {}
    }

    statement {
      rate_based_statement {
        limit                 = var.limite_por_ip
        evaluation_window_sec = 300
        aggregate_key_type    = "IP"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "limite-por-ip"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = local.nombre
    sampled_requests_enabled   = true
  }
}

resource "aws_wafv2_web_acl_logging_configuration" "sgr" {
  resource_arn            = aws_wafv2_web_acl.sgr.arn
  log_destination_configs = [aws_cloudwatch_log_group.waf.arn]

  # Las sesiones no se escriben en el registro.
  dynamic "redacted_fields" {
    for_each = ["cookie", "authorization"]

    content {
      single_header {
        name = redacted_fields.value
      }
    }
  }
}
