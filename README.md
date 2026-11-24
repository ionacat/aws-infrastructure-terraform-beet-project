# Beet AWS — Terraform documentation draft (STEP 4)

This repository **describes how to reproduce** the already running Beet AWS infrastructure. It has **not imported** or modified any existing AWS resources. **DO NOT run `terraform apply` or `terraform destroy` against the live project.** Without import, Terraform would attempt to create NEW resources, potentially incurring charges.

## Captured AWS settings

From the project setup and AWS Console screenshots on 2026-11-18:

| AWS object | Existing ID / details | Terraform block |
|---|---|---|
| Region | `ap-northeast-2` | `provider.aws` |
| VPC | `vpc-03359be9362a91f7d`, `10.80.0.0/16` | `aws_vpc.beet` |
| Public subnet | `subnet-0a0d90c95af7a5a3b`, `10.80.1.0/24` | `aws_subnet.public` |
| Private subnet | **`subnet-064a6e704bbc519a0`**, `10.80.2.0/24` | `aws_subnet.private` |
| Internet gateway | `igw-06547e7e917d4f6da` (from earlier setup; screenshot abbreviated) | `aws_internet_gateway.beet` |
| Public route table | `rtb-0b43f1c9b9d283ee0` | `aws_route_table.public` |
| Private route table | `rtb-0b7fce43abdba1d67` | `aws_route_table.private` |
| Public default route | `0.0.0.0/0` -> IGW, active | `aws_route.public_internet` |
| Private default route | `0.0.0.0/0` -> **Regional NAT**, active | `aws_route.private_nat` |
| Public subnet association | `beet-public-subnet` -> `beet-public-rt` | `aws_route_table_association.public` |
| Private subnet association | `beet-private-subnet` -> `beet-private-rt` | `aws_route_table_association.private` |
| Monitoring Security Group | `sg-02997f65165a0b799`, `beet-monitoring-sg` | `aws_security_group.monitoring` |

Both route tables also show `10.80.0.0/16 -> local`, which AWS creates automatically.

The NAT gateway ID on the screenshot is not needed in declarative code; it is referenced as `aws_nat_gateway.beet_regional.id`. Verify its full existing ID if later recording an asset inventory. A Regional NAT gateway uses `vpc_id` and `availability_mode = "regional"`, *not* a `subnet_id`. Regional NAT support requires AWS provider **6.24.0 or newer**.

## File organization

- `providers.tf`: AWS provider and version constraints
- `vpc.tf`: VPC and public/private subnets
- `network.tf`: internet gateway, Regional NAT, route tables, default routes, subnet associations
- `security.tf`: monitoring SG and its 2 inbound + 1 outbound rule (from screenshots on 2026-11-18)
- `ec2.tf`: monitoring EC2 parameters, with confirmed AMI / EBS type / key pair / security group / Project tag
- `.gitignore`: omit local Terraform state, credentials and secrets

## Assumptions requiring AWS console verification

- DNS support/hostnames in `vpc.tf` were carried over from the starter; verify both.
- VPC/subnet `Project=Beet` tags were carried over from the starter; actual tags may differ in case/value.
- The IGW and NAT `Name` tags in `network.tf` are illustrative, **not verified actual tag values**.
- Regional NAT's auto-managed public address mode is inferred from the earlier setup; verify if necessary.
- Public subnet's auto-assign public IP and other subnet options were not captured by the four screenshots.
- Existing AWS Tailscale subnet routing is represented in network.tf and ec2.tf. OS-level Tailscale configuration remains outside Terraform.
- The Terraform Security Group draft excludes separate TCP/22 and TCP/3000 rules. These rules were still present in live AWS during the 2026-11-24 inspection. See the Tailscale section below.
- The SG `Name` tag is a placeholder, since the console list showed no Name tag; actual SG name and description are confirmed.

## Safe checks and use

`terraform fmt -check` and `terraform validate` can check code locally (the latter may need `terraform init -backend=false` to install the provider). Terraform CLI checks (`terraform fmt -check -diff` and `terraform validate`) passed in AWS CloudShell on 2026-11-24.

