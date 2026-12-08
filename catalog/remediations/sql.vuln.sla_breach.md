# Vulnerability findings past SLA

Open findings have been open longer than the SLA for their severity (program.yaml `sla`).

Check id: `sql.vuln.sla_breach`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.1 and ISO 27001 A.8.8 (management of technical vulnerabilities): findings must be remediated within the defined timeframe. Control VUL-01.

## Console steps
1. List finding IDs and severities from the check output.
2. Triage with the asset owner: patch, mitigate, or accept with approver and expiry.
3. Close fixed findings in the scanner; confirm the scanner reflects the closure.
4. If SLAs are unrealistic, revise `sla` in program.yaml through the owner's approval, not to hide breaches.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.vuln.sla_breach   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: patch or mitigate the affected asset, then rescan.
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.vuln.sla_breach
trust status <slug> --json
```
