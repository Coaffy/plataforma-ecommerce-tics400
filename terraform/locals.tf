data "aws_caller_identity" "actual" {}

locals {
  cuenta = data.aws_caller_identity.actual.account_id

  # Estado normal vs estado de evento (Cyber).
  capacidad = {
    normal = {
      api_rate         = 50 # solicitudes por segundo por tienda
      api_burst        = 100
      techo_pago       = 5 # concurrencia reservada de pago = limite de la pasarela
      techo_sync_stock = 2
    }
    cyber = {
      api_rate         = 500
      api_burst        = 1000
      techo_pago       = 5 # la pasarela no escala con nosotros: el techo no cambia
      techo_sync_stock = 2
    }
  }
  cap = local.capacidad[var.perfil]

  # Roles: uno por componente, o el rol existente de la cuenta de laboratorio.
  crear_roles         = var.rol_existente_arn == null
  rol_coordinador_arn = local.crear_roles ? aws_iam_role.coordinador[0].arn : var.rol_existente_arn
  rol_api_gateway_arn = local.crear_roles ? aws_iam_role.api_gateway[0].arn : var.rol_existente_arn
  rol_lambda_arn = {
    for k in keys(local.lambdas) : k => local.crear_roles ? aws_iam_role.lambda[k].arn : var.rol_existente_arn
  }

  lambdas = {
    recibir_pedido   = "recibir-pedido"
    consultar_pedido = "consultar-pedido"
    stock            = "stock"
    pago             = "pago"
    notificacion     = "notificacion"
    sync_stock       = "sync-stock"
    exportar_eventos = "exportar-eventos"
  }
}

# Guardia: el workspace "aws" solo despliega en AWS real y los demas solo en Ministack.
# Evita que un apply con el estado equivocado destruya los recursos del otro entorno.
resource "terraform_data" "guardia_entorno" {
  input = terraform.workspace

  lifecycle {
    precondition {
      condition     = terraform.workspace == "aws" ? !var.use_ministack : var.use_ministack
      error_message = "Workspace y entorno no calzan. Ministack: workspace default con envs/ministack.tfvars. AWS real: workspace aws con envs/aws.tfvars (ver GUIA_INICIO.md)."
    }
  }
}