`terraform plan` is generally read-oriented, but without importing existing resources it would propose duplicates, **not** confirm that this code matches live AWS. Do not apply such a plan. Do not commit secrets, private SSH keys, or `.tfstate` files.

## STEP 4 — Monitoring EC2 (captured on 2026-11-18)

The EC2 screenshots show **one running project instance** (`beet-monitoring-ec2`, `i-073e84b6723b69681`, `t3.small`, `ap-northeast-2a`), private address `10.80.2.56`, **no public IPv4**, subnet `subnet-064a6e704bbc519a0`, VPC `vpc-03359be9362a91f7d`, IAM role `beet-monitoring-ec2-role`, and **IMDSv2 Required**. The root `/dev/sda1` was originally **8 GiB** and was subsequently expanded to **20 GiB**, EBS volume `vol-0c26d853a1d672d9a`, with encryption **No**. `ec2.tf` captures these settings.

**Confirmed in follow-up on 2026-11-18:**

- AMI: `ami-0e1eeb87102d64f40`
- Key pair: `beet-monitoring-key`
- Security group: `sg-02997f65165a0b799` (`beet-monitoring-sg`)
- Instance tag: `Project=Beet`
- Root EBS: `gp3`, originally **8 GiB**, subsequently expanded to **20 GiB**, unencrypted

The draft includes these settings in `ec2.tf`. IAM profile/role/policy creation code is still needed in STEP 5, and several VPC/NAT/SG tag details need verification.

**Important:** A fixed private IP (`10.80.2.56`) reproduces this current instance's address, but attempting to create an additional EC2 with that address inside the same live VPC will conflict. EC2 root EBS was 8 GiB in the original screenshot but was subsequently expanded to 20 GiB. The Terraform draft now specifies 20 GiB. Existing deployed volumes may have operational changes not represented by an EC2 launch configuration. Terraform code does not recreate programs, Prometheus, Grafana, or their data inside the running instance. No state import or AWS changes have been performed. The previous project public EC2 is not in the latest screenshot's inventory and is not represented in this file.

## STEP 5 — EC2 IAM role (verified 2026-11-18)

User-provided role: `beet-monitoring-ec2-role`. Trusts the EC2 service
(`ec2.amazonaws.com`) via `sts:AssumeRole`. Attached policy:
`arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore` (one managed policy).

`iam.tf` describes the role, its managed-policy attachment, and the instance
profile needed for EC2. `ec2.tf` now refers to that instance-profile resource.
The instance-profile name is assumed to match the role name; verify this in
the AWS console. IAM users, group policies, inline policies, and other roles
are **not yet included**.

**Do not run `terraform apply` against the current AWS account.** This is
a documentation-only replica; no existing resources have been imported.

## STEP 5-2 — IAM group (verified from user-provided IAM permissions list)

Group: `beet-team-members`. Attached managed policies:
- AWS-managed `AmazonEC2ReadOnlyAccess`
- Existing account-managed `beet-project-ec2-s3-policy`
- Existing account-managed `beet-team-ssm-access`

`iam-group.tf` defines the group and attachments, but references the two existing customer-managed policy ARNs as data sources **temporarily**. Their JSON policy documents have not yet been reviewed, so this code does **not** recreate those policies in a new account. IAM group members have not been added.

**No AWS resources were modified. Do not run `terraform apply` or `terraform destroy` against the active project.**

## STEP 5-3 — Beet project EC2/S3 IAM policy

The provided `beet-project-ec2-s3-policy` JSON is reproduced verbatim in
`beet-project-ec2-s3-policy.json`; it is referenced from `iam-policies.tf`,
then attached to the team in `iam-group.tf`. This policy grants EC2 launch
permissions for the **public** subnet `subnet-0a0d90c95af7a5a3b`,
`Project=Beet` tagged `t3.small`/`t3.medium` instances, instance lifecycle,
`iam:PassRole` for the monitoring EC2 role, and narrowly-scoped S3 privileges.
The private subnet permissions for `beet-ljy` belong to a **separate inline
policy**, not this group policy.

