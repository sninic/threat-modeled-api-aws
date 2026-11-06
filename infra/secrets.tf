resource "aws_secretsmanager_secret" "jwt_signing_key" {
  name = "ai_proxy/jwt_signing_key"

  description = "Signing key for issuing client jwt tokens"

  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret" "anthropic_api_key" {
  name = "ai_proxy/anthropic_api_key"

  description = "API key for Anthropic vendor API"

  recovery_window_in_days = 0
}
