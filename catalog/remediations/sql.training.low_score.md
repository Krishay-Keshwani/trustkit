# Training completions below pass mark

Completed training scored below 80.

Check id: `sql.training.low_score`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.6.3 and clause 7.2; SOC 2 CC1.4.

## Console steps
1. Ask the listed people to retake the module.
2. Review the questions with the lowest scores for clarity.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.training.low_score   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Re-assign the module in the portal/LMS.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.training.low_score
trust status <slug> --json
```
