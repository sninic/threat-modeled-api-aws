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

# Execution role: used by the ECS agent (secret injection, image pull, awslogs).
data "aws_iam_policy_document" "ecs_task_execution_permissions" {
  statement {
    sid = "InjectSecrets"
    actions = [
      "secretsmanager:GetSecretValue",
    ]

    resources = [
      aws_secretsmanager_secret.anthropic_api_key.arn,
      aws_secretsmanager_secret.jwt_signing_key.arn,
    ]
  }

  # Image pull from the one repository.
  statement {
    sid = "EcrPullThisRepo"
    actions = [
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]

    resources = [
      aws_ecr_repository.app.arn,
    ]
  }

  # GetAuthorizationToken has no resource-level permissions; AWS accepts only "*".
  statement {
    sid = "EcrAuthToken"
    actions = [
      "ecr:GetAuthorizationToken",
    ]

    resources = ["*"]
  }

  # awslogs. Stream names are generated per task, so the stream part can't be
  # listed; scoped to the one log group. The arn attribute has no ":*" suffix
  # (the provider strips it), so this is "<group ARN>:*".
  statement {
    sid = "AwslogsAuditGroup"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]

    resources = [
      "${aws_cloudwatch_log_group.audit.arn}:*",
    ]
  }
}

# Task role: what application code runs as.
data "aws_iam_policy_document" "ecs_task_runtime_permissions" {
  statement {
    sid = "ReadDocs"
    actions = [
      "s3:GetObject",
    ]

    resources = [
      "${aws_s3_bucket.internal_docs.arn}/docs/*",
    ]
  }

  # IAM DB auth as the two app roles only: not ingest_app, not master.
  statement {
    sid = "RdsConnectAppRoles"
    actions = [
      "rds-db:connect",
    ]

    resources = [
      "arn:aws:rds-db:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:dbuser:${aws_db_instance.ai_proxy_db.resource_id}/auth_app",
      "arn:aws:rds-db:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:dbuser:${aws_db_instance.ai_proxy_db.resource_id}/docs_app",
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

  policy = data.aws_iam_policy_document.ecs_task_execution_permissions.json
}

resource "aws_iam_role_policy" "ecs_task_runtime_policy" {
  name = "ecs_task_runtime_policy"
  role = aws_iam_role.ecs_task_runtime.id

  policy = data.aws_iam_policy_document.ecs_task_runtime_permissions.json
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