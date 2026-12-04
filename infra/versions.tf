terraform {
  required_version = ">= 1.9"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    # Only used to give the bucket a unique name suffix.
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile

  # Hard stop. If the resolved credentials belong to any other account,
  # Terraform refuses to plan or apply. This is what stops a stray AWS_PROFILE
  # or a leftover default profile from creating these resources in a work
  # account by mistake.
  allowed_account_ids = [var.aws_account_id]

  default_tags {
    tags = {
      Project   = var.project_name
      ManagedBy = "terraform"
      Purpose   = "devops-assessment"
    }
  }
}
