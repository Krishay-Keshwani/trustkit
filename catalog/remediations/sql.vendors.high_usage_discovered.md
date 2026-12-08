# Widely used vendors not in the register

Discovered vendors have more than 25 users.

Check id: `sql.vendors.high_usage_discovered`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC9.2 and ISO 27001 A.5.19-A.5.22. Control VEN-01.

## Console steps
1. Add each listed vendor to vendors/register.yaml with tier and data types.
2. Collect assurance (SOC 2 / ISO certificate) for tier 1-2 vendors.
3. Run `trust vendor due <slug>`.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.vendors.high_usage_discovered   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Not applicable (register update).
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.vendors.high_usage_discovered
trust status <slug> --json
```
