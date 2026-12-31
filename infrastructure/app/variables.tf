# ── Obligatorias ─────────────────────────────────────────────────────────────

variable "correo_alertas" {
  description = "Destino de las alarmas. Va en terraform.tfvars, que no se versiona."
  type        = string
  sensitive   = true
}

# ── Entorno ──────────────────────────────────────────────────────────────────

variable "cuenta_aws" {
  description = "Cuenta de B89. El provider se niega a operar en cualquier otra."
  type        = string
  default     = "061098277310"
}

variable "region" {
  description = "Región única del despliegue."
  type        = string
  default     = "us-east-1"
}

variable "dominio" {
  description = "Dirección pública. La zona la crea el stack bootstrap."
  type        = string
  default     = "sgr.b89.io"
}

variable "dominio_listo" {
  description = <<-EOT
    true cuando la zona de var.dominio ya está delegada y AWS puede emitir el certificado. Con false,
    el sistema se publica en la dirección *.cloudfront.net y el tramo CloudFront → ALB va en HTTP
    dentro de la red privada de AWS, porque no hay certificado que presentar.
  EOT
  type        = bool
  default     = true
}

variable "cidr_vpc" {
  description = "Rango propio, sin solape con la VPC del SOC (10.89.0.0/24)."
  type        = string
  default     = "10.90.0.0/24"
}

# ── Tamaño: lo que mueve la factura ──────────────────────────────────────────

variable "instancia" {
  description = "Tipo de la instancia de aplicación (ARM). El SGR ocupa ~120 MB; micro tiene 1 GB."
  type        = string
  default     = "t4g.micro"
}

variable "bd_clase" {
  description = "Clase de la instancia RDS."
  type        = string
  default     = "db.t4g.micro"
}

variable "redis_clase" {
  description = "Clase del nodo de ElastiCache."
  type        = string
  default     = "cache.t4g.micro"
}

variable "bd_multi_az" {
  description = "Réplica síncrona en otra zona. Duplica el costo de la base."
  type        = bool
  default     = false
}

variable "limite_por_ip" {
  description = <<-EOT
    Peticiones por IP cada 5 minutos antes de que el WAF bloquee. Una oficina entera sale por una
    sola IP y cada carga de la interfaz pide decenas de archivos: bajarlo mucho bloquea a usuarios.
  EOT
  type        = number
  default     = 3000
}

# ── Rotación de claves ───────────────────────────────────────────────────────

variable "version_clave_bd" {
  description = "Rotar la contraseña de PostgreSQL = subir este número y desplegar."
  type        = number
  default     = 1
}

variable "version_clave_redis" {
  description = "Rotar la contraseña de Redis = subir este número y desplegar."
  type        = number
  default     = 1
}
