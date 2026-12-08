# Incidents unresolved for over 30 days

Incidents have been open for more than 30 days.

Check id: `sql.incidents.unresolved_30d`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.4/CC7.5 and ISO 27001 A.5.26/A.5.27. Control INC-01.

## Console steps
1. Review each listed incident with its owner; set a remediation plan and target date.
2. Escalate per the incident response policy.
3. Close with root cause and lessons learned.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.incidents.unresolved_30d   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Update the incidents in the ticketing tool / incident register.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.incidents.unresolved_30d
trust status <slug> --json
```
