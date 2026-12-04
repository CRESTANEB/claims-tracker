# Bucket names are global across all of AWS, so the name needs something
# unique in it. A random suffix rather than the account number, which would
# tell anyone who saw the name which account owns it.
resource "random_id" "bucket_suffix" {
  byte_length = 4
}

resource "aws_s3_bucket" "artifacts" {
  bucket = "${var.project_name}-${random_id.bucket_suffix.hex}"

  tags = { Name = "${var.project_name}-artifacts" }
}

# Nothing in this bucket is ever public. All four settings on, so a bad policy
# or a stray ACL cannot make an object public by accident.
resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# BucketOwnerEnforced switches ACLs off completely: access is decided by
# policies and IAM only. This is what makes "never share with a public ACL"
# something the bucket enforces rather than something we remember.
resource "aws_s3_bucket_ownership_controls" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Keeps old copies when an object is overwritten, so a bad deploy artifact or
# a damaged backup can be rolled back to the previous version.
resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    apply_server_side_encryption_by_default {
      # SSE-S3. Enough for build artifacts and synthetic data, and it has no
      # per-request key charge. Real patient data would want SSE-KMS with a
      # customer-managed key so that key use is logged and revocable.
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

# Versioning keeps every overwrite forever unless something removes them, and
# failed multipart uploads are billed while they sit there incomplete.
resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  # The versioning resource must exist first or the rule has nothing to act on.
  depends_on = [aws_s3_bucket_versioning.artifacts]

  rule {
    id     = "expire-old-versions"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }

  rule {
    id     = "abort-incomplete-uploads"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

# Refuses any request that is not over TLS. Without it, a client could be
# talked into using plain HTTP and send its credentials in the clear.
resource "aws_s3_bucket_policy" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  # Public access block must be in place first, or S3 can reject a policy it
  # considers public-granting.
  depends_on = [aws_s3_bucket_public_access_block.artifacts]

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource = [
          aws_s3_bucket.artifacts.arn,
          "${aws_s3_bucket.artifacts.arn}/*",
        ]
        Condition = {
          Bool = { "aws:SecureTransport" = "false" }
        }
      },
    ]
  })
}
