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
  uri                     = aws_lambda_function.recibir_pedido.invoke_arn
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
  uri                     = aws_lambda_function.fn["consultar_pedido"].invoke_arn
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
  uri                     = "arn:aws:apigateway:${var.region}:sqs:path/${local.cuenta}/${aws_sqs_queue.sync_stock.name}"
  credentials             = aws_iam_role.api_gateway.arn
  passthrough_behavior    = "NEVER"

  request_parameters = {
    "integration.request.header.Content-Type" = "'application/x-www-form-urlencoded'"
  }

  request_templates = {
    "application/json" = "Action=SendMessage&MessageBody=$util.urlEncode($input.body)"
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

  triggers = {
    redeploy = sha1(jsonencode([
      aws_api_gateway_integration.post_pedidos,
      aws_api_gateway_integration.get_pedido,
      aws_api_gateway_integration.put_stock,
      aws_api_gateway_integration_response.put_stock_202,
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
}

# ---------- Una API key por tienda + plan de uso (limite por tienda) ----------

resource "aws_api_gateway_api_key" "tienda_demo" {
  name  = "tienda-demo"
  value = var.api_key_tienda
}

resource "aws_api_gateway_usage_plan" "tiendas" {
  name = "plan-tiendas-${var.perfil}"

  api_stages {
    api_id = aws_api_gateway_rest_api.pedidos.id
    stage  = aws_api_gateway_stage.demo.stage_name
  }

  throttle_settings {
    rate_limit  = local.cap.api_rate
    burst_limit = local.cap.api_burst
  }
}

resource "aws_api_gateway_usage_plan_key" "tienda_demo" {
  key_id        = aws_api_gateway_api_key.tienda_demo.id
  key_type      = "API_KEY"
  usage_plan_id = aws_api_gateway_usage_plan.tiendas.id
}
