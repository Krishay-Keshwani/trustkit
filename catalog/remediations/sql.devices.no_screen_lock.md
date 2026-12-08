# Devices without screen lock

Devices do not enforce screen lock.

Check id: `sql.devices.no_screen_lock`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.8.1 and A.7.7 (clear screen); SOC 2 CC6.1.

## Console steps
1. Enforce screen lock after at most 15 minutes of inactivity with password on wake via MDM.
2. Re-run the endpoint agent/MDM sync.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.no_screen_lock   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: MDM passcode/screen-lock policy (client admin action).
```

## Terraform / IaC
Add the passcode policy in the client's MDM IaC.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.no_screen_lock
trust status <slug> --json
```
