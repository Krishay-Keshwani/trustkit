# Accounts without MFA

Active accounts have no MFA enrolled.

Check id: `sql.accounts.no_mfa`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 and ISO 27001 A.8.5 / A.5.17: workforce access to in-scope systems requires MFA. Control IAM-01.

## Console steps
1. Identify the affected accounts from the check output.
2. Enforce MFA at the IdP (conditional-access/sign-on policy) so enrolment is mandatory at next login.
3. For apps outside SSO, enable MFA per app or move them behind SSO.
4. Re-sync datasets, re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.accounts.no_mfa   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself in the IdP admin console (enforce MFA enrolment policy for all users).
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.accounts.no_mfa
trust status <slug> --json
```
