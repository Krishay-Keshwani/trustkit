# Broad OAuth grants

An OAuth application holds grants from more than 10 users.

Check id: `sql.vendors.oauth_grant_wide`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.5.23 and A.8.3; SOC 2 CC6.1/CC9.2.

## Console steps
1. Review the app's requested scopes and vendor.
2. Approve it centrally (admin consent) or revoke user grants and block the app.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.vendors.oauth_grant_wide   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Revoke or restrict the OAuth app in Google Workspace / Microsoft Entra admin (client admin action).
```

## Terraform / IaC
Not applicable.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.vendors.oauth_grant_wide
trust status <slug> --json
```
