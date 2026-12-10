output "tabla_pedidos" {
  value = {
    nombre     = aws_dynamodb_table.pedidos.name
    arn        = aws_dynamodb_table.pedidos.arn
    stream_arn = aws_dynamodb_table.pedidos.stream_arn
  }
}

output "tabla_stock" {
  value = {
    nombre = aws_dynamodb_table.stock.name
    arn    = aws_dynamodb_table.stock.arn
  }
}

output "bucket_inventario" {
  value = {
    nombre = aws_s3_bucket.inventario.bucket
    arn    = aws_s3_bucket.inventario.arn
  }
}

output "cola_sync_stock" {
  value = {
    nombre = aws_sqs_queue.sync_stock.name
    arn    = aws_sqs_queue.sync_stock.arn
    url    = aws_sqs_queue.sync_stock.url
  }
}

output "param_clave_pasarela" {
  value = { nombre = aws_ssm_parameter.clave_pasarela.name, arn = aws_ssm_parameter.clave_pasarela.arn }
}

output "param_secreto_webhook" {
  value = { nombre = aws_ssm_parameter.secreto_webhook.name, arn = aws_ssm_parameter.secreto_webhook.arn }
}

output "identidad_remitente_arn" {
  value = aws_ses_email_identity.remitente.arn
}
