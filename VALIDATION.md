# STEP 6 — Static validation report (2026-11-18)

## Completed checks
- 10 `.tf` files found; 6 policy `.json` files parsed successfully.
- All 15 cross-resource references found corresponding Terraform resource declarations.
- All 6 `file("${path.module}/...json")` paths resolve to files in the project.
- Existing live AWS resources were not modified.

## Not yet validated
- `terraform fmt -check`, `terraform init -backend=false`, `terraform validate` have NOT been run because Terraform CLI and downloaded AWS provider are unavailable in the checking environment.
- Provider-specific validation, AWS resource equivalence, actual IAM memberships and policy attachments, non-verified Name tags, and IAM instance-profile name remain to verify.
- This is a recreation blueprint, NOT imported Terraform state; running `terraform apply` against the current production account could attempt to create duplicate resources or conflict with existing ones.

## How to finish validation on a machine with Terraform installed

From the directory containing `.tf` files:

```shell
terraform fmt -check
terraform init -backend=false
terraform validate
```

Do **not** run `terraform apply` or `terraform destroy` against the existing Beet AWS environment. You do not need AWS credentials for syntax/schema validation, but `init` downloads provider plugins from the Terraform Registry.

## Known design review items
1. `aws_nat_gateway.beet_regional` uses regional mode; requires a provider version that supports `availability_mode = "regional"`.
2. EC2 root EBS `gp3` / 8 GiB, AMI, key pair and SG were transcribed from user-provided AWS configuration.
3. The SG includes TCP 3000 inbound from `0.0.0.0/0`; evaluate before redeploying.
4. The policy `beet-security-group-management` has a `security-group-rule/*` statement without a VPC condition; review actual effective scope.
5. This project deliberately does not create IAM console passwords, access keys, or private key material.
