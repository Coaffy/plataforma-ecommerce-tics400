output "id" {
  value = aws_api_gateway_rest_api.pedidos.id
}

output "stage" {
  value = aws_api_gateway_stage.demo.stage_name
}

output "invoke_url" {
  value = aws_api_gateway_stage.demo.invoke_url
}

output "rol_arn" {
  description = "Rol con que API Gateway escribe en la cola."
  value       = local.rol_arn
}

output "tiendas_por_key_id" {
  description = "id de API key => tienda."
  value       = { for t, k in aws_api_gateway_api_key.tienda : k.id => t }
}
