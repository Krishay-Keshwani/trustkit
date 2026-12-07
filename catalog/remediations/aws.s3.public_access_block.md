# S3 account-level public access block fully enabled

The account-level S3 Block Public Access setting is missing or not fully on.

Check id: `aws.s3.public_access_block`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.6 (boundary protection) and ISO 27001 A.8.20 / A.8.3 (network security, information access restriction). Prevents accidental public buckets. Control NET-01.

## Console steps
1. S3 console -> Block Public Access settings for this account -> Edit.
2. Tick 'Block all public access' (all four settings) and save.
3. If a bucket must be public (static site), front it with CloudFront and keep the block on, or document an exception.

## CLI
Read-only verify (safe to run):

```
aws s3control get-public-access-block --account-id <account-id> --profile <readonly-profile>
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself:
aws s3control put-public-access-block --account-id <account-id> --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
```

## Terraform / IaC
```hcl
resource "aws_s3_account_public_access_block" "main" {
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only aws.s3.public_access_block
trust status <slug> --json
```
