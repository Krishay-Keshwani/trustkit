# AI applications discovered (review list)

AI applications were discovered in use. This is a review list for the AI-use register, not necessarily a violation.

Check id: `sql.apps.ai_discovered`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO/IEC 42001 and EU AI Act deployer duties; ISO 27001 A.5.23 (cloud services) and vendor management (VEN-01).

## Console steps
1. Run `trust discover <slug>` and review vendors/proposed.yaml and ai-systems/proposed.yaml.
2. Approve or reject each AI tool; record approved tools in ai-systems/register.yaml with risk tier and data shared.
3. Block unapproved tools at the IdP/CASB/browser policy layer if required by policy.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.apps.ai_discovered   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Approve/block apps in the IdP app catalog or CASB (client admin action).
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.apps.ai_discovered
trust status <slug> --json
```
