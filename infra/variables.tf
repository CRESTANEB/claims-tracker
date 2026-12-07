variable "aws_region" {
  description = "Region everything is created in. The project's SCPs restrict regional services to its home region, so this must stay eu-north-1."
  type        = string
  default     = "eu-north-1"
}

variable "aws_profile" {
  description = "Named AWS CLI profile to use. Set this explicitly so the default credential chain cannot pick up an unrelated account."
  type        = string
  default     = "crestaneb"
}

variable "aws_account_id" {
  description = "The 12-digit account these resources belong in. Terraform refuses to run against any other account."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "aws_account_id must be exactly 12 digits."
  }
}

variable "project_name" {
  description = "Prefix for resource names and tags."
  type        = string
  default     = "claims-tracker"
}

variable "vpc_cidr" {
  description = "Address range for the VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "public_subnet_cidr" {
  description = "Address range for the public subnet. Must sit inside vpc_cidr."
  type        = string
  default     = "10.20.1.0/24"
}

variable "instance_type" {
  description = "EC2 size. t3.small, because the box runs the application, Postgres, Prometheus, Grafana and Alertmanager together; measured on t3.micro there was only 381 MiB free, and the monitoring stack needs about 400 MiB."
  type        = string
  default     = "t3.small"

  validation {
    condition     = contains(["t3.micro", "t3.small", "t4g.micro", "t4g.small"], var.instance_type)
    error_message = "Use a free-tier eligible type: t3.micro, t3.small, t4g.micro or t4g.small."
  }
}

variable "root_volume_gb" {
  description = "Root disk size. Free tier covers 30 GB of gp3 in total; 20 leaves room for Prometheus and Grafana data in Task 7."
  type        = number
  default     = 20
}

variable "ssh_allowed_cidr" {
  description = "The ONLY address range allowed to reach port 22. Use your own public IP as a /32, e.g. 41.90.1.2/32. Find it with: curl -s https://checkip.amazonaws.com"
  type        = string

  validation {
    condition     = var.ssh_allowed_cidr != "0.0.0.0/0"
    error_message = "Refusing to open SSH to the whole internet. Set ssh_allowed_cidr to your own IP as a /32."
  }

  validation {
    condition     = can(cidrnetmask(var.ssh_allowed_cidr))
    error_message = "ssh_allowed_cidr must be valid CIDR notation, for example 41.90.1.2/32."
  }
}

variable "ssh_public_key_path" {
  description = "Path to the PUBLIC half of your SSH key. The private key never leaves your machine and is never read by Terraform."
  type        = string
  default     = "~/.ssh/claims-tracker.pub"
}

variable "app_port" {
  description = "Port the application listens on, on the instance's loopback address. Nginx proxies to it. Never opened in the security group."
  type        = number
  default     = 8000
}

variable "github_repo" {
  description = "The only repository and branch allowed to assume the deploy role, as owner/name."
  type        = string
  default     = "CRESTANEB/claims-tracker"

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repo))
    error_message = "github_repo must be in the form owner/name."
  }
}

variable "github_org_id" {
  description = "Numeric id of the GitHub organisation. Part of the immutable OIDC subject claim. Find it with: gh api orgs/<org> --jq .id"
  type        = string
  default     = "313298177"
}

variable "github_repo_id" {
  description = "Numeric id of the GitHub repository. Part of the immutable OIDC subject claim. Find it with: gh api repos/<owner>/<name> --jq .id"
  type        = string
  default     = "1483123336"
}

variable "github_branch" {
  description = "The only branch whose workflow runs may assume the deploy role."
  type        = string
  default     = "main"
}

variable "alert_email" {
  description = "Address CloudWatch alarms are emailed to. Leave empty to create the topic without a subscription. AWS sends a confirmation link that must be clicked before anything is delivered."
  type        = string
  default     = ""

  validation {
    condition     = var.alert_email == "" || can(regex("^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$", var.alert_email))
    error_message = "alert_email must be a valid email address, or empty."
  }
}

variable "ami_id" {
  description = <<-DESC
    AMI for the app instance, pinned on purpose.

    Left empty, the newest Ubuntu 24.04 image is looked up instead. That is
    fine for a first apply and wrong for a running instance: Canonical
    publishes new images regularly, so the looked-up id changes on its own and
    `ami` forces replacement. An apply that nobody meant to be destructive
    then destroys the instance and the volume holding the claims.

    Moving to a newer image is changing this value, seeing the replacement in
    the plan, and deciding to go ahead.
  DESC
  type        = string
  default     = "ami-0001537deac7c909b"

  validation {
    condition     = var.ami_id == "" || can(regex("^ami-[0-9a-f]{8,17}$", var.ami_id))
    error_message = "ami_id must be empty or a valid AMI id, such as ami-0001537deac7c909b."
  }
}
