# La tienda solo habla con API Gateway.
#   POST /pedidos          -> recibir-pedido (responde 202)
#   GET  /pedidos/{id}     -> consultar-pedido
#   PUT  /stock/{sku}      -> cola-sync-stock (integracion directa, sin Lambda)

resource "aws_api_gateway_rest_api" "pedidos" {
  name        = "ecommerce-pedidos"
  description = "API de pedidos para tiendas PYME"

  # Ministack: fija el id de la API para que la URL sea siempre la misma.
  tags = {
    ms-custom-id = "ecommerce"
  }
}

resource "aws_api_gateway_resource" "pedidos" {
  rest_api_id = aws_api_gateway_rest_api.pedidos.id
  parent_id   = aws_api_gateway_rest_api.pedidos.root_resource_id
  path_part   = "pedidos"
}

resource "aws_api_gateway_resource" "pedido" {
  rest_api_id = aws_api_gateway_rest_api.pedidos.id
  parent_id   = aws_api_gateway_resource.pedidos.id
  path_part   = "{id}"
}

resource "aws_api_gateway_resource" "stock" {
  rest_api_id = aws_api_gateway_rest_api.pedidos.id
  parent_id   = aws_api_gateway_rest_api.pedidos.root_resource_id
  path_part   = "stock"
}

resource "aws_api_gateway_resource" "stock_sku" {
  rest_api_id = aws_api_gateway_rest_api.pedidos.id
  parent_id   = aws_api_gateway_resource.stock.id
  path_part   = "{sku}"
}

# ---------- POST /pedidos ----------

resource "aws_api_gateway_method" "post_pedidos" {
  rest_api_id      = aws_api_gateway_rest_api.pedidos.id
  resource_id      = aws_api_gateway_resource.pedidos.id
  http_method      = "POST"
  authorization    = "NONE"
  api_key_required = true
}

resource "aws_api_gateway_integration" "post_pedidos" {
  rest_api_id             = aws_api_gateway_rest_api.pedidos.id
  resource_id             = aws_api_gateway_resource.pedidos.id
  http_method             = aws_api_gateway_method.post_pedidos.http_method
  type                    = "AWS_PROXY"
  integration_http_method = "POST"
  uri                     = var.recibir_pedido.invoke_arn
}

# ---------- GET /pedidos/{id} ----------

resource "aws_api_gateway_method" "get_pedido" {
  rest_api_id      = aws_api_gateway_rest_api.pedidos.id
  resource_id      = aws_api_gateway_resource.pedido.id
  http_method      = "GET"
  authorization    = "NONE"
  api_key_required = true
}

resource "aws_api_gateway_integration" "get_pedido" {
  rest_api_id             = aws_api_gateway_rest_api.pedidos.id
  resource_id             = aws_api_gateway_resource.pedido.id
  http_method             = aws_api_gateway_method.get_pedido.http_method
  type                    = "AWS_PROXY"
  integration_http_method = "POST"
  uri                     = var.consultar_pedido.invoke_arn
}

# ---------- PUT /stock/{sku} -> SQS ----------

resource "aws_api_gateway_method" "put_stock" {
  rest_api_id      = aws_api_gateway_rest_api.pedidos.id
  resource_id      = aws_api_gateway_resource.stock_sku.id
  http_method      = "PUT"
  authorization    = "NONE"
  api_key_required = true
}

resource "aws_api_gateway_integration" "put_stock" {
  rest_api_id             = aws_api_gateway_rest_api.pedidos.id
  resource_id             = aws_api_gateway_resource.stock_sku.id
  http_method             = aws_api_gateway_method.put_stock.http_method
  type                    = "AWS"
  integration_http_method = "POST"
  uri                     = "arn:aws:apigateway:${var.region}:sqs:path/${var.cuenta}/${var.cola.nombre}"
  credentials             = local.rol_arn
  passthrough_behavior    = "NEVER"

  request_parameters = {
    "integration.request.header.Content-Type" = "'application/x-www-form-urlencoded'"
  }

  # La tienda y el sku no salen del body: viajan como atributos del mensaje, puestos por API Gateway.
  #   sku       = parametro del path
  #   apiKeyId  = id de la API key que API Gateway ya valido (sync-stock lo traduce a la tienda)
  #   claveApi  = solo en Ministack (plan B): no modela $context.identity.apiKeyId, asi que se pasa la
  #               key validada y sync-stock compara su sha256. En AWS este atributo no existe.
  request_templates = {
    "application/json" = join("&", compact([
      "Action=SendMessage",
      "MessageBody=$util.urlEncode($input.body)",
      "MessageAttribute.1.Name=sku",
      "MessageAttribute.1.Value.DataType=String",
      "MessageAttribute.1.Value.StringValue=$util.urlEncode($input.params('sku'))",
      "MessageAttribute.2.Name=apiKeyId",
      "MessageAttribute.2.Value.DataType=String",
      "MessageAttribute.2.Value.StringValue=$util.urlEncode(\"id:$context.identity.apiKeyId\")",
      var.use_ministack ? "MessageAttribute.3.Name=claveApi" : "",
      var.use_ministack ? "MessageAttribute.3.Value.DataType=String" : "",
      var.use_ministack ? "MessageAttribute.3.Value.StringValue=$util.urlEncode($input.params('x-api-key'))" : "",
    ]))
  }
}

