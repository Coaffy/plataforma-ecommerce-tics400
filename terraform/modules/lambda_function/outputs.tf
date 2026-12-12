output "arn" {
  value = aws_lambda_function.este.arn
}

output "invoke_arn" {
  value = aws_lambda_function.este.invoke_arn
}

output "nombre" {
  value = aws_lambda_function.este.function_name
}

output "rol_arn" {
  value = aws_iam_role.este.arn
}

output "log_group" {
  value = aws_cloudwatch_log_group.este.name
}

# Para que un event source mapping espere a que el rol tenga sus permisos.
output "permisos_listos" {
  value = aws_iam_role_policy.este.id
}
