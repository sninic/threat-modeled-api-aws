variable "bastion_enabled" {
  type    = bool
  default = false
}

# AWS-published pointer to the current AL2023 image; SSM agent is preinstalled.
# arm64 to match t4g.
data "aws_ssm_parameter" "al2023_arm64" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = [
      "sts:AssumeRole",
    ]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "bastion" {
  count              = var.bastion_enabled ? 1 : 0
  name               = "bastion-ssm"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

resource "aws_iam_role_policy_attachment" "bastion_ssm" {
  count      = var.bastion_enabled ? 1 : 0
  role       = aws_iam_role.bastion[0].name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# EC2 can't take a role directly; the profile is the wrapper it attaches.
resource "aws_iam_instance_profile" "bastion" {
  count = var.bastion_enabled ? 1 : 0
  name  = "bastion-ssm"
  role  = aws_iam_role.bastion[0].name
}

resource "aws_security_group" "bastion" {
  count  = var.bastion_enabled ? 1 : 0
  name   = "bastion"
  vpc_id = aws_vpc.main.id
}

resource "aws_vpc_security_group_egress_rule" "bastion_ssm_endpoints" {
  count = var.bastion_enabled ? 1 : 0

  security_group_id = aws_security_group.bastion[0].id

  cidr_ipv4   = "0.0.0.0/0"
  ip_protocol = "tcp"
  from_port   = 443
  to_port     = 443
  description = "Allow bastion SSM endpoint via NAT"
}

resource "aws_vpc_security_group_egress_rule" "bastion_to_rds" {
  count = var.bastion_enabled ? 1 : 0

  security_group_id = aws_security_group.bastion[0].id

  referenced_security_group_id = aws_security_group.rds.id

  ip_protocol = "tcp"
  from_port   = 5432
  to_port     = 5432
  description = "Allow outbound traffic to RDS Postgres"
}

resource "aws_vpc_security_group_ingress_rule" "rds_postgres_from_bastion" {
  count = var.bastion_enabled ? 1 : 0

  security_group_id = aws_security_group.rds.id

  referenced_security_group_id = aws_security_group.bastion[0].id

  ip_protocol = "tcp"
  from_port   = 5432
  to_port     = 5432
  description = "Allow inbound traffic from bastion to RDS Postgres"
}

resource "aws_instance" "bastion" {
  count                       = var.bastion_enabled ? 1 : 0
  ami                         = data.aws_ssm_parameter.al2023_arm64.insecure_value
  instance_type               = "t4g.nano"
  subnet_id                   = aws_subnet.private_1.id
  vpc_security_group_ids      = [aws_security_group.bastion[0].id]
  iam_instance_profile        = aws_iam_instance_profile.bastion[0].name
  associate_public_ip_address = false

  metadata_options {
    http_tokens = "required"   # IMDSv2
  }
}

# one() returns null when count = 0, so this doesn't break routine plans.
output "bastion_instance_id" {
  value = one(aws_instance.bastion[*].id)
}