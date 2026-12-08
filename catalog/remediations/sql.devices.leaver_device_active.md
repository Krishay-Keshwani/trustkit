# Leavers' devices still active

Devices of terminated people kept checking in after the end date.

Check id: `sql.devices.leaver_device_active`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.2/CC6.5 and ISO 27001 A.5.11 (return of assets) and A.6.5. Control IAM-03.

## Console steps
1. Recover each listed device or confirm it was reassigned (update the owner in MDM).
2. Lock/wipe unrecovered devices through the MDM.
3. Add device return to the leaver checklist.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.leaver_device_active   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Issue lock/wipe from the MDM console (client admin action).
```

## Terraform / IaC
Not applicable (MDM action).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.leaver_device_active
trust status <slug> --json
```
