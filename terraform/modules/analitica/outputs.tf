output "bucket_lake" {
  value = aws_s3_bucket.lake.bucket
}

output "bucket_resultados" {
  value = aws_s3_bucket.resultados_athena.bucket
}

output "athena_workgroup" {
  value = aws_athena_workgroup.analitica.name
}

output "glue_database" {
  value = aws_glue_catalog_database.analitica.name
}

output "rol_analista_arn" {
  description = "null si se usa rol_existente_arn."
  value       = var.rol_existente_arn == null ? aws_iam_role.analista[0].arn : null
}
