# Task 5 — Infrastructure as code

Everything in AWS for this project is defined in [`../infra/`](../infra/) and
created by `terraform apply`. Nothing was clicked together in the console.

**Tool:** Terraform 1.15, AWS provider 6.75. Chosen over CloudFormation
because the same files would work against another cloud provider with a
different provider block, and over scripting the AWS CLI because Terraform
keeps state and can therefore tell the difference between "create this" and
"this already exists and is correct".

## What is under management

23 objects in state: 21 resources and 2 data sources.

| File | Defines |
| --- | --- |
| `versions.tf` | Terraform and provider versions, the provider, the account guard, default tags |
| `variables.tf` | every input, with validation |
| `network.tf` | VPC, internet gateway, public subnet, route table, association |
| `security.tf` | security group and its three rules |
| `compute.tf` | AMI lookup, key pair, EC2 instance, Elastic IP, association |
| `storage.tf` | S3 bucket and its six configuration resources |
| `outputs.tf` | IPs, URLs, instance ID, bucket name |

## Dependencies and relationships

Terraform derives the order from the references between resources. These are
the 24 edges it found:

```
aws_internet_gateway.main                   depends on  aws_vpc.main
aws_subnet.public                           depends on  aws_vpc.main
aws_subnet.public                           depends on  data.aws_availability_zones.available
aws_security_group.web                      depends on  aws_vpc.main
aws_route_table.public                      depends on  aws_internet_gateway.main
aws_route_table_association.public           depends on  aws_route_table.public
aws_route_table_association.public           depends on  aws_subnet.public
aws_vpc_security_group_ingress_rule.http     depends on  aws_security_group.web
aws_vpc_security_group_ingress_rule.ssh      depends on  aws_security_group.web
aws_vpc_security_group_egress_rule.all       depends on  aws_security_group.web
aws_instance.app                            depends on  data.aws_ami.ubuntu
aws_instance.app                            depends on  aws_key_pair.operator
aws_instance.app                            depends on  aws_security_group.web
aws_instance.app                            depends on  aws_subnet.public
aws_eip.app                                 depends on  aws_internet_gateway.main
aws_eip_association.app                     depends on  aws_eip.app
aws_eip_association.app                     depends on  aws_instance.app
aws_s3_bucket.artifacts                     depends on  random_id.bucket_suffix
aws_s3_bucket_public_access_block.artifacts  depends on  aws_s3_bucket.artifacts
aws_s3_bucket_ownership_controls.artifacts   depends on  aws_s3_bucket.artifacts
aws_s3_bucket_versioning.artifacts           depends on  aws_s3_bucket.artifacts
aws_s3_bucket_server_side_encryption_...     depends on  aws_s3_bucket.artifacts
aws_s3_bucket_policy.artifacts               depends on  aws_s3_bucket_public_access_block.artifacts
aws_s3_bucket_lifecycle_configuration...     depends on  aws_s3_bucket_versioning.artifacts
```

Most of these are **implicit**: writing `vpc_id = aws_vpc.main.id` is what
creates the edge. Three are **explicit `depends_on`**, used only where one
resource needs another to exist but never refers to it:

| Explicit dependency | Why it is needed |
| --- | --- |
| `aws_eip.app` → `aws_internet_gateway.main` | an Elastic IP cannot be associated in a VPC with no internet gateway, but the EIP resource never references the gateway, so Terraform would otherwise create them in parallel |
| `aws_s3_bucket_policy.artifacts` → `aws_s3_bucket_public_access_block.artifacts` | S3 can reject a bucket policy it considers public-granting if the public access block is not yet in place |
| `aws_s3_bucket_lifecycle_configuration.artifacts` → `aws_s3_bucket_versioning.artifacts` | the non-current version expiry rule has nothing to act on until versioning exists |

`depends_on` is deliberately rare. Overusing it serialises work that could run
in parallel and hides the real relationships.

## Guard rails in the code

```hcl
# versions.tf - refuses to run against any other AWS account
allowed_account_ids = [var.aws_account_id]
```

```hcl
# variables.tf - refuses to open SSH to the internet
validation {
  condition     = var.ssh_allowed_cidr != "0.0.0.0/0"
  error_message = "Refusing to open SSH to the whole internet. Set ssh_allowed_cidr to your own IP as a /32."
}
```

```hcl
# variables.tf - refuses an instance type that would leave the free tier
validation {
  condition     = contains(["t3.micro", "t3.small", "t4g.micro", "t4g.small"], var.instance_type)
  error_message = "Use a free-tier eligible type: t3.micro, t3.small, t4g.micro or t4g.small."
}
```

