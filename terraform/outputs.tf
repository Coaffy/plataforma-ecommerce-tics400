output "api_url" {
  description = "URL base de la API."
  value = (var.use_ministack
    ? "${var.ministack_endpoint}/_aws/execute-api/${module.api.id}/${module.api.stage}"
  : module.api.invoke_url)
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
  description = "Rol de solo lectura analitica (null si se usa rol_existente_arn)."
  value       = module.analitica.rol_analista_arn
}

output "comando_demo_aws" {
  description = "Variables de entorno para correr demo.py y panel.py contra AWS real (CMD de Windows)."
  value = var.use_ministack ? "Con Ministack no hace falta: demo.py y panel.py usan los valores por defecto." : join("\n", compact([
    "set USAR_AWS_REAL=1",
    "set AWS_DEFAULT_REGION=${var.region}",
    "set API_URL=${module.api.invoke_url}",
    "set API_KEY=${var.tiendas["tienda-demo"]}",
    "set BUCKET_INVENTARIO=${module.datos.bucket_inventario.nombre}",
    "set BUCKET_LAKE=${module.analitica.bucket_lake}",
    "set ATHENA_WORKGROUP=${module.analitica.athena_workgroup}",
    "set GLUE_DATABASE=${module.analitica.glue_database}",
    module.analitica.rol_analista_arn == null ? "" : "set ROL_ANALISTA_ARN=${module.analitica.rol_analista_arn}",
  ]))
}
