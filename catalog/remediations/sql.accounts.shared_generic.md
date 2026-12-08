# Shared or generic accounts

Active accounts with generic names (admin, root, test, service...) were found.

Check id: `sql.accounts.shared_generic`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 and ISO 27001 A.5.16/A.5.17: individual accountability; shared credentials break attribution.

## Console steps
1. Review each listed account; distinguish service accounts from shared human logins.
2. Replace shared human logins with named accounts; vault any remaining break-glass credentials with checkout logging.
3. Document service accounts with an owner and rotation schedule.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.accounts.shared_generic   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Disable shared human accounts in the system's admin console; rotate credentials of retained break-glass accounts.
```

## Terraform / IaC
Remove or rename the generic user resources in the client's IaC.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.accounts.shared_generic
trust status <slug> --json
```
