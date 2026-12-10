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

variable "tiendas" {
  description = <<-EOT
    Tiendas habilitadas y su API key (tienda => clave). Cada tienda recibe su propia API key en
    API Gateway, y la tienda de cada solicitud se deduce de la key, no del body.
    Son claves de demo: en produccion se generan en API Gateway y se entregan por un canal seguro.
  EOT
  type        = map(string)
  default = {
    "tienda-demo"  = "clave-tienda-demo-123"
    "tienda-norte" = "clave-tienda-norte-456"
  }

  validation {
    condition     = alltrue([for t in keys(var.tiendas) : can(regex("^[a-z0-9-]{1,30}$", t))])
    error_message = "Cada tienda debe tener solo minusculas, numeros y guiones (maximo 30)."
  }

  validation {
    condition     = alltrue([for k in values(var.tiendas) : length(k) >= 20])
    error_message = "API Gateway exige claves de al menos 20 caracteres."
  }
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

variable "rol_existente_arn" {
  description = <<-EOT
    ARN de un rol IAM ya existente (por ejemplo LabRole en AWS Academy, donde no se pueden crear roles).
    Si se define, ninguna Lambda, Step Functions ni API Gateway crea roles: todos usan este ARN,
    y no se crea rol-analista. null (por defecto) = un rol de minimo privilegio por componente.
  EOT
  type        = string
  default     = null
}

variable "concurrencia_reservada" {
  description = "true: aplica los techos de concurrencia reservada (pago, sync-stock). false para cuentas con un limite bajo de concurrencia, como las de laboratorio."
  type        = bool
  default     = true
}
