# Devices without an owner

Devices are not assigned to a person.

Check id: `sql.devices.unowned`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.5.9 (inventory) and A.8.1; SOC 2 CC6.1.

## Console steps
1. Assign each listed device to its user in the MDM.
2. Retire devices that are no longer in use.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.unowned   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Set the device's assigned user in the MDM console.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.unowned
trust status <slug> --json
```
