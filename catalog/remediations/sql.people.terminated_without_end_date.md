# Terminated people without an end date

Terminated people have no end date, so leaver timeliness cannot be measured.

Check id: `sql.people.terminated_without_end_date`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.2 and ISO 27001 A.6.5.

## Console steps
1. Fill in the termination dates in the HRIS.
2. Re-sync the people dataset.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.terminated_without_end_date   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Update the HRIS records.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.terminated_without_end_date
trust status <slug> --json
```
