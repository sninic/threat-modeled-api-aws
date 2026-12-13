# Layer 5: private image repository. Build-time precursor, not on the DFD.

resource "aws_ecr_repository" "app" {
  name = "ai-proxy"

  # A tag can't be re-pointed at a different image after push, so the task
  # definition's tag means one image.
  image_tag_mutability = "IMMUTABLE"

  # Destroy-every-session discipline: delete the repo even with images in it.
  force_delete = true

  # Image scanning is deferred (definition of done); explicit so the plan
  # shows it is off by choice.
  image_scanning_configuration {
    scan_on_push = false
  }

  # ECR default; explicit so the plan shows it.
  encryption_configuration {
    encryption_type = "AES256"
  }
}