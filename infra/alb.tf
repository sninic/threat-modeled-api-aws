# -------------------------------------------------------------
# ALB
# -------------------------------------------------------------
resource "aws_lb" "main_alb" {
  name               = "ai-proxy-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]

  drop_invalid_header_fields = true

  subnets = [aws_subnet.public_1.id, aws_subnet.public_2.id]
}

# -------------------------------------------------------------
# ALB Target
# -------------------------------------------------------------
resource "aws_lb_target_group" "tg" {
  name        = "main-target-group"
  port        = 8000
  protocol    = "HTTPS"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"

  health_check {
    enabled             = true
    path                = "/health"
    protocol            = "HTTPS"
    port                = "traffic-port"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 3
    unhealthy_threshold = 3
    matcher             = "200-299"
  }
}

# -------------------------------------------------------------
# ALB Listener
# -------------------------------------------------------------
resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.main_alb.arn
  port              = "443"
  protocol          = "HTTPS"

  ssl_policy      = "ELBSecurityPolicy-TLS13-1-2-Res-PQ-2025-09"
  certificate_arn = aws_acm_certificate_validation.cert_verify.certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.tg.arn
  }
}

# -------------------------------------------------------------
# rt53 zone Lookup
# -------------------------------------------------------------
data "aws_route53_zone" "primary" {
  name         = var.domain_name
  private_zone = false
}

# -------------------------------------------------------------
# ACM Cert
# -------------------------------------------------------------
resource "aws_acm_certificate" "cert" {
  domain_name       = var.domain_name
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

# -------------------------------------------------------------
# DNS Validation
# -------------------------------------------------------------
resource "aws_route53_record" "cert_validation" {
  for_each = {
    for dvo in aws_acm_certificate.cert.domain_validation_options : dvo.domain_name => {
      name   = dvo.resource_record_name
      record = dvo.resource_record_value
      type   = dvo.resource_record_type
    }
  }

  allow_overwrite = true
  name            = each.value.name
  records         = [each.value.record]
  ttl             = 60
  type            = each.value.type
  zone_id         = data.aws_route53_zone.primary.zone_id
}

# -------------------------------------------------------------
# ACM Cert validation
# -------------------------------------------------------------
resource "aws_acm_certificate_validation" "cert_verify" {
  certificate_arn         = aws_acm_certificate.cert.arn
  validation_record_fqdns = [for record in aws_route53_record.cert_validation : record.fqdn]
}

# -------------------------------------------------------------
# rt 53 alias point towards alb
# -------------------------------------------------------------
resource "aws_route53_record" "alb_alias" {
  zone_id = data.aws_route53_zone.primary.zone_id
  name    = var.domain_name
  type    = "A"

  alias {
    name                   = aws_lb.main_alb.dns_name
    zone_id                = aws_lb.main_alb.zone_id
    evaluate_target_health = true
  }
}