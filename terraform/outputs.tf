output "api_url" {
  description = "URL base de la API."
  value = (var.use_ministack
    ? "${var.ministack_endpoint}/_aws/execute-api/${aws_api_gateway_rest_api.pedidos.id}/${aws_api_gateway_stage.demo.stage_name}"
  : aws_api_gateway_stage.demo.invoke_url)
}

output "api_key" {
  description = "API key de la tienda de la demo (va en el header x-api-key)."
  value       = var.api_key_tienda
}

output "bucket_inventario" {
  value = aws_s3_bucket.inventario.bucket
}

output "cola_sync_stock" {
  value = aws_sqs_queue.sync_stock.url
}

output "coordinador_arn" {
  value = aws_sfn_state_machine.coordinador.arn
}

output "tablas" {
  value = [aws_dynamodb_table.pedidos.name, aws_dynamodb_table.stock.name]
}

output "perfil_capacidad" {
  value = "${var.perfil}: API ${local.cap.api_rate} req/s por tienda, techo pago ${local.cap.techo_pago}"
}

output "bucket_lake" {
  value = aws_s3_bucket.lake.bucket
}

output "athena_workgroup" {
  value = aws_athena_workgroup.analitica.name
}

output "glue_database" {
  value = aws_glue_catalog_database.analitica.name
}

output "rol_analista_arn" {
  value = aws_iam_role.analista.arn
}
