# STEP 5-2: Team IAM group and the three observed policy attachments.
# Documentation draft only. DO NOT APPLY to the active AWS environment.
# Both customer-managed group policies are now authored locally.

resource "aws_iam_group" "team" {
  name = "beet-team-members"
}

resource "aws_iam_group_policy_attachment" "ec2_read_only" {
  group      = aws_iam_group.team.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ReadOnlyAccess"
}

resource "aws_iam_group_policy_attachment" "project_ec2_s3" {
  group      = aws_iam_group.team.name
  policy_arn = aws_iam_policy.project_ec2_s3.arn
}

resource "aws_iam_group_policy_attachment" "team_ssm" {
  group      = aws_iam_group.team.name
  policy_arn = aws_iam_policy.team_ssm.arn
}

# Group membership will be added only after the exact IAM usernames are verified.
