# Composicion de la plataforma. Cada modulo es una capa:
#
#   datos        DynamoDB (pedidos con Stream, stock), S3 inventario, SQS + DLQ, SSM, SES
#   lambda_*     una Lambda con su rol, su log group y su concurrencia (modules/lambda_function)
#   coordinador  Step Functions: la saga del pedido
#   api          API Gateway: rutas, API key por tienda, plan de uso, integracion directa con SQS
#   analitica    capa 5: Stream -> exportar-eventos -> S3 lake -> Glue -> Athena, y rol-analista

locals {
  dir_lambdas = "${path.root}/../lambdas"
  dir_build   = "${path.root}/.build"
}

module "datos" {
  source = "./modules/datos"

  bucket_inventario   = var.bucket_inventario
  remitente           = var.remitente
  rol_api_gateway_arn = module.api.rol_arn
}

# ---------- Lambdas ----------

# Todas menos recibir-pedido, que va aparte porque necesita el ARN del coordinador
# (y el coordinador necesita el ARN de stock, pago y notificacion).
locals {
  lambdas = {
    consultar_pedido = {
      nombre  = "consultar-pedido"
      timeout = 5
      techo   = null
      env     = merge({ TABLA_PEDIDOS = module.datos.tabla_pedidos.nombre }, local.env_tiendas)
      permisos = [
        { Effect = "Allow", Action = ["dynamodb:GetItem"], Resource = module.datos.tabla_pedidos.arn },
      ]
    }
    stock = {
      nombre  = "stock"
      timeout = 10
      techo   = null
      env     = { TABLA_STOCK = module.datos.tabla_stock.nombre }
      permisos = [
        { Effect = "Allow", Action = ["dynamodb:UpdateItem"], Resource = module.datos.tabla_stock.arn },
      ]
    }
    pago = {
      nombre  = "pago"
      timeout = 15
      techo   = local.cap.techo_pago
      env = {
        PARAM_CLAVE_PASARELA = module.datos.param_clave_pasarela.nombre
        LATENCIA_PASARELA_MS = tostring(var.latencia_pasarela_ms)
      }
      permisos = [
        { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = module.datos.param_clave_pasarela.arn },
      ]
    }
    notificacion = {
      nombre  = "notificacion"
      timeout = 15
      techo   = null
      env = {
        TABLA_PEDIDOS         = module.datos.tabla_pedidos.nombre
        REMITENTE             = var.remitente
        WEBHOOK_URL           = var.webhook_url
        PARAM_SECRETO_WEBHOOK = module.datos.param_secreto_webhook.nombre
      }
      permisos = [
        { Effect = "Allow", Action = ["dynamodb:GetItem"], Resource = module.datos.tabla_pedidos.arn },
        {
          Effect    = "Allow"
          Action    = ["ses:SendEmail"]
          Resource  = module.datos.identidad_remitente_arn
          Condition = { StringEquals = { "ses:FromAddress" = var.remitente } }
        },
        { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = module.datos.param_secreto_webhook.arn },
      ]
    }
    sync_stock = {
      nombre  = "sync-stock"
      timeout = 30
      techo   = local.cap.techo_sync_stock
      env     = merge({ TABLA_STOCK = module.datos.tabla_stock.nombre }, local.env_tiendas)
      permisos = [
        {
          Effect   = "Allow"
          Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
          Resource = module.datos.cola_sync_stock.arn
        },
        { Effect = "Allow", Action = ["s3:GetObject"], Resource = "${module.datos.bucket_inventario.arn}/*" },
        { Effect = "Allow", Action = ["dynamodb:UpdateItem"], Resource = module.datos.tabla_stock.arn },
      ]
    }
  }
}

module "lambda" {
  source   = "./modules/lambda_function"
  for_each = local.lambdas

  nombre                 = each.value.nombre
  codigo                 = "${local.dir_lambdas}/${each.key}"
  dir_build              = local.dir_build
  timeout                = each.value.timeout
  concurrencia_reservada = var.concurrencia_reservada ? each.value.techo : null
  variables_entorno      = each.value.env
  permisos               = each.value.permisos
  rol_existente_arn      = var.rol_existente_arn
}

module "recibir_pedido" {
  source = "./modules/lambda_function"

  nombre            = "recibir-pedido"
  codigo            = "${local.dir_lambdas}/recibir_pedido"
  dir_build         = local.dir_build
  timeout           = 10
  rol_existente_arn = var.rol_existente_arn
  variables_entorno = merge({
    TABLA_PEDIDOS     = module.datos.tabla_pedidos.nombre
    STATE_MACHINE_ARN = module.coordinador.arn
  }, local.env_tiendas)
  permisos = [
    { Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:GetItem"], Resource = module.datos.tabla_pedidos.arn },
    { Effect = "Allow", Action = ["states:StartExecution"], Resource = module.coordinador.arn },
  ]
}

# En AWS real, durante el Cyber se agregaria concurrencia aprovisionada (1 a 2 instancias)
# solo a recibir-pedido, con un alias publicado:
#   resource "aws_lambda_provisioned_concurrency_config" "cyber" {
#     count                             = var.perfil == "cyber" ? 1 : 0
#     function_name                     = module.recibir_pedido.nombre
#     qualifier                         = aws_lambda_alias.vivo.name
#     provisioned_concurrent_executions = 2
#   }
# Ministack no emula concurrencia aprovisionada, por eso queda comentado en la demo local.

# cola-sync-stock -> sync-stock (su unico consumidor)
resource "aws_lambda_event_source_mapping" "sync_stock" {
  event_source_arn = module.datos.cola_sync_stock.arn
  function_name    = module.lambda["sync_stock"].arn
  batch_size       = 10

  # Un mensaje malo no hace reprocesar el lote completo: la Lambda informa solo los fallidos.
  function_response_types = ["ReportBatchItemFailures"]

  # El rol debe tener permisos sobre la cola antes de crear la conexion.
  depends_on = [module.lambda]
}

# ---------- Coordinador, API y analitica ----------

module "coordinador" {
  source = "./modules/coordinador"

  plantilla           = "${path.root}/../statemachine/coordinador.asl.json.tpl"
  fn_stock_arn        = module.lambda["stock"].arn
  fn_pago_arn         = module.lambda["pago"].arn
  fn_notificacion_arn = module.lambda["notificacion"].arn
  tabla_pedidos       = module.datos.tabla_pedidos
  use_ministack       = var.use_ministack
  rol_existente_arn   = var.rol_existente_arn
}

module "api" {
  source = "./modules/api"

  region            = var.region
  cuenta            = local.cuenta
  use_ministack     = var.use_ministack
  perfil            = var.perfil
  api_rate          = local.cap.api_rate
  api_burst         = local.cap.api_burst
  tiendas           = var.tiendas
  recibir_pedido    = { nombre = module.recibir_pedido.nombre, invoke_arn = module.recibir_pedido.invoke_arn }
  consultar_pedido  = { nombre = module.lambda["consultar_pedido"].nombre, invoke_arn = module.lambda["consultar_pedido"].invoke_arn }
  cola              = module.datos.cola_sync_stock
  rol_existente_arn = var.rol_existente_arn
}

module "analitica" {
  source = "./modules/analitica"

  bucket_lake             = var.bucket_lake
  stream_pedidos_arn      = module.datos.tabla_pedidos.stream_arn
  codigo_exportar_eventos = "${local.dir_lambdas}/exportar_eventos"
  dir_build               = local.dir_build
  region                  = var.region
  cuenta                  = local.cuenta
  rol_existente_arn       = var.rol_existente_arn
}
