# People without a managed device record

Active people have no device in the endpoint dataset.

Check id: `sql.devices.person_without_device_record`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.8 and ISO 27001 A.8.1: every workforce member accessing in-scope systems should use a managed, inventoried device. Control END-01.

## Console steps
1. List the `person_id`s.
2. Determine whether the person has a device not yet enrolled, uses BYOD, or the person is out of scope (e.g. no system access).
3. Enrol the device in MDM or document a BYOD exception with compensating controls.
4. Re-sync the devices dataset and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.devices.person_without_device_record   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself in the MDM (enrol the person's device and assign it to them).
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.devices.person_without_device_record
trust status <slug> --json
```
