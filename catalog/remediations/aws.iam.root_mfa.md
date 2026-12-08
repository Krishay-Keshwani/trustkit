# Root account MFA enabled

The AWS root user has no MFA device; anyone with the root password owns the whole account.

Check id: `aws.iam.root_mfa`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 (logical access security) and ISO 27001 A.8.5 / A.5.17 (secure authentication) expect strong authentication on the most privileged identity. Control IAM-01.

## Console steps
1. Sign in as the root user (use the break-glass process; do not share the password).
2. Account name menu -> Security credentials -> Multi-factor authentication (MFA) -> Assign MFA device.
3. Prefer a hardware security key or passkey; register a second device and store it with the break-glass procedure.
4. Sign out and confirm the root user is prompted for MFA.

## CLI
Read-only verify (safe to run):

```
aws iam get-account-summary --profile <readonly-profile> --query 'SummaryMap.AccountMFAEnabled'
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Root MFA can only be enrolled interactively as the root user; there is no safe CLI command.
# The client's account owner performs the console steps above.
```

## Terraform / IaC
Not applicable: AWS does not allow enrolling root MFA through the API or Terraform. Enforce it with a service control policy / AWS Config rule `root-account-mfa-enabled` to detect regressions:

```hcl
resource "aws_config_config_rule" "root_mfa" {
  name = "root-account-mfa-enabled"
  source {
    owner             = "AWS"
    source_identifier = "ROOT_ACCOUNT_MFA_ENABLED"
  }
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only aws.iam.root_mfa
trust status <slug> --json
```
