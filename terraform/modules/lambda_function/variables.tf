variable "nombre" {
  description = "Nombre de la funcion (tambien nombra su rol y su log group)."
  type        = string
}

variable "codigo" {
  description = "Carpeta con el app.py de la funcion."
  type        = string
}

variable "dir_build" {
  description = "Carpeta donde se deja el .zip."
  type        = string
}

variable "timeout" {
  type    = number
  default = 10
}

variable "memoria" {
  type    = number
  default = 256
}

variable "variables_entorno" {
  type    = map(string)
  default = {}
}

variable "concurrencia_reservada" {
  description = "Techo de ejecuciones simultaneas. null = sin techo."
  type        = number
  default     = null
}

variable "permisos" {
  description = "Statements IAM propios de la funcion (los de logs se agregan solos)."
  type        = any
  default     = []
}

variable "rol_existente_arn" {
  description = "Si se define, la funcion usa este rol y el modulo no crea ninguno."
  type        = string
  default     = null
}

variable "retencion_logs" {
  type    = number
  default = 14
}
