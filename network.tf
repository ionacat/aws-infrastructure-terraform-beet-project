# STEP 2: Network topology documented from AWS console screenshots (2026-11-18).
# DOCUMENTATION ONLY: existing resources have NOT been imported. DO NOT APPLY.

# Existing Internet Gateway observed in the public route table:
# igw-06547e7e917d4f6da (verify VPC attachment and tags separately).
resource "aws_internet_gateway" "beet" {
  vpc_id = aws_vpc.beet.id

  tags = {
    Name = "beet-igw" # Intended descriptive name; actual AWS Name tag not verified.
  }
}

# Existing NAT is REGIONAL, not a conventional subnet-based zonal NAT.
# AWS Provider 6.24+ supports availability_mode = "regional".
# AWS console showed automatic allocation; no subnet_id/allocation_id supplied here.
resource "aws_nat_gateway" "beet_regional" {
  vpc_id            = aws_vpc.beet.id
  availability_mode = "regional"
  connectivity_type = "public"

  tags = {
    Name = "beet-regional-nat" # Placeholder: verify actual AWS Name tag.
  }

  depends_on = [aws_internet_gateway.beet]
}

# AWS automatically provides VPC-local routing (10.80.0.0/16 -> local).
# Do not declare that local route separately.
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.beet.id
  tags = {
    Name = "beet-public-rt"
  }
}

resource "aws_route" "public_internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.beet.id
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

resource "aws_route_table" "private" {
  vpc_id = aws_vpc.beet.id
  tags = {
    Name = "beet-private-rt"
  }
}

resource "aws_route" "private_nat" {
  route_table_id         = aws_route_table.private.id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.beet_regional.id
}

resource "aws_route_table_association" "private" {
  subnet_id      = aws_subnet.private.id
  route_table_id = aws_route_table.private.id
}

# Route traffic to on-premises OpenStack through the Tailscale subnet router.
resource "aws_route" "private_onprem_tailscale" {
  route_table_id         = aws_route_table.private.id
  destination_cidr_block = "10.0.0.0/24"
  network_interface_id   = aws_instance.monitoring.primary_network_interface_id
}

# Route additional on-premises subnet through Tailscale.
resource "aws_route" "private_onprem_tailscale_10_10_10" {
  route_table_id         = aws_route_table.private.id
  destination_cidr_block = "10.10.10.0/24"
  network_interface_id   = aws_instance.monitoring.primary_network_interface_id
}
