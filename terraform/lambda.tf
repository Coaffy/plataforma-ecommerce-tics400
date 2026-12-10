# Empaquetado: cada carpeta de ../lambdas se comprime en un .zip.
data "archive_file" "zip" {
  for_each    = local.lambdas
  type        = "zip"
  source_dir  = "${path.module}/../lambdas/${each.key}"
  output_path = "${path.module}/.build/${each.key}.zip"
}

locals {
  # Todas las funciones menos recibir-pedido, que se define aparte porque necesita
  # el ARN del coordinador (y el coordinador necesita el ARN de estas).
  config_lambdas = {
    consultar_pedido = {
      timeout = 5
      techo   = null
      env     = merge({ TABLA_PEDIDOS = aws_dynamodb_table.pedidos.name }, local.env_tiendas)
    }
    stock = {
      timeout = 10
      techo   = null
      env     = tomap({ TABLA_STOCK = aws_dynamodb_table.stock.name })
    }
    pago = {
      timeout = 15
      techo   = local.cap.techo_pago
      env = tomap({
        PARAM_CLAVE_PASARELA = aws_ssm_parameter.clave_pasarela.name
        LATENCIA_PASARELA_MS = tostring(var.latencia_pasarela_ms)
      })
    }
    notificacion = {
      timeout = 15
      techo   = null
      env = tomap({
        TABLA_PEDIDOS         = aws_dynamodb_table.pedidos.name
        REMITENTE             = var.remitente
        WEBHOOK_URL           = var.webhook_url
        PARAM_SECRETO_WEBHOOK = aws_ssm_parameter.secreto_webhook.name
      })
    }
    sync_stock = {
      timeout = 30
      techo   = local.cap.techo_sync_stock
      env     = merge({ TABLA_STOCK = aws_dynamodb_table.stock.name }, local.env_tiendas)
    }
    exportar_eventos = {
      timeout = 30
      techo   = null
      env = tomap({
        BUCKET_LAKE  = aws_s3_bucket.lake.bucket
        PREFIJO_LAKE = local.prefijo_lake
      })
    }
  }
}

# Un log group por funcion, con retencion acotada (acota el costo de almacenamiento de logs).
resource "aws_cloudwatch_log_group" "lambda" {
  for_each          = local.lambdas
  name              = "/aws/lambda/${each.value}"
  retention_in_days = 14
}

resource "aws_lambda_function" "fn" {
  for_each = local.config_lambdas

  function_name    = local.lambdas[each.key]
  role             = local.rol_lambda_arn[each.key]
  runtime          = "python3.12"
  handler          = "app.handler"
  memory_size      = 256
  timeout          = each.value.timeout
  filename         = data.archive_file.zip[each.key].output_path
  source_code_hash = data.archive_file.zip[each.key].output_base64sha256

  # Concurrencia reservada = techo (no cuesta). null = sin techo.
  reserved_concurrent_executions = var.concurrencia_reservada ? each.value.techo : null

  environment {
    variables = each.value.env
  }

  depends_on = [aws_cloudwatch_log_group.lambda]
}

resource "aws_lambda_function" "recibir_pedido" {
  function_name    = local.lambdas["recibir_pedido"]
  role             = local.rol_lambda_arn["recibir_pedido"]
  runtime          = "python3.12"
  handler          = "app.handler"
  memory_size      = 256
  timeout          = 10
  filename         = data.archive_file.zip["recibir_pedido"].output_path
  source_code_hash = data.archive_file.zip["recibir_pedido"].output_base64sha256

  depends_on = [aws_cloudwatch_log_group.lambda]

  environment {
    variables = merge({
      TABLA_PEDIDOS     = aws_dynamodb_table.pedidos.name
      STATE_MACHINE_ARN = aws_sfn_state_machine.coordinador.arn
    }, local.env_tiendas)
  }
}

# En AWS real, durante el Cyber se agregaria concurrencia aprovisionada (1 a 2 instancias)
# solo a recibir-pedido, con un alias publicado:
#   resource "aws_lambda_provisioned_concurrency_config" "cyber" {
#     count                             = var.perfil == "cyber" ? 1 : 0
#     function_name                     = aws_lambda_function.recibir_pedido.function_name
#     qualifier                         = aws_lambda_alias.vivo.name
#     provisioned_concurrent_executions = 2
#   }
# Ministack no emula concurrencia aprovisionada, por eso queda comentado en la demo local.

# cola-sync-stock -> sync-stock (su unico consumidor)
resource "aws_lambda_event_source_mapping" "sync_stock" {
  event_source_arn = aws_sqs_queue.sync_stock.arn
  function_name    = aws_lambda_function.fn["sync_stock"].arn
  batch_size       = 10

  # Un mensaje malo no hace reprocesar el lote completo: la Lambda informa solo los fallidos.
  function_response_types = ["ReportBatchItemFailures"]

  # El rol debe tener permisos sobre la cola antes de crear la conexion.
  depends_on = [aws_iam_role_policy.lambda]
}

# API Gateway puede invocar recibir-pedido y consultar-pedido.
resource "aws_lambda_permission" "api_recibir" {
  statement_id  = "PermitirApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.recibir_pedido.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.pedidos.execution_arn}/*/POST/pedidos"
}

resource "aws_lambda_permission" "api_consultar" {
  statement_id  = "PermitirApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["consultar_pedido"].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.pedidos.execution_arn}/*/GET/pedidos/*"
}

# ---------- Coordinador (director de orquesta) ----------

locals {
  definicion_coordinador = templatefile("${path.module}/../statemachine/coordinador.asl.json.tpl", {
    fn_stock        = aws_lambda_function.fn["stock"].arn
    fn_pago         = aws_lambda_function.fn["pago"].arn
    fn_notificacion = aws_lambda_function.fn["notificacion"].arn
    tabla_pedidos   = aws_dynamodb_table.pedidos.name
  })

  # AWS informa el throttling de Lambda (techo de concurrencia) como Lambda.TooManyRequestsException.
  # Ministack lo informa como Lambda.Unknown, con TooManyRequestsException en la causa. Solo en
  # Ministack se agrega Lambda.Unknown al mismo Retry, para que el pedido espere su turno igual que en AWS.
  error_throttling = "\"Lambda.TooManyRequestsException\""
  definicion_final = (var.use_ministack
    ? replace(local.definicion_coordinador, local.error_throttling, "${local.error_throttling}, \"Lambda.Unknown\"")
  : local.definicion_coordinador)
}

resource "aws_sfn_state_machine" "coordinador" {
  name       = "coordinador-pedido"
  type       = "STANDARD"
  role_arn   = local.rol_coordinador_arn
  definition = local.definicion_final
}
