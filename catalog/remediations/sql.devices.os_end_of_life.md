# End-of-life operating systems

Devices run an operating system that no longer receives security updates (table dated 2026-12).

Check id: `sql.devices.os_end_of_life`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.8.8 and A.8.19; SOC 2 CC7.1.

## Console steps
1. Upgrade or replace the listed devices.
2. Block end-of-life OS versions via MDM compliance policy / conditional access.
3. Review the EOL table in the check yearly.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.os_end_of_life   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Upgrade OS on the device or retire it (client action).
```

## Terraform / IaC
Set minimum OS version in the MDM compliance policy IaC.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.os_end_of_life
trust status <slug> --json
```
