# STEP 5: EC2 role for AWS Systems Manager.
# Documentation / reproducibility only — do not apply to the live account.

resource "aws_iam_role" "monitoring_ec2" {
  name = "beet-monitoring-ec2-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Principal = {
        Service = "ec2.amazonaws.com"
      }
      Action = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "monitoring_ssm" {
  role       = aws_iam_role.monitoring_ec2.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# EC2 requires an instance profile to use an IAM role.
# Confirm this existing profile's name before considering any live use.
resource "aws_iam_instance_profile" "monitoring" {
  name = "beet-monitoring-ec2-role"
  role = aws_iam_role.monitoring_ec2.name
}
