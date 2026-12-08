# MFA status unknown for an account source

At least one connected system does not report MFA status, so MFA cannot be evidenced from data.

Check id: `sql.accounts.mfa_unknown_system`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 and ISO 27001 A.8.5: MFA must be demonstrable. This is an evidence gap, not a confirmed failure.

## Console steps
1. Identify the systems listed in the check output.
2. Prefer moving the system behind SSO so the IdP's MFA status applies.
3. Otherwise export the system's MFA report and upload it as IAM-01.M1 evidence, or add a connector dataset that includes the MFA field.
4. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.accounts.mfa_unknown_system   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Enable SSO enforcement in the system's admin console, or export its MFA report.
```

## Terraform / IaC
Not applicable (evidence gap).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.accounts.mfa_unknown_system
trust status <slug> --json
```
