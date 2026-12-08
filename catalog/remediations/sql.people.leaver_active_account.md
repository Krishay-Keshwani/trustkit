# Leavers still have active accounts

Accounts belonging to terminated people are still active.

Check id: `sql.people.leaver_active_account`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.2 / CC6.3 (removal of access) and ISO 27001 A.5.18 / A.6.5 (access rights, responsibilities after termination). Control IAM-03.

## Console steps
1. Identify the exception rows with `trust check run`; they list `person_id` and system.
2. Map `person_id` to the person via the client's own HR/IdP (do not re-identify through the platform).
3. In the IdP/application admin console, suspend then delete the account; revoke tokens, SSH keys and SSO sessions.
4. Record the removal ticket/timestamp as manual evidence (IAM-03.M1) and fix the offboarding checklist so it cannot recur.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.people.leaver_active_account   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself in the client's IdP/app admin console or its CLI (e.g. suspend the user, then remove). The platform never changes client systems.
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.people.leaver_active_account
trust status <slug> --json
```
