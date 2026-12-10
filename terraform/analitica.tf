# ---------- Capa 5: analitica, desacoplada del flujo de pedidos ----------
#
# pedidos (DynamoDB) --Stream--> exportar-eventos --> S3 lake --> Glue Data Catalog --> Athena
#
# La analitica nunca lee la tabla operativa: consulta archivos en el lake.
# Si el lake o Athena fallan, los pedidos siguen funcionando igual.

locals {
  bucket_resultados_athena = "${var.bucket_lake}-resultados"
  prefijo_lake             = "pedidos"
}

# ---------- Data lake ----------

resource "aws_s3_bucket" "lake" {
  bucket        = var.bucket_lake
  force_destroy = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Resultados de Athena en un bucket aparte: el lake queda de solo lectura para el analista.
resource "aws_s3_bucket" "resultados_athena" {
  bucket        = local.bucket_resultados_athena
  force_destroy = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "resultados_athena" {
  bucket = aws_s3_bucket.resultados_athena.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "resultados_athena" {
  bucket                  = aws_s3_bucket.resultados_athena.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Los resultados son temporales: se borran a los 7 dias.
resource "aws_s3_bucket_lifecycle_configuration" "resultados_athena" {
  bucket = aws_s3_bucket.resultados_athena.id
  rule {
    id     = "borrar-resultados"
    status = "Enabled"
    filter {}
    expiration {
      days = 7
    }
  }
}

# ---------- Stream -> exportar-eventos ----------

# Solo los estados finales despiertan a la Lambda: los intermedios no generan invocaciones.
resource "aws_lambda_event_source_mapping" "exportar_eventos" {
  event_source_arn       = aws_dynamodb_table.pedidos.stream_arn
  function_name          = aws_lambda_function.fn["exportar_eventos"].arn
  starting_position      = "LATEST"
  batch_size             = 25
  maximum_retry_attempts = 5
  function_response_types = [
    "ReportBatchItemFailures",
  ]

  # El rol debe poder leer el Stream antes de crear la conexion.
  depends_on = [aws_iam_role_policy.lambda]

  filter_criteria {
    filter {
      pattern = jsonencode({
        dynamodb = {
          NewImage = {
            estado = { S = ["CONFIRMADO", "RECHAZADO"] }
          }
        }
      })
    }
  }
}

# ---------- Catalogo (Glue) y motor de consulta (Athena) ----------

resource "aws_glue_catalog_database" "analitica" {
  name        = "analitica_pedidos"
  description = "Pedidos terminados (CONFIRMADO o RECHAZADO), sin datos personales"
}

resource "aws_glue_catalog_table" "pedidos" {
  database_name = aws_glue_catalog_database.analitica.name
  name          = "pedidos"
  table_type    = "EXTERNAL_TABLE"

  # Proyeccion de particiones: Athena deduce las fechas sin MSCK REPAIR ni crawler.
  parameters = {
    classification                   = "json"
    "projection.enabled"             = "true"
    "projection.fecha.type"          = "date"
    "projection.fecha.format"        = "yyyy-MM-dd"
    "projection.fecha.range"         = "2026-01-01,NOW"
    "projection.fecha.interval"      = "1"
    "projection.fecha.interval.unit" = "DAYS"
    "storage.location.template"      = "s3://${aws_s3_bucket.lake.bucket}/${local.prefijo_lake}/fecha=$${fecha}/"
  }

  partition_keys {
    name = "fecha"
    type = "string"
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.lake.bucket}/${local.prefijo_lake}/"
    input_format  = "org.apache.hadoop.mapred.TextInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    ser_de_info {
      serialization_library = "org.openx.data.jsonserde.JsonSerDe"
    }

    columns {
      name = "idpedido"
      type = "string"
    }
    columns {
      name = "tienda"
      type = "string"
    }
    columns {
      name = "estado"
      type = "string"
    }
    columns {
      name = "motivo"
      type = "string"
    }
    columns {
      name = "monto"
      type = "double"
    }
    columns {
      name = "items"
      type = "array<struct<sku:string,cantidad:int,precio:double>>"
    }
    columns {
      name = "creado"
      type = "string"
    }
    columns {
      name = "confirmado"
      type = "string"
    }
    columns {
      name = "rechazado"
      type = "string"
    }
    columns {
      name = "tiempoprocesoms"
      type = "bigint"
    }
  }
}

resource "aws_athena_workgroup" "analitica" {
  name          = "analitica-pedidos"
  force_destroy = true

  configuration {
    # El analista no puede cambiar la ubicacion de resultados ni saltarse el limite.
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = false
    bytes_scanned_cutoff_per_query     = 1073741824 # 1 GB: tope de costo por consulta

    result_configuration {
      output_location = "s3://${aws_s3_bucket.resultados_athena.bucket}/"
      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}
