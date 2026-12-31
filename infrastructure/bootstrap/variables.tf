variable "cuenta_aws" {
  description = "Cuenta de B89. El provider se niega a operar en cualquier otra."
  type        = string
  default     = "061098277310"
}

variable "region" {
  description = "us-east-1: CloudFront exige aquí su certificado, y así el ALB usa el mismo."
  type        = string
  default     = "us-east-1"
}

variable "dominio" {
  description = "Subdominio del proyecto. Se crea como zona propia, delegada desde Cloudflare."
  type        = string
  default     = "sgr.b89.io"
}
