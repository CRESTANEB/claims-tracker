# Finds the newest Ubuntu 24.04 image. Used to CHOOSE an AMI, not to track
# one: see the pinning note below and in variables.tf.
data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical's official account ID

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd*/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

locals {
  # Wiring `ami` straight to a most_recent data source looks convenient and is
  # a trap. Canonical publishes a new Ubuntu image every few weeks; the data
  # source then returns a different id, `ami` forces replacement, and the next
  # apply destroys a running instance -- including the Docker volume holding
  # the claims -- without anyone having changed a line of Terraform.
  #
  # That is exactly what happened here: an apply planned 2 to destroy purely
  # because a new image had been published upstream.
  #
  # So the id is pinned in a variable, and the data source is kept to look up
  # what the current image is. Moving to a newer one is then a deliberate edit
  # with a visible plan, which is what replacing a server should be.
  ami_id = var.ami_id != "" ? var.ami_id : data.aws_ami.ubuntu.id
}

# Only the public half is uploaded. The private key stays on the laptop and
# Terraform never reads it, so it cannot end up in state.
resource "aws_key_pair" "operator" {
  key_name   = "${var.project_name}-key"
  public_key = file(pathexpand(var.ssh_public_key_path))

  tags = { Name = "${var.project_name}-key" }
}

resource "aws_instance" "app" {
  ami           = local.ami_id
  instance_type = var.instance_type
  subnet_id     = aws_subnet.public.id
  key_name      = aws_key_pair.operator.key_name

  vpc_security_group_ids = [aws_security_group.web.id]

  # Lets the SSM agent register the instance, and lets the deploy read its
  # build artifact from S3. No SSH key or AWS access key is involved.
  iam_instance_profile = aws_iam_instance_profile.app.name

  user_data = templatefile("${path.module}/cloud-init/user-data.yaml.tftpl", {
    app_port     = var.app_port
    project_name = var.project_name
  })

  # Cloud-init only runs on first boot. Editing the template above will NOT
  # reconfigure a running instance; replace it instead:
  #   terraform apply -replace=aws_instance.app
  # Left false so a template tweak cannot destroy a box that holds data.
  user_data_replace_on_change = false

  root_block_device {
    volume_size = var.root_volume_gb
    volume_type = "gp3"
    encrypted   = true # at-rest encryption; costs nothing

    tags = { Name = "${var.project_name}-root" }
  }

  metadata_options {
    http_endpoint = "enabled"
    # IMDSv2 only. With IMDSv1 allowed, any server-side request forgery in the
    # app could read the instance's IAM credentials with a plain GET.
    http_tokens = "required"
    # The metadata service is on the instance itself, so one hop is enough.
    http_put_response_hop_limit = 1
  }

  tags = { Name = "${var.project_name}-app" }
}

# A static address, so the DNS/bookmark/monitoring target does not change when
# the instance is stopped and started.
resource "aws_eip" "app" {
  domain = "vpc"

  # An EIP cannot be associated until the VPC has an internet gateway.
  depends_on = [aws_internet_gateway.main]

  tags = { Name = "${var.project_name}-eip" }
}

resource "aws_eip_association" "app" {
  instance_id   = aws_instance.app.id
  allocation_id = aws_eip.app.id
}
