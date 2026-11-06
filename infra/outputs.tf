# Read by scripts/rebuild.sh. None of these are secret values:
# rds_master_secret_arn is the ARN of the RDS-managed secret, not the password.
#
# RENAME: `aws_db_instance.main` and `aws_instance.bastion` must match the
# resource names in your rds.tf and bastion.tf.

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