variable "use_ministack" {
  description = "true: desplegar en Ministack local. false: desplegar en AWS real."
  type        = bool
  default     = true
}

variable "ministack_endpoint" {
  description = "URL de Ministack."
  type        = string
  default     = "http://localhost:4566"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "perfil" {
  description = "Perfil de capacidad: normal o cyber."
  type        = string
  default     = "normal"

  validation {
    condition     = contains(["normal", "cyber"], var.perfil)
    error_message = "perfil debe ser \"normal\" o \"cyber\"."
  }
}

variable "bucket_inventario" {
  description = "Bucket donde la tienda sube su archivo de inventario. En AWS real debe ser unico en el mundo."
  type        = string
  default     = "inventario-tiendas"
}

variable "remitente" {
  description = "Direccion desde la que se envian los correos al cliente."
  type        = string
  default     = "pedidos@tienda-demo.cl"
}

variable "api_key_tienda" {
  description = "API key de la tienda de la demo."
  type        = string
  default     = "clave-tienda-demo-123"
}

variable "webhook_url" {
  description = "URL del webhook de la tienda. Vacio = el aviso solo se registra en el log."
  type        = string
  default     = ""
}

variable "bucket_lake" {
  description = "Bucket del data lake analitico. Los resultados de Athena van en <bucket_lake>-resultados. En AWS real debe ser unico en el mundo."
  type        = string
  default     = "lake-pedidos"
}

variable "latencia_pasarela_ms" {
  description = "Latencia simulada de la pasarela de pago, en ms (0 = sin latencia). Sirve para mostrar un peak con python demo.py carga."
  type        = number
  default     = 0

  validation {
    condition     = var.latencia_pasarela_ms >= 0 && var.latencia_pasarela_ms <= 10000
    error_message = "latencia_pasarela_ms debe estar entre 0 y 10000."
  }
}