Next: get the full JSON for `beet-team-ssm-access`, then the inline policies
and IAM usernames for complete reproduction. **Never run apply against active
resources** — these are definitions for future reconstruction, not imports.


## STEP 5-4 — Team SSM policy

Added `beet-team-ssm-access.json` with four user-supplied statements:
Beet-tagged EC2 SSM session, standard shell document, SSM metadata read,
and own-session management. `${aws:userid}` is intentionally preserved
as an IAM policy variable in the external JSON file. `iam-policies.tf`
creates the managed-policy definition and `iam-group.tf` attaches it to
`beet-team-members`. Team user accounts and per-user inline policies
remain pending.

**Document-only replica; never run `terraform apply` on live resources.**

## STEP 5-5 — IAM user beet-ljy

Observed eight policy entries for `beet-ljy`: 3 inherited from `beet-team-members` (already covered in `iam-group.tf`), 2 directly attached managed policies (both represented in `iam-ljy.tf`), and 3 inline policies (not yet represented; JSON needed).

The direct customer-managed `beet-security-group-management` is referenced by its existing ARN, so this draft **does not yet reproduce that policy in a fresh AWS account**. Its actual JSON remains to be captured. The password-change AWS policy is attached by AWS-managed ARN. No console password or access keys are encoded.

**No resources have been changed in AWS.** Do not run `terraform apply`: this is a replica draft not imported into the live account.

## STEP 5-6 — beet-ljy keypair inline policy

Documented as `aws_iam_user_policy.ljy_keypair` in `iam-ljy.tf`, using
`beet-ljy-keypair-policy.json` copied from the IAM JSON provided.
This grants **CreateKeyPair** for key name `beet-monitoring-key` and
**CreateTags** on that key *only during key-pair creation*.
It does not grant arbitrary key creation, key deletion, or SSH access.
The two other inline policies are still pending. No AWS changes made.

## STEP 5-7 — beet-ljy-private-ec2-launch

The inline policy has been transcribed from the user-provided IAM JSON to
`beet-ljy-private-ec2-launch.json` and linked from `iam-ljy.tf`. It allows
`RunInstances` on private subnet `subnet-064a6e704bbc519a0` and on
`instance/*` when `aws:RequestTag/Project=Beet`. No instance-type Deny
condition is present. The group policy separately authorizes required AMI,
network interface, security group, key pair, volume and public-subnet
resources. An allow on `instance/*` in this inline policy has no instance type
condition; other permissions can consequently allow larger instance types.
This is a documentation-only replica, not a security audit or a tested
re-deployment. `beet-ljy-ssm-policy` remains to be captured.

## STEP 5-8: beet-ljy SSM inline policy

Added `beet-ljy-ssm-policy.json` and its `aws_iam_user_policy` attachment in `iam-ljy.tf`.
SSM permissions substantially overlap with `beet-team-ssm-access` inherited from the group; preserved without altering the live policy.
The document ARN, session ARN (`${aws:userid}`), and tag condition are faithfully retained.
Pending: customer-managed `beet-security-group-management` policy body, other IAM users and their membership/permissions, and end-to-end validation.
**Documentation only. No terraform apply/import/destroy against active resources.**

## STEP 5-9 — beet-security-group-management

The direct policy attachment for `beet-ljy` now uses a Terraform-created
`aws_iam_policy.security_group_management` defined from
`beet-security-group-management.json`. Exact supplied policy statements are
retained. Note: one `security-group-rule/*` statement allows
`ec2:ModifySecurityGroupRules` without a VPC condition; review for least
privilege before any real-world deployment. IAM policy authorization is
context-dependent. These files are **documentation-only**, not applied or
imported.


## STEP 5-10 — Remaining four IAM users

