# ==================================================
# Beet Project - PSA IAM Configuration
# Documentation / reproducibility only.
# DO NOT APPLY to the live AWS account.
# ==================================================

# Security Group creation policy
resource "aws_iam_policy" "psa_sg_create" {
  name   = "beet-psa-sg-create"
  policy = file("${path.module}/beet-psa-sg-create.json")
}

# Security Group ingress policy
resource "aws_iam_policy" "psa_sg_ingress" {
  name   = "beet-psa-sg-ingress"
  policy = file("${path.module}/beet-psa-sg-ingress.json")
}

# Attach Security Group creation policy
resource "aws_iam_user_policy_attachment" "psa_sg_create" {
  user       = aws_iam_user.other_members["beet-psa"].name
  policy_arn = aws_iam_policy.psa_sg_create.arn
}

# Attach Security Group ingress policy
resource "aws_iam_user_policy_attachment" "psa_sg_ingress" {
  user       = aws_iam_user.other_members["beet-psa"].name
  policy_arn = aws_iam_policy.psa_sg_ingress.arn
}

# Existing shared Security Group management policy
resource "aws_iam_user_policy_attachment" "psa_sg_management" {
  user       = aws_iam_user.other_members["beet-psa"].name
  policy_arn = aws_iam_policy.security_group_management.arn
}

# Key pair creation policy
resource "aws_iam_user_policy" "psa_keypair" {
  name   = "beet-psa-keypair-create"
  user   = aws_iam_user.other_members["beet-psa"].name
  policy = file("${path.module}/beet-psa-keypair-create.json")
}

# Private subnet EC2 launch policy
resource "aws_iam_user_policy" "psa_private_subnet" {
  name   = "beet-psa-private-subnet-ec2-launch"
  user   = aws_iam_user.other_members["beet-psa"].name
  policy = file("${path.module}/beet-psa-private-subnet-ec2-launch.json")
}

# EC2 instance and supporting resources permissions
resource "aws_iam_user_policy" "psa_ec2_resources" {
  name   = "beet-psa-ec2-resources"
  user   = aws_iam_user.other_members["beet-psa"].name
  policy = file("${path.module}/beet-psa-ec2-resources.json")
}
