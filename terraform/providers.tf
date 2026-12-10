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

# Con use_ministack = true (por defecto) todo apunta a Ministack en localhost:4566.
# Con use_ministack = false se despliega en una cuenta real de AWS usando tus credenciales.
provider "aws" {
  region = var.region

  access_key = var.use_ministack ? "test" : null
  secret_key = var.use_ministack ? "test" : null

  s3_use_path_style           = var.use_ministack
  skip_credentials_validation = var.use_ministack
  skip_metadata_api_check     = var.use_ministack
  skip_requesting_account_id  = false # Glue y Athena necesitan la cuenta en sus ARN

  dynamic "endpoints" {
    for_each = var.use_ministack ? [var.ministack_endpoint] : []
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
