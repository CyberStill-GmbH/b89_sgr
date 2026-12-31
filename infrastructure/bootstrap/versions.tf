terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # En una cuenta nueva el bucket aún no existe: comenta este bloque, aplica, descoméntalo y
  # ejecuta `terraform init -migrate-state`.
  backend "s3" {
    bucket       = "sgr-tfstate-061098277310"
    key          = "bootstrap/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.cuenta_aws]

  default_tags {
    tags = {
      project    = "sgr"
      stack      = "bootstrap"
      managed-by = "terraform"
    }
  }
}
