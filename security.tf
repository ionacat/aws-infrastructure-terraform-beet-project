# STEP 3: Captured from EC2 Security Group screenshots (2026-11-18).
# Documentation-only Terraform. Do not apply to running Beet AWS resources.
# Existing SG: sg-02997f65165a0b799; VPC: vpc-03359be9362a91f7d.
resource "aws_security_group" "monitoring" {
  name        = "beet-monitoring-sg"
  description = "Security group for Beet monitoring EC2"
  vpc_id      = aws_vpc.beet.id

  # Rules are separately defined to match the AWS console's rule-by-rule view.
  tags = {
    Name = "beet-monitoring-sg" # Name TAG was not visible; confirm before reproduction.
  }
}

# Existing inbound rule sgr-04865197a2efbd30d: TCP 3000 from anywhere.
# CAUTION: public Grafana access; review exposure with monitoring owner.
resource "aws_vpc_security_group_ingress_rule" "monitoring_grafana" {
  security_group_id = aws_security_group.monitoring.id
  description       = "Grafana TCP 3000 - observed open to the internet"
  from_port         = 3000
  to_port           = 3000
  ip_protocol       = "tcp"
  cidr_ipv4         = "0.0.0.0/0"
}

# Existing inbound rule sgr-0795de443a5f37dd0: SSH TCP 22 from designated IP.
resource "aws_vpc_security_group_ingress_rule" "monitoring_ssh" {
  security_group_id = aws_security_group.monitoring.id
  from_port         = 22
  to_port           = 22
  ip_protocol       = "tcp"
  cidr_ipv4         = "115.22.178.94/32"
}

# Existing outbound rule sgr-0f193104ea991df10: All IPv4 traffic, all destinations.
resource "aws_vpc_security_group_egress_rule" "monitoring_all_ipv4" {
  security_group_id = aws_security_group.monitoring.id
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}
