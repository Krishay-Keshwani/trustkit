# Devices without disk encryption

Managed devices report disk encryption as disabled.

Check id: `sql.devices.unencrypted`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 / CC6.7 and ISO 27001 A.8.1 / A.8.24 (user endpoint devices, cryptography). Control END-01.

## Console steps
1. List device IDs from the check output.
2. macOS: System Settings -> Privacy & Security -> FileVault -> Turn on; Windows: Settings -> Privacy & security -> Device encryption / BitLocker; Linux: LUKS (reinstall may be required).
3. Enforce via MDM policy so it cannot be turned off; escrow recovery keys in the MDM.
4. Wait for next MDM check-in, re-sync datasets, re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.unencrypted   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself on the device or via your MDM (enable FileVault/BitLocker). Example macOS: sudo fdesetup enable
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.unencrypted
trust status <slug> --json
```
