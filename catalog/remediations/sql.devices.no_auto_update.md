# Devices without automatic updates

Devices have automatic OS updates disabled.

Check id: `sql.devices.no_auto_update`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.1 and ISO 27001 A.8.8 (technical vulnerabilities), A.8.19.

## Console steps
1. Enable automatic updates through MDM policy.
2. Set a deadline/forced restart window for critical patches.
3. Re-sync and re-run.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.no_auto_update   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: MDM update ring / software update policy (client admin action).
```

## Terraform / IaC
Add the update policy resource in the client's MDM IaC.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.no_auto_update
trust status <slug> --json
```
