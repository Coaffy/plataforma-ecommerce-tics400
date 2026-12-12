# Una funcion Lambda completa: codigo empaquetado, log group propio, rol de minimo
# privilegio, funcion y concurrencia reservada. Todas las Lambdas del proyecto salen de aqui.

data "archive_file" "codigo" {
  type        = "zip"
  source_dir  = var.codigo
  output_path = "${var.dir_build}/${var.nombre}.zip"
}

# Log group propio con retencion acotada (acota el costo de almacenamiento de logs).
# Lo crea Terraform, asi que el rol no necesita logs:CreateLogGroup.
resource "aws_cloudwatch_log_group" "este" {
  name              = "/aws/lambda/${var.nombre}"
  retention_in_days = var.retencion_logs
}

resource "aws_iam_role" "este" {
  name = "rol-${var.nombre}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

# Permisos de logs solo sobre su propio log group, mas los permisos propios de la funcion.
resource "aws_iam_role_policy" "este" {
  name = "permisos-${var.nombre}"
  role = aws_iam_role.este.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "${aws_cloudwatch_log_group.este.arn}:*"
    }], var.permisos)
  })
}

resource "aws_lambda_function" "este" {
  function_name    = var.nombre
  role             = aws_iam_role.este.arn
  runtime          = "python3.12"
  handler          = "app.handler"
  memory_size      = var.memoria
  timeout          = var.timeout
  filename         = data.archive_file.codigo.output_path
  source_code_hash = data.archive_file.codigo.output_base64sha256

  # Concurrencia reservada = techo (no cuesta). null = sin techo.
  reserved_concurrent_executions = var.concurrencia_reservada

  environment {
    variables = var.variables_entorno
  }

  depends_on = [aws_cloudwatch_log_group.este]
}
