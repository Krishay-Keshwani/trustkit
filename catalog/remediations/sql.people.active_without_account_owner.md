# Active accounts without a matching active person

Active accounts exist whose person_id has no active person record (orphan or service accounts).

Check id: `sql.people.active_without_account_owner`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.2 (registration and authorisation) and ISO 27001 A.5.16 / A.5.18 (identity management, access rights). Every account needs an accountable owner. Control IAM-02.

## Console steps
1. List the exception accounts from the check output.
2. For each, find the owner: assign a named owner, convert to a documented service account, or disable it.
3. Fix HR/IdP linkage so `person_id` joins correctly (same email source in both datasets).
4. Re-sync datasets and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.active_without_account_owner   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself in the IdP/app admin console: assign owner or disable the account.
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.active_without_account_owner
trust status <slug> --json
```
