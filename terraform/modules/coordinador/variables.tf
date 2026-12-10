variable "plantilla" {
  description = "Ruta de la definicion en Amazon States Language (plantilla)."
  type        = string
}

variable "fn_stock_arn" {
  type = string
}

variable "fn_pago_arn" {
  type = string
}

variable "fn_notificacion_arn" {
  type = string
}

variable "tabla_pedidos" {
  type = object({ nombre = string, arn = string })
}

variable "use_ministack" {
  type = bool
}

variable "rol_existente_arn" {
  type    = string
  default = null
}