Four additional users observed: `beet-khs`, `beet-kjb`, `beet-pjh`, `beet-psa`.
`beet-ljy` is already defined in `iam-ljy.tf`. The additional users and
assumed `beet-team-members` group memberships are represented in
`iam-other-users.tf`. Verify each membership in IAM; the pasted user list
shows one group per user but does not explicitly identify which group.

Directly attached and inline policies for these four users have **not been
checked**. IAM console passwords, access keys, and MFA enrollment are not
reproduced or stored here. Terraform validation has not yet been run.
Do not run apply or destroy in the live project account.

## STEP 5-11: Team permissions clarification

User confirmed `beet-khs`, `beet-kjb`, `beet-pjh`, and `beet-psa` have the same permissions; `beet-ljy` differs. The four users are represented as members of `beet-team-members`, inheriting the three group policies. This does not independently verify whether any of the four have additional direct/inline policies; confirm before production reuse. No console credentials are codified.

## STEP 5-11: `beet-khs` permission verification

`beet-khs` inherits the three team managed policies and has a **direct**
`IAMUserChangePassword` managed-policy attachment. All four non-`beet-ljy`
users were reported to have identical permissions, so the corresponding
attachment was added to all four in `iam-other-users.tf`. Confirm the other
three users also have it before applying in a separate AWS environment.
No live AWS configuration has been changed.


## STEP 6 static checks
See [VALIDATION.md](VALIDATION.md) for results, limitations, and safe local Terraform validation commands.

## EBS update (2026-11-19)

The monitoring EC2 root EBS gp3 volume was expanded in AWS from 8 GiB to 20 GiB; `ec2.tf` now documents `volume_size = 20`. AWS resource updates are **not** performed by this Terraform project. Validate the existing EBS volume and OS filesystem separately if needed.


## Tailscale subnet routing update (2026-11-24)

The monitoring EC2 also acts as a Tailscale subnet router.

### Network configuration

- AWS VPC: `10.80.0.0/16`
- On-premises OpenStack network: `10.0.0.0/24`
- Monitoring EC2: `i-073e84b6723b69681`
- Monitoring EC2 private IP: `10.80.2.56`
- Primary ENI: `eni-0a8575cb6b18dc422`
- Private route table: `rtb-0b7fce43abdba1d67`
- Route: `10.0.0.0/24` -> monitoring EC2 ENI
- EC2 Source/Destination Check: disabled

### On-premises services

- K3s Control Plane: `10.0.0.193`
- Trove DBaaS: `10.0.0.49`
- Octavia: `10.0.0.197`

### Tailscale configuration

The monitoring EC2 advertises the AWS VPC CIDR:

`tailscale up --advertise-routes=10.80.0.0/16 --accept-routes --reset`

IPv4 forwarding is enabled on the monitoring EC2.

The on-premises Tailscale subnet router advertises
`10.0.0.0/24` and forwards traffic toward OpenStack.

The on-premises router uses iptables forwarding and
MASQUERADE rules for connectivity.

These operating-system configurations are documented
but are NOT automatically provisioned by this Terraform code.

### Security Group configuration

The Terraform draft allows inbound traffic from:

- `10.80.0.0/16` (all protocols)
- `10.0.0.0/24` (all protocols)

Outbound IPv4 traffic is allowed to `0.0.0.0/0`.

Separate SSH TCP/22 and Grafana TCP/3000 ingress rules
are intentionally omitted from the Terraform draft.

IMPORTANT: The live AWS Security Group still contained
the separate TCP/22 and TCP/3000 rules when inspected.
The Terraform draft therefore differs from live AWS.

### Verification and limitations

- ICMP connectivity from a new AWS EC2 to `10.0.0.193`
  was reported successful (4 packets received).
- Application-level connectivity to K3s, Trove and Octavia
  has not yet been verified here.
- NAT may hide original source IP addresses.
- The monitoring EC2 is a single point of failure for
  the documented VPN route.
- Terraform fmt and validate passed on 2026-11-24.
- Existing AWS resources have NOT been imported into
  Terraform state. DO NOT APPLY this configuration.
