# Un rol por componente, cada uno con permisos sobre recursos puntuales.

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
  name = "logs-comun"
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
  for_each           = local.lambdas
  name               = "rol-${each.value}"
  assume_role_policy = data.aws_iam_policy_document.asume_lambda.json
}

resource "aws_iam_role_policy_attachment" "logs" {
  for_each   = local.lambdas
  role       = aws_iam_role.lambda[each.key].name
  policy_arn = aws_iam_policy.logs_comun.arn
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
  }
}

resource "aws_iam_role_policy" "lambda" {
  for_each = local.lambdas
  name     = "permisos-${each.value}"
  role     = aws_iam_role.lambda[each.key].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = local.politicas_lambda[each.key]
  })
}

# ---------- Rol del coordinador (Step Functions) ----------

resource "aws_iam_role" "coordinador" {
  name = "rol-coordinador-pedido"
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
  name = "permisos-coordinador-pedido"
  role = aws_iam_role.coordinador.id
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
  name = "rol-api-gateway"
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
  name = "permisos-api-gateway"
  role = aws_iam_role.api_gateway.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sqs:SendMessage", Resource = aws_sqs_queue.sync_stock.arn }]
  })
}
