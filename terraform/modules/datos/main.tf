# Capa de datos: tablas, bucket de inventario, la cola de sincronizacion de stock,
# secretos y la identidad de correo.

# ---------- Persistencia ----------
# DynamoDB, SQS y S3 cifran en reposo por defecto en AWS.

# Tabla pedidos: el pedido y su estado. Solo recibir-pedido (crea) y el coordinador (cambia estado) escriben.
resource "aws_dynamodb_table" "pedidos" {
  name         = "pedidos"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "idPedido"

  # El Stream alimenta la capa analitica (exportar-eventos) sin tocar el flujo de pedidos.
  stream_enabled   = true
  stream_view_type = "NEW_IMAGE"

  attribute {
    name = "idPedido"
    type = "S"
  }
}

# Tabla stock: disponible y reservado por producto de cada tienda (pk = tienda#sku).
resource "aws_dynamodb_table" "stock" {
  name         = "stock"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }
}

# Bucket donde la tienda sube su archivo de inventario (CSV).
resource "aws_s3_bucket" "inventario" {
  bucket        = var.bucket_inventario
  force_destroy = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "inventario" {
  bucket = aws_s3_bucket.inventario.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "inventario" {
  bucket                  = aws_s3_bucket.inventario.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# ---------- La unica cola: sincronizacion de stock ----------

resource "aws_sqs_queue" "sync_stock_dlq" {
  name                      = "cola-sync-stock-dlq"
  message_retention_seconds = 1209600 # 14 dias
}

resource "aws_sqs_queue" "sync_stock" {
  name                       = "cola-sync-stock"
  visibility_timeout_seconds = 60
  receive_wait_time_seconds  = 20 # sondeo largo

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.sync_stock_dlq.arn
    maxReceiveCount     = 5
  })
}

# La cola solo acepta mensajes del bucket de inventario y del rol de API Gateway.
resource "aws_sqs_queue_policy" "sync_stock" {
  queue_url = aws_sqs_queue.sync_stock.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "DesdeBucketInventario"
        Effect    = "Allow"
        Principal = { Service = "s3.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.sync_stock.arn
        Condition = { ArnEquals = { "aws:SourceArn" = aws_s3_bucket.inventario.arn } }
      },
      {
        Sid       = "DesdeApiGateway"
        Effect    = "Allow"
        Principal = { AWS = var.rol_api_gateway_arn }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.sync_stock.arn
      }
    ]
  })
}

# Subir un .csv al bucket genera un evento en cola-sync-stock.
resource "aws_s3_bucket_notification" "inventario" {
  bucket = aws_s3_bucket.inventario.id

  queue {
    queue_arn     = aws_sqs_queue.sync_stock.arn
    events        = ["s3:ObjectCreated:*"]
    filter_suffix = ".csv"
  }

  depends_on = [aws_sqs_queue_policy.sync_stock]
}

# ---------- Secretos ----------

resource "aws_ssm_parameter" "clave_pasarela" {
  name  = "/pedidos/pasarela/api-key"
  type  = "SecureString"
  value = "clave-pasarela-demo"
}

resource "aws_ssm_parameter" "secreto_webhook" {
  name  = "/pedidos/webhook/secreto"
  type  = "SecureString"
  value = "secreto-webhook-demo"
}

# ---------- Correo ----------

resource "aws_ses_email_identity" "remitente" {
  email = var.remitente
}
