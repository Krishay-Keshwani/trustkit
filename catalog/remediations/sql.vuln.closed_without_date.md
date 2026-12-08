# Closed findings without a closing date

Closed findings have no closing date, so SLA performance cannot be measured.

Check id: `sql.vuln.closed_without_date`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.1 and ISO 27001 A.8.8. Control VUL-01.

## Console steps
1. Fix the source data (scanner/tracker) so closure dates are recorded.
2. Re-sync the findings dataset.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.vuln.closed_without_date   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Update the tracker records.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.vuln.closed_without_date
trust status <slug> --json
```
