output "servidores_de_nombres" {
  description = "Los cuatro registros NS que hay que crear en Cloudflare para «sgr» (DNS only)."
  value       = aws_route53_zone.sgr.name_servers
}

output "repositorio_ecr" {
  description = "Destino de las imágenes."
  value       = aws_ecr_repository.app.repository_url
}
