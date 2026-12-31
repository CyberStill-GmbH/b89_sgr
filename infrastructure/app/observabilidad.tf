# ─────────────────────────────────────────────────────────────────────────────
# Registros y alarmas. Las alarmas caben en las diez gratuitas.
# El registro de la aplicación se queda en la instancia: enviarlo a CloudWatch exige un rol.
# ─────────────────────────────────────────────────────────────────────────────

#trivy:ignore:AWS-0017 Cifrados con la clave de CloudWatch; una propia cuesta 1 USD/mes.
resource "aws_cloudwatch_log_group" "bd" {
  name              = "/aws/rds/instance/${local.nombre}/postgresql"
  retention_in_days = 30
}

#trivy:ignore:AWS-0017
resource "aws_cloudwatch_log_group" "waf" {
  name              = "aws-waf-logs-${local.nombre}" # WAF exige este prefijo.
  retention_in_days = 90
}

#trivy:ignore:AWS-0095 CloudWatch no puede publicar con la clave administrada de SNS; no viajan datos.
#trivy:ignore:AWS-0136
resource "aws_sns_topic" "alertas" {
  name = "${local.nombre}-alertas"
}

resource "aws_sns_topic_subscription" "correo" {
  topic_arn = aws_sns_topic.alertas.arn
  protocol  = "email"
  endpoint  = var.correo_alertas
}

locals {
  alarmas = {
    sin-servicio = {
      descripcion = "El SGR no responde"
      espacio     = "AWS/ApplicationELB"
      metrica     = "HealthyHostCount"
      estadistica = "Minimum"
      comparacion = "LessThanThreshold"
      umbral      = 1
      periodos    = 5
      periodo     = 60
      sin_datos   = "breaching"
      dimensiones = {
        LoadBalancer = aws_lb.sgr.arn_suffix
        TargetGroup  = aws_lb_target_group.app.arn_suffix
      }
    }
    errores-5xx = {
      descripcion = "Más de 10 errores internos en 5 minutos"
      espacio     = "AWS/ApplicationELB"
      metrica     = "HTTPCode_Target_5XX_Count"
      estadistica = "Sum"
      comparacion = "GreaterThanThreshold"
      umbral      = 10
      periodos    = 1
      periodo     = 300
      sin_datos   = "notBreaching"
      dimensiones = { LoadBalancer = aws_lb.sgr.arn_suffix }
    }
    bd-disco = {
      descripcion = "Menos de 2 GB libres en la base"
      espacio     = "AWS/RDS"
      metrica     = "FreeStorageSpace"
      estadistica = "Minimum"
      comparacion = "LessThanThreshold"
      umbral      = 2147483648
      periodos    = 1
      periodo     = 300
      sin_datos   = "missing"
      dimensiones = { DBInstanceIdentifier = aws_db_instance.sgr.identifier }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "sgr" {
  for_each = local.alarmas

  alarm_name          = "${local.nombre}-${each.key}"
  alarm_description   = each.value.descripcion
  namespace           = each.value.espacio
  metric_name         = each.value.metrica
  statistic           = each.value.estadistica
  comparison_operator = each.value.comparacion
  threshold           = each.value.umbral
  evaluation_periods  = each.value.periodos
  period              = each.value.periodo
  treat_missing_data  = each.value.sin_datos
  dimensions          = each.value.dimensiones
  alarm_actions       = [aws_sns_topic.alertas.arn]
  ok_actions          = [aws_sns_topic.alertas.arn]
}
