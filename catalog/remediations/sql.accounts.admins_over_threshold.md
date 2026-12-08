# Too many administrators

A system has more than 5 active administrator accounts.

Check id: `sql.accounts.admins_over_threshold`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1/CC6.3 and ISO 27001 A.8.2 (privileged access rights): admin rights follow least privilege. Control IAM-04.

## Console steps
1. List the administrators per system from the check output (person_id, system).
2. Confirm a business need for each admin with the system owner.
3. Downgrade unneeded admins to standard roles; use just-in-time elevation (PIM/role requests) where the system supports it.
4. Record the review as IAM-04.M1 evidence (`trust evidence add`).
5. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.accounts.admins_over_threshold   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: In the IdP/SaaS admin console, remove the admin role from the accounts the owner did not justify.
```

## Terraform / IaC
If roles are managed as code (e.g. Okta/Entra/GitHub Terraform providers), remove the role assignment resources and apply in the client's pipeline.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.accounts.admins_over_threshold
trust status <slug> --json
```
