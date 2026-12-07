# Devices not checked in for 14+ days

Managed devices have not reported to MDM/endpoint tooling for 14 days or more.

Check id: `sql.devices.stale_checkin_14d`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.8 / CC7.1 and ISO 27001 A.8.1 / A.8.7 (endpoint devices, malware protection): unmanaged or stale devices cannot be shown to meet baseline. Control END-01.

## Console steps
1. List the device IDs.
2. Contact the user: device lost, retired, powered off, or agent broken.
3. Reinstall/repair the agent, or retire the device record and revoke its access; report lost devices as incidents.
4. Re-sync datasets and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.stale_checkin_14d   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself via the MDM (wipe/retire the device or re-enrol it).
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.stale_checkin_14d
trust status <slug> --json
```
