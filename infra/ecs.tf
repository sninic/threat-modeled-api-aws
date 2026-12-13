# Layer 6: Fargate service behind the ALB.
#
# Session B order (desired count starts at 0, so no task tries to start before
# the image and secret values exist):
#   1. plan/apply with -var bastion_enabled=true -var image_tag=<tag>
#   2. scripts/rebuild.sh (secret values, bootstrap, first admin)
#   3. docker build + push <ecr_repository_url>:<tag>
#   4. plan/apply again with the same vars plus -var app_desired_count=1

variable "image_tag" {
  type        = string
  description = "Tag of the pushed image (tags are immutable in ECR); e.g. the short git SHA"
}

variable "app_desired_count" {
  type        = number
  description = "Running tasks. 0 until the image is pushed and secrets are put"
  default     = 0
}

resource "aws_ecs_cluster" "main" {
  name = "ai-proxy"
}

resource "aws_ecs_task_definition" "app" {
  family                   = "ai-proxy"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512

  execution_role_arn = aws_iam_role.ecs_task_execution.arn
  task_role_arn      = aws_iam_role.ecs_task_runtime.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  # Writable scratch space for the entrypoint's TLS key pair; the root
  # filesystem is read-only.
  volume {
    name = "tmp"
  }

  container_definitions = jsonencode([
    {
      name      = "app"
      image     = "${aws_ecr_repository.app.repository_url}:${var.image_tag}"
      essential = true

      portMappings = [
        { containerPort = 8000, protocol = "tcp" }
      ]

      readonlyRootFilesystem = true
      mountPoints = [
        { sourceVolume = "tmp", containerPath = "/tmp", readOnly = false }
      ]

      # Injected by the ECS agent with the execution role. Names match
      # app/config.py (pydantic-settings matches env vars case-insensitively).
      secrets = [
        { name = "JWT_SECRET", valueFrom = aws_secretsmanager_secret.jwt_signing_key.arn },
        { name = "ANTHROPIC_API_KEY", valueFrom = aws_secretsmanager_secret.anthropic_api_key.arn },
      ]

      # No DB_HOSTADDR / DB_CONNECT_PORT: those are tunnel-only.
      environment = [
        { name = "AWS_REGION", value = data.aws_region.current.name },
        { name = "DB_HOST", value = aws_db_instance.ai_proxy_db.address },
        { name = "DB_CA_BUNDLE", value = "/srv/certs/rds-global-bundle.pem" },
        { name = "DOCS_BUCKET", value = aws_s3_bucket.internal_docs.id },
      ]

      # Fail open by decision (cloud_design_decisions.md, Logging): mode set
      # explicitly. uvicorn's access log stays on and lands here too; audit
      # events are selected by log_type = "audit".
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.audit.name
          "awslogs-region"        = data.aws_region.current.name
          "awslogs-stream-prefix" = "app"
          "mode"                  = "non-blocking"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "app" {
  name             = "ai-proxy"
  cluster          = aws_ecs_cluster.main.id
  task_definition  = aws_ecs_task_definition.app.arn
  launch_type      = "FARGATE"
  platform_version = "LATEST"
  desired_count    = var.app_desired_count

  # ECS Exec was cut in favour of the bastion; explicit so the plan shows it.
  enable_execute_command = false

  network_configuration {
    subnets          = [aws_subnet.private_1.id, aws_subnet.private_2.id]
    security_groups  = [aws_security_group.ecs.id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.tg.arn
    container_name   = "app"
    container_port   = 8000
  }

  # Startup does no DB work, but the ALB needs 3 x 30s probes to mark the
  # target healthy; this stops ECS replacing the task during that window.
  health_check_grace_period_seconds = 60

  # Stop retrying a task that can't start (bad image, missing secret value)
  # instead of looping. Nothing to roll back to on a first deploy.
  deployment_circuit_breaker {
    enable   = true
    rollback = false
  }

  # The target group must be attached to a listener before a service can use
  # it; the policies must exist before the agent pulls and injects.
  depends_on = [
    aws_lb_listener.https,
    aws_iam_role_policy.ecs_task_execution_policy,
    aws_iam_role_policy.ecs_task_runtime_policy,
  ]
}