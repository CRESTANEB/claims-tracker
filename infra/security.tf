resource "aws_security_group" "web" {
  name        = "${var.project_name}-web-sg"
  description = "HTTP from anywhere, SSH from one address only"
  vpc_id      = aws_vpc.main.id

  tags = { Name = "${var.project_name}-web-sg" }
}

# Rules are separate resources rather than inline blocks, so changing one rule
# does not force the whole security group to be replaced.

resource "aws_vpc_security_group_ingress_rule" "http" {
  security_group_id = aws_security_group.web.id
  description       = "Public web traffic to Nginx"

  cidr_ipv4   = "0.0.0.0/0"
  ip_protocol = "tcp"
  from_port   = 80
  to_port     = 80
}

resource "aws_vpc_security_group_ingress_rule" "ssh" {
  security_group_id = aws_security_group.web.id
  # No apostrophe: AWS rejects rule descriptions outside the character set
  # a-zA-Z0-9 and . _-:/()#,@[]+=&;{}!$*
  description = "SSH from the operator IP only"

  # Deliberately NOT 0.0.0.0/0. A variable validation rejects that value.
  cidr_ipv4   = var.ssh_allowed_cidr
  ip_protocol = "tcp"
  from_port   = 22
  to_port     = 22
}

# There is no rule for the application port or for PostgreSQL. The app listens
# on 127.0.0.1 inside the instance and is reached only through Nginx; Postgres
# is not published outside its Docker network. Adding a rule for either would
# put them on the public internet.

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.web.id
  description       = "Outbound for package installs, Docker pulls and AWS APIs"

  cidr_ipv4   = "0.0.0.0/0"
  ip_protocol = "-1"
}
