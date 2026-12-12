data "aws_caller_identity" "actual" {}

locals {
  cuenta = data.aws_caller_identity.actual.account_id

  # Estado normal vs estado de evento (Cyber).
  capacidad = {
    normal = {
      api_rate         = 50 # solicitudes por segundo por tienda
      api_burst        = 100
      techo_pago       = 5 # concurrencia reservada de pago = limite de la pasarela
      techo_sync_stock = 2
    }
    cyber = {
      api_rate         = 500
      api_burst        = 1000
      techo_pago       = 5 # la pasarela no escala con nosotros: el techo no cambia
      techo_sync_stock = 2
    }
  }
  cap = local.capacidad[var.perfil]

  # Resolucion de la tienda a partir de la API key (aislamiento entre tiendas).
  # La tienda se deduce de la key que API Gateway ya valido, nunca del body. Ministack no entrega
  # el apiKeyId validado, asi que se usa el header x-api-key y se compara su sha256, para no
  # guardar las claves en texto plano en las Lambdas.
  tiendas_por_key_id       = module.api.tiendas_por_key_id
  tiendas_por_clave_sha256 = { for t, k in var.tiendas : sha256(k) => t }
  env_tiendas = {
    TIENDAS_POR_KEY_ID       = jsonencode(local.tiendas_por_key_id)
    TIENDAS_POR_CLAVE_SHA256 = jsonencode(local.tiendas_por_clave_sha256)
  }
}
