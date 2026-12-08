# Changes without a ticket reference

Merged changes do not reference a ticket, so authorisation cannot be traced.

Check id: `sql.change.no_ticket_ref`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC8.1 and ISO 27001 A.8.32: changes are authorised and traceable. Control CHG-01.

## Console steps
1. Require a ticket key in PR titles/branches (PR template + CI check).
2. Back-fill ticket links for the listed changes where possible.
3. Document the exception path for emergency changes.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.change.no_ticket_ref   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Add a required status check that validates the ticket reference (repository settings / branch rules).
```

## Terraform / IaC
GitHub/GitLab providers: add the branch-protection required status check resource in the client's IaC.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.change.no_ticket_ref
trust status <slug> --json
```
