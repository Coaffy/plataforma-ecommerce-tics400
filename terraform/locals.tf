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

  lambdas = {
    recibir_pedido   = "recibir-pedido"
    consultar_pedido = "consultar-pedido"
    stock            = "stock"
    pago             = "pago"
    notificacion     = "notificacion"
    sync_stock       = "sync-stock"
    exportar_eventos = "exportar-eventos"
  }
}
