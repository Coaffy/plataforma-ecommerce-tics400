terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }
}

# Todo apunta a Ministack (emulador local de AWS) en localhost:4566.
# Se usa el provider oficial de AWS: Ministack responde las mismas APIs.
provider "aws" {
  region = var.region

  # Credenciales de prueba: Ministack no las valida.
  access_key = "test"
  secret_key = "test"

  s3_use_path_style           = true
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = false # Glue y Athena necesitan la cuenta en sus ARN

  dynamic "endpoints" {
    for_each = [var.ministack_endpoint]
    content {
      apigateway    = endpoints.value
      athena        = endpoints.value
      glue          = endpoints.value
      dynamodb      = endpoints.value
      iam           = endpoints.value
      lambda        = endpoints.value
      logs          = endpoints.value
      s3            = endpoints.value
      ses           = endpoints.value
      sqs           = endpoints.value
      ssm           = endpoints.value
      stepfunctions = endpoints.value
      sts           = endpoints.value
    }
  }
}
