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

# ---------- exportar-eventos: copia cada pedido terminado al lake ----------

module "exportar_eventos" {
  source = "../lambda_function"

  nombre            = "exportar-eventos"
  codigo            = var.codigo_exportar_eventos
  dir_build         = var.dir_build
  timeout           = 30
  rol_existente_arn = var.rol_existente_arn
  variables_entorno = {
    BUCKET_LAKE  = aws_s3_bucket.lake.bucket
    PREFIJO_LAKE = local.prefijo_lake
  }
  permisos = [
    {
      Effect   = "Allow"
      Action   = ["dynamodb:DescribeStream", "dynamodb:GetRecords", "dynamodb:GetShardIterator"]
      Resource = var.stream_pedidos_arn
    },
    # dynamodb:ListStreams no admite permisos por recurso: AWS exige Resource = "*".
    # Solo lista ARNs de streams; no da acceso a ningun dato.
    { Effect = "Allow", Action = ["dynamodb:ListStreams"], Resource = "*" },
    { Effect = "Allow", Action = ["s3:PutObject"], Resource = "${aws_s3_bucket.lake.arn}/${local.prefijo_lake}/*" },
  ]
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
  event_source_arn       = var.stream_pedidos_arn
  function_name          = module.exportar_eventos.arn
  starting_position      = "LATEST"
  batch_size             = 25
  maximum_retry_attempts = 5
  function_response_types = [
    "ReportBatchItemFailures",
  ]

  # El rol debe poder leer el Stream antes de crear la conexion.
  depends_on = [module.exportar_eventos]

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

# ---------- Rol del analista (capa 5) ----------
# Solo consulta: Athena en su workgroup, Glue de lectura y lectura del lake.
# No tiene ningun permiso sobre DynamoDB, Step Functions, SQS ni Lambda.

resource "aws_iam_role" "analista" {
  count = var.rol_existente_arn == null ? 1 : 0
  name  = "rol-analista"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { AWS = "arn:aws:iam::${var.cuenta}:root" }
    }]
  })
}

resource "aws_iam_role_policy" "analista" {
  count = var.rol_existente_arn == null ? 1 : 0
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
          "arn:aws:glue:${var.region}:${var.cuenta}:catalog",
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
