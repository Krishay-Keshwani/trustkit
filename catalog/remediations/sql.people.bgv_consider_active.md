# Background checks marked 'consider' (review list)

Active people have a background check result of 'consider' that needs documented adjudication.

Check id: `sql.people.bgv_consider_active`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.6.1 (screening); SOC 2 CC1.4. Control HR-02.

## Console steps
1. Document the adjudication decision for each listed person in line with local law.
2. Upload the adjudication record (without personal details beyond person_id) as HR-02.M1 evidence.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.bgv_consider_active   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Record the decision in the BGV provider or HR system.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.bgv_consider_active
trust status <slug> --json
```
