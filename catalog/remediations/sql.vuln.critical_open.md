# Critical findings open

Critical vulnerabilities are open.

Check id: `sql.vuln.critical_open`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.1 and ISO 27001 A.8.8. Control VUL-01.

## Console steps
1. Triage each critical finding today; patch, mitigate or document a time-boxed risk acceptance.
2. Track to closure within the SLA.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.vuln.critical_open   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Apply the vendor patch / configuration fix on the affected asset (client action).
```

## Terraform / IaC
Patch via the client's IaC or image pipeline where applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.vuln.critical_open
trust status <slug> --json
```
