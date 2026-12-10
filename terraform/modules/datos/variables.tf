variable "bucket_inventario" {
  description = "Bucket donde la tienda sube su archivo de inventario."
  type        = string
}

variable "remitente" {
  description = "Direccion desde la que se envian los correos."
  type        = string
}

variable "rol_api_gateway_arn" {
  description = "Rol con que API Gateway escribe en la cola (unico principal, junto a S3, que puede hacerlo)."
  type        = string
}
