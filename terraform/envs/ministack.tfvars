# Entorno local: Ministack en http://localhost:4566.
# Se usa con el workspace "default":
#   terraform workspace select default
#   terraform apply -var-file=envs/ministack.tfvars
# Son los mismos valores por defecto de variables.tf: un "terraform apply" sin -var-file hace lo mismo.

use_ministack     = true
bucket_inventario = "inventario-tiendas"
bucket_lake       = "lake-pedidos"
remitente         = "pedidos@tienda-demo.cl"
