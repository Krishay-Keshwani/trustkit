# Accounts dormant for 90+ days

Active accounts have not logged in for 90 days or more.

Check id: `sql.accounts.dormant_90d`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.2 / CC6.3 and ISO 27001 A.5.18: unused access should be reviewed and removed. Control IAM-02.

## Console steps
1. List dormant accounts from the check output.
2. Confirm with the system owner whether each is still needed (leave, seasonal, service).
3. Suspend or delete unneeded accounts; document keep-decisions with an expiry date.
4. Add dormant-account review to the quarterly access review (`trust access-review create`).

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.accounts.dormant_90d   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself in the system's admin console: suspend the dormant accounts after owner confirmation.
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.accounts.dormant_90d
trust status <slug> --json
```