resource "aws_api_gateway_method_response" "put_stock_202" {
  rest_api_id = aws_api_gateway_rest_api.pedidos.id
  resource_id = aws_api_gateway_resource.stock_sku.id
  http_method = aws_api_gateway_method.put_stock.http_method
  status_code = "202"
}

resource "aws_api_gateway_integration_response" "put_stock_202" {
  rest_api_id       = aws_api_gateway_rest_api.pedidos.id
  resource_id       = aws_api_gateway_resource.stock_sku.id
  http_method       = aws_api_gateway_method.put_stock.http_method
  status_code       = aws_api_gateway_method_response.put_stock_202.status_code
  selection_pattern = ""

  response_templates = {
    "application/json" = "{\"estado\":\"encolado\"}"
  }

  depends_on = [aws_api_gateway_integration.put_stock]
}

# ---------- Despliegue ----------

resource "aws_api_gateway_deployment" "pedidos" {
  rest_api_id = aws_api_gateway_rest_api.pedidos.id

  # Se vuelve a desplegar solo si cambia lo que define la configuracion (rutas, destinos y
  # templates). No se hashean los recursos completos: el proveedor devuelve atributos vacios
  # que no son cambios reales y forzarian un redeploy en cada plan.
  triggers = {
    redeploy = sha1(jsonencode([
      aws_api_gateway_resource.pedidos.path_part,
      aws_api_gateway_resource.pedido.path_part,
      aws_api_gateway_resource.stock_sku.path_part,
      aws_api_gateway_integration.post_pedidos.uri,
      aws_api_gateway_integration.get_pedido.uri,
      aws_api_gateway_integration.put_stock.uri,
      aws_api_gateway_integration.put_stock.request_templates,
      aws_api_gateway_integration_response.put_stock_202.response_templates,
    ]))
  }

  lifecycle {
    create_before_destroy = true
  }

  depends_on = [
    aws_api_gateway_integration.post_pedidos,
    aws_api_gateway_integration.get_pedido,
    aws_api_gateway_integration.put_stock,
    aws_api_gateway_integration_response.put_stock_202,
  ]
}

resource "aws_api_gateway_stage" "demo" {
  rest_api_id   = aws_api_gateway_rest_api.pedidos.id
  deployment_id = aws_api_gateway_deployment.pedidos.id
  stage_name    = "demo"

  # No se configuran access logs. Ministack devuelve un access_log_settings vacio despues de
  # crear el stage; se ignora para que el plan siguiente al primer apply no muestre cambios.
  lifecycle {
    ignore_changes = [access_log_settings]
  }
}

# ---------- Una API key por tienda + plan de uso (limite por tienda) ----------

resource "aws_api_gateway_api_key" "tienda" {
  for_each = var.tiendas
  name     = each.key
  value    = each.value
}

resource "aws_api_gateway_usage_plan" "tiendas" {
  name = "plan-tiendas-${var.perfil}"

  api_stages {
    api_id = aws_api_gateway_rest_api.pedidos.id
    stage  = aws_api_gateway_stage.demo.stage_name
  }

  throttle_settings {
    rate_limit  = var.api_rate
    burst_limit = var.api_burst
  }

  # Sin cuota mensual. Ministack devuelve un quota_settings vacio (limit = 0) que no existe en
  # la configuracion; se ignora para que un segundo plan no muestre cambios.
  lifecycle {
    ignore_changes = [quota_settings]
  }
}

resource "aws_api_gateway_usage_plan_key" "tienda" {
  for_each      = aws_api_gateway_api_key.tienda
  key_id        = each.value.id
  key_type      = "API_KEY"
  usage_plan_id = aws_api_gateway_usage_plan.tiendas.id
}

# ---------- Rol de API Gateway (solo para escribir en la cola) ----------

locals {
  rol_arn = var.rol_existente_arn == null ? aws_iam_role.api_gateway[0].arn : var.rol_existente_arn
}

resource "aws_iam_role" "api_gateway" {
  count = var.rol_existente_arn == null ? 1 : 0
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
  count = var.rol_existente_arn == null ? 1 : 0
  name  = "permisos-api-gateway"
  role  = aws_iam_role.api_gateway[0].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sqs:SendMessage", Resource = var.cola.arn }]
  })
}

# ---------- API Gateway puede invocar cada Lambda solo por su ruta exacta ----------

resource "aws_lambda_permission" "recibir" {
  statement_id  = "PermitirApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = var.recibir_pedido.nombre
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.pedidos.execution_arn}/*/POST/pedidos"
}

resource "aws_lambda_permission" "consultar" {
  statement_id  = "PermitirApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = var.consultar_pedido.nombre
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.pedidos.execution_arn}/*/GET/pedidos/*"
}
