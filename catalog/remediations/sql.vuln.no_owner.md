# Open findings without an asset/owner

Open findings do not name an asset, so no owner is accountable.

Check id: `sql.vuln.no_owner`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.1 and ISO 27001 A.8.8 / A.5.9.

## Console steps
1. Map each finding to an asset and owner in the tracker.
2. Configure the scanner to tag assets with owners.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.vuln.no_owner   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Update the findings in the scanner/tracker.
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.vuln.no_owner
trust status <slug> --json
```
