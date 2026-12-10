output "api_url" {
  description = "URL base de la API."
  value = (var.use_ministack
    ? "${var.ministack_endpoint}/_aws/execute-api/${aws_api_gateway_rest_api.pedidos.id}/${aws_api_gateway_stage.demo.stage_name}"
  : aws_api_gateway_stage.demo.invoke_url)
}

output "api_key" {
  description = "API key de tienda-demo (va en el header x-api-key)."
  value       = var.tiendas["tienda-demo"]
}

output "tiendas" {
  description = "Tiendas habilitadas (cada una con su API key y su limite en el plan de uso)."
  value       = keys(var.tiendas)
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
  description = "Rol de solo lectura analitica (null si se usa rol_existente_arn)."
  value       = local.crear_roles ? aws_iam_role.analista[0].arn : null
}

output "comando_demo_aws" {
  description = "Variables de entorno para correr demo.py y panel.py contra AWS real (CMD de Windows)."
  value = var.use_ministack ? "Con Ministack no hace falta: demo.py y panel.py usan los valores por defecto." : join("\n", compact([
    "set USAR_AWS_REAL=1",
    "set AWS_DEFAULT_REGION=${var.region}",
    "set API_URL=${aws_api_gateway_stage.demo.invoke_url}",
    "set API_KEY=${var.tiendas["tienda-demo"]}",
    "set BUCKET_INVENTARIO=${aws_s3_bucket.inventario.bucket}",
    "set BUCKET_LAKE=${aws_s3_bucket.lake.bucket}",
    "set ATHENA_WORKGROUP=${aws_athena_workgroup.analitica.name}",
    "set GLUE_DATABASE=${aws_glue_catalog_database.analitica.name}",
    local.crear_roles ? "set ROL_ANALISTA_ARN=${aws_iam_role.analista[0].arn}" : "",
  ]))
}
