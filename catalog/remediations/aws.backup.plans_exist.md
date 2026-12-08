# At least one AWS Backup plan

No AWS Backup plan exists, so scheduled, centrally managed backups cannot be demonstrated.

Check id: `aws.backup.plans_exist`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 A1.2 / A1.3 (backup and recovery testing) and ISO 27001 A.8.13 (information backup). Control BCK-01.

## Console steps
1. AWS Backup console -> Backup plans -> Create backup plan.
2. Choose a template (daily, 35-day retention) or build one; set a vault with encryption.
3. Assign resources (by tag, e.g. backup=true) covering databases and critical volumes.
4. Schedule a restore test and keep the record as manual evidence.

## CLI
Read-only verify (safe to run):

```
aws backup list-backup-plans --region <region> --profile <readonly-profile>
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself (needs a plan JSON file you reviewed):
aws backup create-backup-plan --backup-plan file://C:/path/plan.json --region <region>
```

## Terraform / IaC
```hcl
resource "aws_backup_plan" "daily" {
  name = "daily"
  rule {
    rule_name         = "daily-35d"
    target_vault_name = aws_backup_vault.main.name
    schedule          = "cron(0 2 * * ? *)"
    lifecycle { delete_after = 35 }
  }
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only aws.backup.plans_exist
trust status <slug> --json
```
