# Accounts without a matching person in the HRIS

Active accounts cannot be matched to anyone in the HR system (orphan, contractor or service accounts).

Check id: `sql.accounts.no_matching_person`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.2 (provisioning/deprovisioning) and ISO 27001 A.5.16/A.5.18: every account has an accountable owner. Controls IAM-02/IAM-03.

## Console steps
1. For each person_id/username listed, determine the owner (employee, contractor, service account).
2. Add contractors to the HRIS or a maintained contractor register; tag service accounts with an owner.
3. Disable accounts with no identifiable owner.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.accounts.no_matching_person   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Disable or delete orphaned accounts in the system's admin console after owner confirmation.
```

## Terraform / IaC
Managed identities as code: remove the orphaned user resources in the client's IaC and apply.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.accounts.no_matching_person
trust status <slug> --json
```
