variable "bucket_lake" {
  description = "Bucket del data lake. Los resultados de Athena van en <bucket_lake>-resultados."
  type        = string
}

variable "stream_pedidos_arn" {
  description = "DynamoDB Stream de la tabla pedidos (fuente de la capa analitica)."
  type        = string
}

variable "codigo_exportar_eventos" {
  description = "Carpeta con el app.py de exportar-eventos."
  type        = string
}

variable "dir_build" {
  type = string
}

variable "region" {
  type = string
}

variable "cuenta" {
  type = string
}

variable "rol_existente_arn" {
  description = "Si se define, exportar-eventos usa este rol y no se crea rol-analista."
  type        = string
  default     = null
}
