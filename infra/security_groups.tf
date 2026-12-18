# -------------------------------------------------------------
# Security Groups
# -------------------------------------------------------------

data "aws_region" "current" {}

data "aws_ec2_managed_prefix_list" "s3" {
  name = "com.amazonaws.${data.aws_region.current.name}.s3"
}

resource "aws_security_group" "alb" {
  name        = "alb-security-group"
  description = "Controls traffic entering ALB"
  vpc_id      = aws_vpc.main.id

  tags = { Name = "alb-sg" }
}

resource "aws_security_group" "ecs" {
  name        = "ecs-tasks-security-group"
  description = "Controls traffic entering ECS Tasks"
  vpc_id      = aws_vpc.main.id

  tags = { Name = "ecs-tasks-sg" }
}

resource "aws_security_group" "rds" {
  name        = "rds-security-group"
  description = "Controls traffic entering RDS"
  vpc_id      = aws_vpc.main.id

  tags = { Name = "rds-sg" }
}

# -------------------------------------------------------------
# ALB Rules
# -------------------------------------------------------------

# ALB Inbound: Allow public traffic to port 443 https
resource "aws_vpc_security_group_ingress_rule" "alb_ingress_443" {
  security_group_id = aws_security_group.alb.id

  cidr_ipv4   = "0.0.0.0/0"
  ip_protocol = "tcp"
  from_port   = 443
  to_port     = 443
  description = "Allow public inbound traffic to ALB on 443 https"
}

# ALB Outbound: Route port 8000 to ECS security group
resource "aws_vpc_security_group_egress_rule" "alb_to_ecs_8000" {
  security_group_id = aws_security_group.alb.id

  referenced_security_group_id = aws_security_group.ecs.id

  ip_protocol = "tcp"
  from_port   = 8000
  to_port     = 8000
  description = "Allow ALB to route traffic outbound to ECS tasks on 8000 uvicorn"
}

# -------------------------------------------------------------
# ECS Rules
# -------------------------------------------------------------

# ECS Inbound: Accept port 8000 only from the ALB security group
resource "aws_vpc_security_group_ingress_rule" "ecs_from_alb_8000" {
  security_group_id = aws_security_group.ecs.id

  referenced_security_group_id = aws_security_group.alb.id

  ip_protocol = "tcp"
  from_port   = 8000
  to_port     = 8000
  description = "Allow inbound traffic from ALB on port 8000"
}

# ECS Outbound: Allow traffic to Anthropic API (overlaps with ecs_to_internet)
resource "aws_vpc_security_group_egress_rule" "ecs_to_anthropic" {
  security_group_id = aws_security_group.ecs.id

  cidr_ipv4   = "160.79.104.0/23"
  ip_protocol = "tcp"
  from_port   = 443
  to_port     = 443
  description = "Allow outbound traffic to Anthropic vendor"
}

# ECS Outbound: Allow traffic to S3 (overlaps with ecs_to_internet)
resource "aws_vpc_security_group_egress_rule" "ecs_to_s3" {
  security_group_id = aws_security_group.ecs.id

  prefix_list_id = data.aws_ec2_managed_prefix_list.s3.id

  ip_protocol = "tcp"
  from_port   = 443
  to_port     = 443
  description = "Allow outbound traffic to S3"
}

# ECS Outbound: Allow traffic to CloudWatch, ECR, Secrets Manager, and anything else over the internet
# Anthropic and S3 rules are unenforced while this rule exists
resource "aws_vpc_security_group_egress_rule" "ecs_to_internet" {
  security_group_id = aws_security_group.ecs.id

  cidr_ipv4   = "0.0.0.0/0"
  ip_protocol = "tcp"
  from_port   = 443
  to_port     = 443
  description = "Allow outbound traffic to public internet over 443"
}

# ECS Outbound: Allow traffic to RDS Postgres
resource "aws_vpc_security_group_egress_rule" "ecs_to_rds_postgres" {
  security_group_id = aws_security_group.ecs.id

  referenced_security_group_id = aws_security_group.rds.id

  ip_protocol = "tcp"
  from_port   = 5432
  to_port     = 5432
  description = "Allow outbound traffic to RDS postgres"
}

# -------------------------------------------------------------
# RDS Rules
# -------------------------------------------------------------

# RDS Inbound: Allow traffic to RDS Postgres from ECS
resource "aws_vpc_security_group_ingress_rule" "rds_postgres_from_ecs" {
  security_group_id = aws_security_group.rds.id

  referenced_security_group_id = aws_security_group.ecs.id

  ip_protocol = "tcp"
  from_port   = 5432
  to_port     = 5432
  description = "Allow inbound traffic from ecs to RDS Postgres"
}