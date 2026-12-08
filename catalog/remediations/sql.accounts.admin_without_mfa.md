# Admin accounts without MFA

Administrator accounts have MFA disabled.

Check id: `sql.accounts.admin_without_mfa`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 / CC6.3 and ISO 27001 A.8.5 / A.8.2: privileged identities need strong authentication. Control IAM-01 / IAM-04.

## Console steps
1. Identify affected admin accounts from the check output.
2. IdP admin console -> Security -> Authentication policies: require MFA for admin roles (phishing-resistant preferred).
3. Ask each admin to enrol; suspend admin role until enrolled.
4. Re-sync datasets, re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.accounts.admin_without_mfa   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself in the IdP/SaaS admin console (policy change enforcing MFA for admins).
```

## Terraform / IaC
Not applicable: this finding comes from people/HR/IdP/MDM data, so the change is made in that system (or its own IaC provider if the client manages it as code).

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.accounts.admin_without_mfa
trust status <slug> --json
```
