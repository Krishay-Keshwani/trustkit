# Devices without host firewall

Host firewall is disabled on devices.

Check id: `sql.devices.no_firewall`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.8.1 (user endpoint devices) and A.8.20; SOC 2 CC6.6/CC6.8.

## Console steps
1. Enable the host firewall via MDM configuration profile.
2. Prevent users from disabling it.
3. Re-sync and re-run.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.no_firewall   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: MDM firewall configuration profile (client admin action).
```

## Terraform / IaC
Add the firewall profile in the client's MDM IaC.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.no_firewall
trust status <slug> --json
```
