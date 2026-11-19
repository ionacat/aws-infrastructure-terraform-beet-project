# STEP 5-3: Actual user-supplied project customer-managed IAM policy.
# Documentation-only. Do NOT run terraform apply in the live AWS account.
resource "aws_iam_policy" "project_ec2_s3" {
  name        = "beet-project-ec2-s3-policy"
  description = "EC2 and S3 access for Beet project team"
  policy      = file("${path.module}/beet-project-ec2-s3-policy.json")
}

# Exact SSM customer-managed policy supplied by project owner.
resource "aws_iam_policy" "team_ssm" {
  name   = "beet-team-ssm-access"
  policy = file("${path.module}/beet-team-ssm-access.json")
}

# Directly attached customer-managed SG permission policy for beet-ljy.
resource "aws_iam_policy" "security_group_management" {
  name   = "beet-security-group-management"
  policy = file("${path.module}/beet-security-group-management.json")
}
