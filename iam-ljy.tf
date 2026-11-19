# STEP 5-5: IAM user beet-ljy and verified policy associations.
# Documentation draft only. Do not run terraform apply against the live project.

resource "aws_iam_user" "ljy" {
  name = "beet-ljy"
}

# Adds only this user's group membership without replacing the memberships
# of other users (unlike aws_iam_group_membership).
resource "aws_iam_user_group_membership" "ljy" {
  user   = aws_iam_user.ljy.name
  groups = [aws_iam_group.team.name]
}

resource "aws_iam_user_policy_attachment" "ljy_change_password" {
  user       = aws_iam_user.ljy.name
  policy_arn = "arn:aws:iam::aws:policy/IAMUserChangePassword"
}

# Directly attached SG management customer-managed policy (JSON now included).
resource "aws_iam_user_policy_attachment" "ljy_security_group" {
  user       = aws_iam_user.ljy.name
  policy_arn = aws_iam_policy.security_group_management.arn
}

# Existing user inline policy: allows creating and tagging the named key pair.
resource "aws_iam_user_policy" "ljy_keypair" {
  name   = "beet-ljy-keypair-policy"
  user   = aws_iam_user.ljy.name
  policy = file("${path.module}/beet-ljy-keypair-policy.json")
}

# Existing inline user policy: private subnet EC2 launch and request-tag check.
resource "aws_iam_user_policy" "ljy_private_ec2_launch" {
  name   = "beet-ljy-private-ec2-launch"
  user   = aws_iam_user.ljy.name
  policy = file("${path.module}/beet-ljy-private-ec2-launch.json")
}

# Existing user-specific SSM inline policy (overlaps with team SSM group policy).
resource "aws_iam_user_policy" "ljy_ssm" {
  name   = "beet-ljy-ssm-policy"
  user   = aws_iam_user.ljy.name
  policy = file("${path.module}/beet-ljy-ssm-policy.json")
}
