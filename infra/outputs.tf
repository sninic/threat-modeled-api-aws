# Read by scripts/rebuild.sh and used in Session B. None of these are secret
# values: rds_master_secret_arn is the ARN of the RDS-managed secret, not the
# password.

output "bastion_instance_id" {
  description = "Bastion instance ID; null unless applied with -var bastion_enabled=true"
  value       = one(aws_instance.bastion[*].id)
}

output "rds_address" {
  description = "RDS hostname (no port)"
  value       = aws_db_instance.ai_proxy_db.address
}

output "rds_master_secret_arn" {
  description = "ARN of the RDS-managed master user secret"
  value       = aws_db_instance.ai_proxy_db.master_user_secret[0].secret_arn
}

output "ecr_repository_url" {
  description = "Push target for the app image: <url>:<image_tag>"
  value       = aws_ecr_repository.app.repository_url
}

output "docs_bucket" {
  description = "Documents bucket name (changes on every apply)"
  value       = aws_s3_bucket.internal_docs.id
}