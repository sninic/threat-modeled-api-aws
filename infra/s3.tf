resource "aws_s3_bucket" "internal_docs" {
  bucket_prefix = "ai-proxy-docs-"

  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "internal_docs" {
  bucket = aws_s3_bucket.internal_docs.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "allow_ssl_only" {
  statement {
    sid    = "EnforceTLS"
    effect = "Deny"

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.internal_docs.arn,
      "${aws_s3_bucket.internal_docs.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "internal_docs_policy" {
  bucket = aws_s3_bucket.internal_docs.id
  policy = data.aws_iam_policy_document.allow_ssl_only.json

  depends_on = [aws_s3_bucket_public_access_block.internal_docs]
}
