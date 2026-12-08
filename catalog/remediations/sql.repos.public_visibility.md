# Public repositories (review list)

Repositories are publicly visible. Confirm each is intended to be open source.

Check id: `sql.repos.public_visibility`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
ISO 27001 A.8.4 (access to source code) and A.5.12; SOC 2 CC6.1.

## Console steps
1. Confirm intent with the repository owner.
2. Make unintended public repositories private and rotate any secrets they contained.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.repos.public_visibility   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Change repository visibility to private in the code host settings.
```

## Terraform / IaC
GitHub/GitLab provider: set visibility = private in the repository resource.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.repos.public_visibility
trust status <slug> --json
```
