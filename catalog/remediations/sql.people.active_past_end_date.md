# Active people with a past end date

People are marked active although their end date has passed.

Check id: `sql.people.active_past_end_date`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.2 and ISO 27001 A.6.5: leaver processing must be timely and the HRIS accurate.

## Console steps
1. Confirm the employment status with HR and update the HRIS.
2. Run the leaver process (access revocation, asset return) where the person has left.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.active_past_end_date   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Update the person's status in the HRIS.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.active_past_end_date
trust status <slug> --json
```
