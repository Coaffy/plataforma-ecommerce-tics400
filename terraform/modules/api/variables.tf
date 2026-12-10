variable "region" {
  type = string
}

variable "cuenta" {
  type = string
}

variable "use_ministack" {
  type = bool
}

variable "perfil" {
  description = "Perfil de capacidad (normal o cyber); nombra el plan de uso."
  type        = string
}

variable "api_rate" {
  description = "Solicitudes por segundo por tienda."
  type        = number
}

variable "api_burst" {
  type = number
}

variable "tiendas" {
  description = "tienda => API key."
  type        = map(string)
}

variable "recibir_pedido" {
  description = "Lambda de POST /pedidos."
  type        = object({ nombre = string, invoke_arn = string })
}

variable "consultar_pedido" {
  description = "Lambda de GET /pedidos/{id}."
  type        = object({ nombre = string, invoke_arn = string })
}

variable "cola" {
  description = "Cola donde PUT /stock/{sku} deja el mensaje."
  type        = object({ nombre = string, arn = string })
}

variable "rol_existente_arn" {
  type    = string
  default = null
}