There is also a CIDR-format validation on `ssh_allowed_cidr` and a 12-digit
check on `aws_account_id`. All of these fail during `plan`, before anything
reaches AWS.

## State

State is a local `terraform.tfstate`, git-ignored along with `*.tfvars` and
`tfplan`. State files hold resource IDs and any secret the provider touched,
in plain text.

`.terraform.lock.hcl` **is** committed, deliberately. It pins provider
versions so `terraform init` resolves identically everywhere.

**The honest weakness:** local state means one copy, on one laptop, with no
locking and no history. If it is lost, Terraform no longer knows these 21
resources exist and they have to be imported or orphaned. For anything shared
or long-lived this would be an S3 backend with DynamoDB locking and versioning
on the state bucket. It is local here because the project is single-operator
and short-lived, and because a remote backend would mean creating state
infrastructure before any of the infrastructure it tracks.

## The AMI that would have deleted the database

The instance originally took its image straight from a `most_recent` data
source:

```hcl
data "aws_ami" "ubuntu" {
  most_recent = true
  ...
}

resource "aws_instance" "app" {
  ami = data.aws_ami.ubuntu.id
}
```

That reads as "always run a current Ubuntu" and behaves as something else
entirely. `ami` is a replacement-forcing attribute. Canonical publishes a new
Ubuntu image every few weeks, so the data source quietly starts returning a
different id, and the next `terraform apply` destroys the running instance to
build a new one — with nobody having edited a line of Terraform.

This was not hypothetical. A routine drift check returned:

```
# aws_instance.app must be replaced
  ~ ami = "ami-0001537deac7c909b" -> "ami-086cdc5fb4423be9f" # forces replacement
# aws_eip_association.app must be replaced
Plan: 2 to add, 4 to change, 2 to destroy.
```

The claims live in a Docker volume on that instance's root disk. Applying
that plan would have destroyed every claim in the system, during an
assessment, as the result of a command whose entire purpose is to confirm
nothing has changed.

The fix is to pin the id in a variable and keep the data source for looking
up what is current:

```hcl
locals {
  ami_id = var.ami_id != "" ? var.ami_id : data.aws_ami.ubuntu.id
}
```

After pinning, the same check reports `0 to add, 2 to change, 0 to destroy`.
Moving to a newer image is now editing `ami_id`, reading the plan, and
deciding — which is what replacing a server should involve.

Two things worth drawing out of this:

- **`most_recent = true` is a trap in any replacement-forcing position.** It
  is safe for choosing an image on a first apply and unsafe for tracking one
  afterwards. The same applies to any data source whose value moves on its
  own.
- **The drift check is what found it.** Running `terraform plan` on a stack
  nobody has edited looks pointless, and it is the only reason this was
  caught before an apply rather than after one. A plan that reports
  destruction when you changed nothing is the signal.

What is still missing, and is the honest gap here: the database lives on the
instance, so the instance is not actually disposable. Pinning the AMI avoids
the accident, but the real answer is that claims should not be on a server
that infrastructure code is entitled to replace. Managed Postgres, or at
minimum a separate EBS volume with `prevent_destroy`, is where this would go
next.

## How it was verified

```bash
terraform fmt -check -recursive    # clean
terraform validate                 # Success
terraform plan -detailed-exitcode  # exit 0: no drift
```

### Idempotence

After `apply`, `terraform plan` reports **no changes**. Running `apply` again
creates nothing.

### Drift detection and repair

The real test of infrastructure as code is what happens when someone changes
the infrastructure without it. The HTTP ingress rule was deleted directly with
the AWS CLI:

```bash
aws ec2 revoke-security-group-ingress --group-id sg-... --security-group-rule-ids sgr-...
```

| Step | Result |
| --- | --- |
| Before | site returns 200, `plan` exit code 0 |
| Rule revoked out of band | rule count 0, **site unreachable** |
| `terraform plan` | exit code **2**, `1 to add, 0 to change, 0 to destroy` |
| `terraform apply` | rule recreated in 2s |
| After | rule count 1, **site returns 200**, `plan` exit code 0 |

The restored rule is identical, not approximate — same port, same CIDR, same
description:

```
CIDR                Desc                             Port
0.0.0.0/0           Public web traffic to Nginx      80
203.0.113.10/32   SSH from the operator IP only    22
```

8 checks, all passing.

### Teardown

`terraform plan -destroy` reports `0 to add, 0 to change, 21 to destroy`, and
Terraform removes them in reverse dependency order, so the VPC goes last.

```bash
cd infra && terraform destroy
```
