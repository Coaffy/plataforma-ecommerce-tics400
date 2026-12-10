# Entorno AWS real. Se usa SOLO con el workspace "aws", que guarda su propio estado
# en terraform.tfstate.d/aws/ (separado del de Ministack):
#   terraform workspace new aws        (la primera vez)
#   terraform workspace select aws
#   terraform apply -var-file=envs/aws.tfvars
#
# Antes de aplicar, cambia los valores marcados con CAMBIAR.

use_ministack = false
region        = "us-east-1"

# Los nombres de bucket deben ser unicos en todo AWS: agrega un sufijo propio.
bucket_inventario = "inventario-tiendas-CAMBIAR"
bucket_lake       = "lake-pedidos-CAMBIAR"

# SES envia un correo de verificacion a esta direccion; hay que confirmarlo.
remitente = "CAMBIAR@ejemplo.com"

# Cuentas de laboratorio (AWS Academy): no permiten crear roles IAM. Descomenta y usa el rol
# que entrega el laboratorio (en AWS Academy suele llamarse LabRole):
# rol_existente_arn = "arn:aws:iam::123456789012:role/LabRole"

# Si la cuenta tiene un limite bajo de concurrencia de Lambda, la concurrencia reservada falla:
# concurrencia_reservada = false
