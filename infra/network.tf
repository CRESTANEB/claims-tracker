resource "aws_vpc" "main" {
  cidr_block = var.vpc_cidr

  # Needed so the instance gets an internal DNS name, and so the SSM and S3
  # endpoints used in later tasks resolve.
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${var.project_name}-vpc" }
}

# Without an internet gateway the subnet is private: no inbound web traffic,
# and no outbound package downloads for cloud-init.
resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id

  tags = { Name = "${var.project_name}-igw" }
}

resource "aws_subnet" "public" {
  vpc_id            = aws_vpc.main.id
  cidr_block        = var.public_subnet_cidr
  availability_zone = data.aws_availability_zones.available.names[0]

  # The instance gets an Elastic IP, so it does not need an auto-assigned
  # public IP as well. Left off to keep exactly one public address.
  map_public_ip_on_launch = false

  tags = { Name = "${var.project_name}-public-subnet" }
}

data "aws_availability_zones" "available" {
  state = "available"
}

# A subnet is only "public" because its route table sends 0.0.0.0/0 to the
# internet gateway. Remove this route and the instance is unreachable and
# cloud-init cannot install anything.
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = { Name = "${var.project_name}-public-rt" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}
