# STEP 5-10: Additional team IAM users from the AWS user list.
# Documentation/reproduction code only: DO NOT apply to the live AWS account.
# User confirmed these four members have the same permissions (unlike beet-ljy).
# Represented through the common beet-team-members group.
# Console passwords, access keys, and MFA are intentionally not represented.
# beet-khs: direct IAMUserChangePassword attachment confirmed.
# Same direct attachment for other three users follows user-reported equal rights; verify in console.

locals {
  beet_other_users = toset([
    "beet-khs",
    "beet-kjb",
    "beet-pjh",
    "beet-psa",
  ])
}

resource "aws_iam_user" "other_members" {
  for_each = local.beet_other_users
  name     = each.value
}

resource "aws_iam_user_group_membership" "other_members" {
  for_each = aws_iam_user.other_members
  user     = each.value.name
  groups   = [aws_iam_group.team.name]
}

# Direct password-change permission: confirmed for beet-khs; other users inferred
# from user statement that all four non-ljy users have identical permissions.
resource "aws_iam_user_policy_attachment" "other_members_change_password" {
  for_each   = aws_iam_user.other_members
  user       = each.value.name
  policy_arn = "arn:aws:iam::aws:policy/IAMUserChangePassword"
}
