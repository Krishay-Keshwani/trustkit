# Background verification pending too long

Background checks remain pending more than 14 days after start.

Check id: `sql.people.bgv_pending_14d`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.6.1 and SOC 2 CC1.4: screening completes before or promptly after access. Control HR-02.

## Console steps
1. Chase the BGV provider for the listed people.
2. Restrict access to sensitive systems until screening completes, per policy.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.bgv_pending_14d   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Follow up in the BGV provider's console.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.bgv_pending_14d
trust status <slug> --json
```
