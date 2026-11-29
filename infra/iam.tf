# ECS Policies
#######################################################
data "aws_iam_policy_document" "ecs_assume_role_policy" {
  statement {
    actions = [
      "sts:AssumeRole",
    ]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "read_secrets_role_policy" {
  statement {
    actions = [
      "secretsmanager:GetSecretValue",
    ]

    resources = [
      aws_secretsmanager_secret.anthropic_api_key.arn,
      aws_secretsmanager_secret.jwt_signing_key.arn,
    ]
  }
}

data "aws_iam_policy_document" "read_s3_role_policy" {
  statement {
    actions = [
      "s3:GetObject",
    ]

    resources = [
      "${aws_s3_bucket.internal_docs.arn}/docs/*",
    ]
  }
}

resource "aws_iam_role" "ecs_task_execution" {
  name = "ecs_task_execution"

  description = "Task execution role is used by the ECS agent, not app code."

  assume_role_policy = data.aws_iam_policy_document.ecs_assume_role_policy.json
}

resource "aws_iam_role" "ecs_task_runtime" {
  name = "ecs_task_runtime"

  description = "Task role is what application code assumes at runtime"

  assume_role_policy = data.aws_iam_policy_document.ecs_assume_role_policy.json
}

resource "aws_iam_role_policy" "ecs_task_execution_policy" {
  name = "ecs_task_execution_policy"
  role = aws_iam_role.ecs_task_execution.id

  policy = data.aws_iam_policy_document.read_secrets_role_policy.json
}

resource "aws_iam_role_policy" "ecs_task_runtime_policy" {
  name = "ecs_task_runtime_policy"
  role = aws_iam_role.ecs_task_runtime.id

  policy = data.aws_iam_policy_document.read_s3_role_policy.json
}

# Ingest Policies
####################################
data "aws_caller_identity" "current" {}

data "aws_iam_policy_document" "ingest_assume_role" {
  statement {
    actions = [
      "sts:AssumeRole",
    ]

    principals {
      type        = "AWS"
      identifiers = [data.aws_caller_identity.current.arn]
    }
  }
}

resource "aws_iam_role" "ingest_app" {
  name = "ingest_app_role"
  description = "Assumed by the deploy user for local ingest; writes docs/* and connects as ingest_app."

  assume_role_policy = data.aws_iam_policy_document.ingest_assume_role.json
}

data "aws_iam_policy_document" "ingest_app_permissions" {
  statement {
    effect = "Allow"
    actions = [
      "s3:PutObject",
      "s3:PutObjectTagging"
    ]
    resources = ["${aws_s3_bucket.internal_docs.arn}/docs/*"]
  }

  statement {
    effect  = "Allow"
    actions = ["rds-db:connect"]
    resources = [
      "arn:aws:rds-db:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:dbuser:${aws_db_instance.ai_proxy_db.resource_id}/ingest_app"
    ]
  }
}

resource "aws_iam_role_policy" "ingest_app_inline" {
  name   = "ingest_app_permissions"
  role   = aws_iam_role.ingest_app.id
  policy = data.aws_iam_policy_document.ingest_app_permissions.json
}