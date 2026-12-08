# All RDS instances encrypted at rest

At least one RDS instance is not encrypted at rest.

Check id: `aws.rds.encrypted`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 and ISO 27001 A.8.24 (use of cryptography) expect confidential data to be encrypted at rest. Control CRY-01.

## Console steps
1. RDS console -> Databases: open the unencrypted instance -> Configuration shows 'Encryption: Not enabled'.
2. Encryption cannot be turned on in place: take a snapshot -> Actions -> Copy snapshot -> enable encryption (KMS key) -> Restore snapshot to a new instance.
3. Cut over the application (maintenance window), then retire the old instance once verified.
4. Enable account-level default: EBS/RDS encryption by default where supported.

## CLI
Read-only verify (safe to run):

```
aws rds describe-db-instances --region <region> --profile <readonly-profile> --query "DBInstances[?StorageEncrypted==`false`].DBInstanceIdentifier"
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself (creates an encrypted copy; cut-over is a planned change):
aws rds create-db-snapshot --db-instance-identifier <db> --db-snapshot-identifier <db>-pre-encrypt
aws rds copy-db-snapshot --source-db-snapshot-identifier <db>-pre-encrypt --target-db-snapshot-identifier <db>-encrypted --kms-key-id <kms-key-arn>
aws rds restore-db-instance-from-db-snapshot --db-instance-identifier <db>-new --db-snapshot-identifier <db>-encrypted
```

## Terraform / IaC
```hcl
resource "aws_db_instance" "main" {
  # ...
  storage_encrypted = true
  kms_key_id        = aws_kms_key.rds.arn
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only aws.rds.encrypted
trust status <slug> --json
```
