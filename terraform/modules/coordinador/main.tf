# Coordinador de pedidos (Step Functions Standard) y su rol.

locals {
  definicion = templatefile(var.plantilla, {
    fn_stock        = var.fn_stock_arn
    fn_pago         = var.fn_pago_arn
    fn_notificacion = var.fn_notificacion_arn
    tabla_pedidos   = var.tabla_pedidos.nombre
  })

  # AWS informa el throttling de Lambda (techo de concurrencia) como Lambda.TooManyRequestsException.
  # Ministack lo informa como Lambda.Unknown, con TooManyRequestsException en la causa. Por eso se
  # agrega Lambda.Unknown al mismo Retry: el pedido espera su turno en vez de rechazarse.
  error_throttling = "\"Lambda.TooManyRequestsException\""
  definicion_final = replace(local.definicion, local.error_throttling, "${local.error_throttling}, \"Lambda.Unknown\"")
}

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

# Solo invoca las tres Lambdas de la saga y actualiza el estado en la tabla pedidos.
resource "aws_iam_role_policy" "coordinador" {
  name = "permisos-coordinador-pedido"
  role = aws_iam_role.coordinador.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "lambda:InvokeFunction"
        Resource = [var.fn_stock_arn, var.fn_pago_arn, var.fn_notificacion_arn]
      },
      { Effect = "Allow", Action = "dynamodb:UpdateItem", Resource = var.tabla_pedidos.arn },
    ]
  })
}

resource "aws_sfn_state_machine" "coordinador" {
  name       = "coordinador-pedido"
  type       = "STANDARD"
  role_arn   = aws_iam_role.coordinador.arn
  definition = local.definicion_final

  depends_on = [aws_iam_role_policy.coordinador]
}
