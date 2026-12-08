# New joiners overdue on training

Joiners did not complete security training within 30 days of starting.

Check id: `sql.people.training_overdue_new_joiner`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC1.4/CC2.2 and ISO 27001 A.6.3, clause 7.3. Control HR-01.

## Console steps
1. Assign the onboarding training to the listed people (portal or LMS).
2. Set an automatic reminder and escalation to managers.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.training_overdue_new_joiner   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Assign training in the LMS / trust portal.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.training_overdue_new_joiner
trust status <slug> --json
```
