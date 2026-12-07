# CERT-In 6-hour reporting window missed or at risk

Incidents were not reported to CERT-In within 6 hours of detection (or are approaching it).

Check id: `sql.incidents.cert_in_6h`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
CERT-In directions (2022) require reporting cyber incidents within 6 hours; SOC 2 CC7.3 / CC7.4 and ISO 27001 A.5.24 / A.5.26 require defined incident response. Control INC-01. Whether an incident is reportable is the client's determination.

## Console steps
1. List incident IDs from the check output.
2. Confirm with the incident owner whether the incident is reportable; if yes report at once via CERT-In's channel.
3. Record `reported_to_regulator_at` in the incident record/source system.
4. Add a regulator clock step to the incident runbook (`trust incident due` shows open clocks).

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.incidents.cert_in_6h   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: submit the report through the regulator's official channel. The platform never contacts regulators.
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.incidents.cert_in_6h
trust status <slug> --json
```
