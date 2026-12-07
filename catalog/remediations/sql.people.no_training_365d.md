# People without security training in the last 365 days

Some active people have no completed security awareness training in the past year.

Check id: `sql.people.no_training_365d`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC1.4 / CC2.2 and ISO 27001 A.6.3 (awareness, education and training). Control HR-01.

## Console steps
1. Get the list of `person_id`s from the check output and give it to the training owner (HR/People Lead).
2. Assign the annual security awareness module in the LMS and set a due date.
3. Escalate overdue completions to managers.
4. Re-sync the training dataset after completion and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.no_training_365d   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself in the LMS (assign the course to the listed learners).
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.no_training_365d
trust status <slug> --json
```
