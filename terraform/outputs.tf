output "api_url" {
  description = "URL base de la API."
  value       = "${var.ministack_endpoint}/_aws/execute-api/${module.api.id}/${module.api.stage}"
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
  value = module.datos.bucket_inventario.nombre
}

output "cola_sync_stock" {
  value = module.datos.cola_sync_stock.url
}

output "coordinador_arn" {
  value = module.coordinador.arn
}

output "tablas" {
  value = [module.datos.tabla_pedidos.nombre, module.datos.tabla_stock.nombre]
}

output "perfil_capacidad" {
  value = "${var.perfil}: API ${local.cap.api_rate} req/s por tienda, techo pago ${local.cap.techo_pago}"
}

output "bucket_lake" {
  value = module.analitica.bucket_lake
}

output "athena_workgroup" {
  value = module.analitica.athena_workgroup
}

output "glue_database" {
  value = module.analitica.glue_database
}

output "rol_analista_arn" {
  description = "Rol de solo lectura analitica."
  value       = module.analitica.rol_analista_arn
}
