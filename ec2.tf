# STEP 4: EC2 reproducible configuration draft from AWS screenshots (2026-11-18).
# DOCUMENTATION ONLY. DO NOT APPLY to the currently running Beet AWS account.
# Existing instance: i-073e84b6723b69681, beet-monitoring-ec2, 10.80.2.56.
# AMI, EBS type, key pair, SG and Project tag confirmed by the user on 2026-11-18.

variable "monitoring_ami_id" {
  description = "AMI ID confirmed for beet-monitoring-ec2."
  type        = string
  default     = "ami-0e1eeb87102d64f40"
  validation {
    condition     = can(regex("^ami-[0-9a-f]+$", var.monitoring_ami_id))
    error_message = "Supply a valid EC2 AMI ID."
  }
}

variable "monitoring_root_volume_type" {
  description = "EBS root volume type confirmed as gp3."
  type        = string
  default     = "gp3"
}

variable "monitoring_key_name" {
  description = "Key pair name confirmed for the monitoring EC2."
  type        = string
  default     = "beet-monitoring-key"
}

variable "monitoring_iam_instance_profile_name" {
  description = "Existing EC2 instance profile. The matching IAM role was confirmed in screenshots."
  type        = string
  default     = "beet-monitoring-ec2-role"
}

resource "aws_instance" "monitoring" {
  ami                         = var.monitoring_ami_id
  instance_type               = "t3.small"
  subnet_id                   = aws_subnet.private.id
  private_ip                  = "10.80.2.56"
  associate_public_ip_address = false
  source_dest_check           = false
  iam_instance_profile        = aws_iam_instance_profile.monitoring.name
  key_name                    = var.monitoring_key_name

  # The user confirmed the attached security group in EC2 > Security.
  vpc_security_group_ids = [aws_security_group.monitoring.id]

  root_block_device {
    volume_size = 20
    volume_type = var.monitoring_root_volume_type
    encrypted   = false # Captured from EBS volume detail screenshot.
  }

  metadata_options {
    http_tokens = "required" # IMDSv2 shown as Required in EC2 details.
  }

  tags = {
    Name    = "beet-monitoring-ec2"
    Project = "Beet"
  }
}
