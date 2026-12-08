# Incident timestamps inconsistent

Incidents show a resolution time before detection (data quality).

Check id: `sql.incidents.resolved_before_detected`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.4/CC7.5 and ISO 27001 A.5.26: incident records must be reliable for regulator reporting.

## Console steps
1. Correct detected_at/resolved_at in the incident register or ticketing tool.
2. Re-export: `trust incident export <slug>` or re-sync the connector.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.incidents.resolved_before_detected   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Fix the timestamps in the source system.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.incidents.resolved_before_detected
trust status <slug> --json
```
