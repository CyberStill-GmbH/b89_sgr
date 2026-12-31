output "url" {
  description = "Dirección del sistema."
  value       = "https://${local.anfitrion}"
}

output "anfitrion" {
  description = "Nombre público. Lo usa desplegar.sh para SSO y llaves de seguridad."
  value       = local.anfitrion
}

output "clave_inicial" {
  description = "Cómo leer el usuario y la clave del primer ingreso."
  value       = "aws secretsmanager get-secret-value --secret-id ${aws_secretsmanager_secret.credenciales.name} --query SecretString --output text"
}

output "instancia" {
  description = "La usa desplegar.sh."
  value       = aws_instance.app.id
}

output "correo_alertas_pendiente" {
  description = "Recordatorio."
  value       = "Confirma la suscripción en el correo que envía AWS; hasta entonces no llegan alarmas."
}
