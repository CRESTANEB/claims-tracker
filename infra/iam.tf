data "aws_caller_identity" "current" {}

locals {
  github_owner = split("/", var.github_repo)[0]
  github_name  = split("/", var.github_repo)[1]

  # GitHub issues an immutable subject claim: each name is followed by its
  # numeric id (confirmed with
  # `gh api repos/<owner>/<name>/actions/oidc/customization/sub`, which reports
  # use_immutable_subject = true). Matching the ids rather than the names means
  # the trust survives a rename, and cannot be taken over by someone
  # re-registering a name that was given up. Matching the name-only form would
  # simply never match, which is how the first pipeline run failed.
  github_oidc_subject = join("", [
    "repo:${local.github_owner}@${var.github_org_id}",
    "/${local.github_name}@${var.github_repo_id}",
    ":ref:refs/heads/${var.github_branch}",
  ])
}

# ---------------------------------------------------------------------------
# GitHub Actions: short-lived credentials through OIDC, no stored access keys
# ---------------------------------------------------------------------------

# Lets GitHub's token service vouch for a workflow run. Without this, the only
# way to give Actions AWS access is a long-lived IAM user access key stored as
# a repository secret.
resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]

  tags = { Name = "${var.project_name}-github-oidc" }
}

data "aws_iam_policy_document" "github_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    # Must be the token this role is meant for, not any OIDC token.
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # The narrow part. Only a run on one branch of this one repository can
    # assume the role. Without this condition any GitHub repository in the
    # world could assume it.
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [local.github_oidc_subject]
    }
  }
}

resource "aws_iam_role" "github_actions" {
  name               = "${var.project_name}-github-actions"
  description        = "Assumed by GitHub Actions through OIDC to publish artifacts and trigger a deploy"
  assume_role_policy = data.aws_iam_policy_document.github_assume.json

  tags = { Name = "${var.project_name}-github-actions" }
}

data "aws_iam_policy_document" "github_actions" {
  # Upload build artifacts, read them back to verify, and remove monitoring
  # files that have been deleted from the repository. DeleteObject is scoped
  # to the artifacts prefix, so the pipeline cannot touch the backups.
  statement {
    sid       = "PublishArtifacts"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.artifacts.arn}/artifacts/*"]
  }

  statement {
    sid       = "ListArtifactPrefix"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.artifacts.arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["artifacts/*"]
    }
  }

  # Run the deploy on the instance. Scoped to this one instance and the one
  # shell document, so the role cannot run commands on anything else.
  statement {
    sid     = "DeployViaSSM"
    effect  = "Allow"
    actions = ["ssm:SendCommand"]
    resources = [
      "arn:aws:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:instance/${aws_instance.app.id}",
      "arn:aws:ssm:${var.aws_region}::document/AWS-RunShellScript",
    ]
  }

  # Read back whether the deploy worked. These calls take a command id that
  # the caller already has, so they cannot be scoped to a resource.
  statement {
    sid       = "ReadCommandResult"
    effect    = "Allow"
    actions   = ["ssm:GetCommandInvocation", "ssm:ListCommandInvocations"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "github_actions" {
  name   = "${var.project_name}-github-actions"
  role   = aws_iam_role.github_actions.id
  policy = data.aws_iam_policy_document.github_actions.json
}

# ---------------------------------------------------------------------------
# The instance: lets SSM reach it, and lets it read its own build artifacts
# ---------------------------------------------------------------------------

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "app" {
  name               = "${var.project_name}-instance"
  description        = "Attached to the application instance"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json

  tags = { Name = "${var.project_name}-instance" }
}

# The AWS-managed policy the SSM agent needs to register the instance and
# receive commands. Without it the agent runs but never appears in SSM, and
# the deploy has no way in.
resource "aws_iam_role_policy_attachment" "app_ssm" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "app_s3_read" {
  # Read only, and only the artifacts prefix. The instance cannot write to the
  # bucket or read the backups.
  statement {
    sid       = "ReadArtifacts"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.artifacts.arn}/artifacts/*"]
  }

  statement {
    sid       = "ListArtifactPrefix"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.artifacts.arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["artifacts/*"]
    }
  }
}

resource "aws_iam_role_policy" "app_s3_read" {
  name   = "${var.project_name}-s3-read"
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app_s3_read.json
}

# An instance profile is the wrapper that lets an EC2 instance assume a role.
resource "aws_iam_instance_profile" "app" {
  name = "${var.project_name}-instance"
  role = aws_iam_role.app.name

  tags = { Name = "${var.project_name}-instance" }
}
