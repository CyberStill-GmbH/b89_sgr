terraform {
  # 1.11 introduce los argumentos write-only: los secretos no llegan al estado ni al plan.
  required_version = ">= 1.11, < 2.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }

  backend "s3" {
    bucket       = "sgr-tfstate-061098277310"
    key          = "app/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true # Bloqueo nativo de S3; ya no hace falta DynamoDB.
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.cuenta_aws]

  default_tags {
    tags = {
      project     = "sgr"
      environment = "prod"
      stack       = "app"
      managed-by  = "terraform"
    }
  }
}
