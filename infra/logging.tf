# Layer 6: audit log destination. The awslogs driver (ecs.tf), acting as the
# execution role, ships container stdout here. The task role has no logs
# permission (cloud_design_decisions.md, Logging).

resource "aws_cloudwatch_log_group" "audit" {
  name = "/ai-proxy/audit"

  # Destroyed with the stack each session anyway; the value only matters if
  # the stack is left up. Encrypted at rest by CloudWatch's default key.
  retention_in_days = 30
}