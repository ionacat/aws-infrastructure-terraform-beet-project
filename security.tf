# BEET monitoring EC2 / Tailscale subnet router security group.
# DOCUMENTATION ONLY. DO NOT APPLY to running AWS resources.

resource "aws_security_group" "monitoring" {
  name        = "beet-monitoring-sg"
  description = "Security group for Beet monitoring EC2"
  vpc_id      = aws_vpc.beet.id

  tags = {
    Name = "beet-monitoring-sg"
  }
}

# Allow communication from the AWS VPC.
resource "aws_vpc_security_group_ingress_rule" "monitoring_vpc" {
  security_group_id = aws_security_group.monitoring.id
  ip_protocol       = "-1"
  cidr_ipv4         = "10.80.0.0/16"
}

# Allow communication from on-premises OpenStack.
resource "aws_vpc_security_group_ingress_rule" "monitoring_onprem" {
  security_group_id = aws_security_group.monitoring.id
  ip_protocol       = "-1"
  cidr_ipv4         = "10.0.0.0/24"
}

# Allow all outbound IPv4 traffic.
resource "aws_vpc_security_group_egress_rule" "monitoring_all_ipv4" {
  security_group_id = aws_security_group.monitoring.id
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}
