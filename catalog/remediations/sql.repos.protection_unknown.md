# Branch protection unknown

Branch protection status could not be read for some repositories (evidence gap).

Check id: `sql.repos.protection_unknown`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC8.1 and ISO 27001 A.8.32/A.8.4.

## Console steps
1. Grant the read-only token permission to read branch protection/rulesets, or export the settings.
2. Upload a settings export as CHG-01.M1 evidence if API access is not possible.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.repos.protection_unknown   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Adjust the read-only token's scopes (client admin action).
```

## Terraform / IaC
Not applicable (evidence gap).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.repos.protection_unknown
trust status <slug> --json
```
