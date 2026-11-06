resource "aws_db_subnet_group" "main" {
  name       = "main"
  subnet_ids = [aws_subnet.private_1.id, aws_subnet.private_2.id]
}

resource "aws_db_instance" "ai_proxy_db" {
  allocated_storage = 20
  db_name           = "ai_proxy_db"

  engine         = "postgres"
  engine_version = "18"
  instance_class = "db.t4g.micro"

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.rds.id, ]

  publicly_accessible                 = false
  storage_encrypted                   = true
  iam_database_authentication_enabled = true

  skip_final_snapshot     = true
  deletion_protection     = false
  backup_retention_period = 0

  manage_master_user_password = true
  username = "ai_proxy_admin"
}

