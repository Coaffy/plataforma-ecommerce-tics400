# Un rol por componente, cada uno con permisos sobre recursos puntuales.
# Si var.rol_existente_arn esta definido (cuentas de laboratorio), no se crea ningun rol de este archivo.

data "aws_iam_policy_document" "asume_lambda" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# Politica comun de logs (en vez de repetirla en cada rol).
resource "aws_iam_policy" "logs_comun" {
  count = local.crear_roles ? 1 : 0
  name  = "logs-comun"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "arn:aws:logs:${var.region}:${local.cuenta}:log-group:/aws/lambda/*"
    }]
  })
}

resource "aws_iam_role" "lambda" {
  for_each           = local.crear_roles ? local.lambdas : {}
  name               = "rol-${each.value}"
  assume_role_policy = data.aws_iam_policy_document.asume_lambda.json
}

resource "aws_iam_role_policy_attachment" "logs" {
  for_each   = local.crear_roles ? local.lambdas : {}
  role       = aws_iam_role.lambda[each.key].name
  policy_arn = aws_iam_policy.logs_comun[0].arn
}

locals {
  politicas_lambda = {
    recibir_pedido = [
      { Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:GetItem"], Resource = aws_dynamodb_table.pedidos.arn },
      { Effect = "Allow", Action = ["states:StartExecution"], Resource = aws_sfn_state_machine.coordinador.arn },
    ]
    consultar_pedido = [
      { Effect = "Allow", Action = ["dynamodb:GetItem"], Resource = aws_dynamodb_table.pedidos.arn },
    ]
    stock = [
      { Effect = "Allow", Action = ["dynamodb:UpdateItem"], Resource = aws_dynamodb_table.stock.arn },
    ]
    pago = [
      { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = aws_ssm_parameter.clave_pasarela.arn },
    ]
    notificacion = [
      { Effect = "Allow", Action = ["ses:SendEmail"], Resource = "*", Condition = { StringEquals = { "ses:FromAddress" = var.remitente } } },
      { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = aws_ssm_parameter.secreto_webhook.arn },
    ]
    sync_stock = [
      { Effect = "Allow", Action = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], Resource = aws_sqs_queue.sync_stock.arn },
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = "${aws_s3_bucket.inventario.arn}/*" },
      { Effect = "Allow", Action = ["dynamodb:UpdateItem"], Resource = aws_dynamodb_table.stock.arn },
    ]
    exportar_eventos = [
      {
        Effect   = "Allow"
        Action   = ["dynamodb:DescribeStream", "dynamodb:GetRecords", "dynamodb:GetShardIterator"]
        Resource = aws_dynamodb_table.pedidos.stream_arn
      },
      # dynamodb:ListStreams no admite permisos por recurso: AWS exige Resource = "*".
      # Solo lista ARNs de streams; no da acceso a ningun dato.
      { Effect = "Allow", Action = ["dynamodb:ListStreams"], Resource = "*" },
      { Effect = "Allow", Action = ["s3:PutObject"], Resource = "${aws_s3_bucket.lake.arn}/${local.prefijo_lake}/*" },
    ]
  }
}

resource "aws_iam_role_policy" "lambda" {
  for_each = local.crear_roles ? local.lambdas : {}
  name     = "permisos-${each.value}"
  role     = aws_iam_role.lambda[each.key].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = local.politicas_lambda[each.key]
  })
}

# ---------- Rol del coordinador (Step Functions) ----------

resource "aws_iam_role" "coordinador" {
  count = local.crear_roles ? 1 : 0
  name  = "rol-coordinador-pedido"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "states.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "coordinador" {
  count = local.crear_roles ? 1 : 0
  name  = "permisos-coordinador-pedido"
  role  = aws_iam_role.coordinador[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = "lambda:InvokeFunction"
        Resource = [
          aws_lambda_function.fn["stock"].arn,
          aws_lambda_function.fn["pago"].arn,
          aws_lambda_function.fn["notificacion"].arn,
        ]
      },
      { Effect = "Allow", Action = "dynamodb:UpdateItem", Resource = aws_dynamodb_table.pedidos.arn },
    ]
  })
}

# ---------- Rol de API Gateway (solo para escribir en la cola) ----------

resource "aws_iam_role" "api_gateway" {
  count = local.crear_roles ? 1 : 0
  name  = "rol-api-gateway"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "apigateway.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "api_gateway" {
  count = local.crear_roles ? 1 : 0
  name  = "permisos-api-gateway"
  role  = aws_iam_role.api_gateway[0].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sqs:SendMessage", Resource = aws_sqs_queue.sync_stock.arn }]
  })
}

# ---------- Rol del analista (capa 5) ----------
# Solo consulta: Athena en su workgroup, Glue de lectura y lectura del lake.
# No tiene ningun permiso sobre DynamoDB, Step Functions, SQS ni Lambda.

resource "aws_iam_role" "analista" {
  count = local.crear_roles ? 1 : 0
  name  = "rol-analista"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { AWS = "arn:aws:iam::${local.cuenta}:root" }
    }]
  })
}

resource "aws_iam_role_policy" "analista" {
  count = local.crear_roles ? 1 : 0
  name  = "permisos-analista"
  role  = aws_iam_role.analista[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AthenaSoloEnSuWorkgroup"
        Effect = "Allow"
        Action = [
          "athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
          "athena:StopQueryExecution", "athena:GetWorkGroup",
        ]
        Resource = aws_athena_workgroup.analitica.arn
      },
      {
        Sid    = "CatalogoDeLectura"
        Effect = "Allow"
        Action = ["glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions"]
        Resource = [
          "arn:aws:glue:${var.region}:${local.cuenta}:catalog",
          aws_glue_catalog_database.analitica.arn,
          aws_glue_catalog_table.pedidos.arn,
        ]
      },
      { Sid = "LeerLake", Effect = "Allow", Action = "s3:GetObject", Resource = "${aws_s3_bucket.lake.arn}/${local.prefijo_lake}/*" },
      {
        Sid       = "ListarLake"
        Effect    = "Allow"
        Action    = ["s3:ListBucket", "s3:GetBucketLocation"]
        Resource  = aws_s3_bucket.lake.arn
        Condition = { StringLike = { "s3:prefix" = ["${local.prefijo_lake}/*", ""] } }
      },
      {
        Sid      = "ResultadosAthena"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = "${aws_s3_bucket.resultados_athena.arn}/*"
      },
      {
        Sid      = "BucketResultados"
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation"]
        Resource = aws_s3_bucket.resultados_athena.arn
      },
    ]
  })
}
