# Root account has no access keys

The AWS root user has programmatic access keys; they bypass MFA and cannot be scoped.

Check id: `aws.iam.no_root_access_keys`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 / CC6.3 (least privilege) and ISO 27001 A.8.2 (privileged access rights) / A.8.18. Root keys are long-lived credentials with unrestricted power. Control IAM-04.

## Console steps
1. Sign in as the root user -> Security credentials -> Access keys.
2. Confirm no workload still uses the key (check 'Last used').
3. Make the key Inactive first, wait a few days, then Delete.
4. Replace any use with an IAM role or IAM Identity Center.

## CLI
Read-only verify (safe to run):

```
aws iam get-account-summary --profile <readonly-profile> --query 'SummaryMap.AccountAccessKeysPresent'
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself, as root, only after confirming nothing uses the key:
aws iam update-access-key --access-key-id <KEY_ID> --status Inactive   # step 1: deactivate
aws iam delete-access-key --access-key-id <KEY_ID>                     # step 2: delete after a quiet period
```

## Terraform / IaC
Not applicable as Terraform (root keys are not Terraform-managed). Prevent recreation with an SCP:

```hcl
data "aws_iam_policy_document" "deny_root_keys" {
  statement {
    effect    = "Deny"
    actions   = ["iam:CreateAccessKey"]
    resources = ["*"]
    condition {
      test     = "StringLike"
      variable = "aws:PrincipalArn"
      values   = ["arn:aws:iam::*:root"]
    }
  }
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only aws.iam.no_root_access_keys
trust status <slug> --json
```
