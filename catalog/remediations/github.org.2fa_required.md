# Organization requires two-factor authentication

The GitHub organization does not require two-factor authentication for members.

Check id: `github.org.2fa_required`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC6.1 and ISO 27001 A.8.5 / A.5.17: source control holds production code and secrets, so MFA must be enforced. Control IAM-01.

## Console steps
1. GitHub -> Organization -> Settings -> Authentication security.
2. Tick 'Require two-factor authentication for everyone in your organization' and save.
3. Members without 2FA are removed after notice; warn them first (list them with the read-only command below).

## CLI
Read-only verify (safe to run):

```
gh api orgs/<org>/members?filter=2fa_disabled --paginate --jq '.[].login' | wc -l   # prints a count only
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself (org owner only; removes members without 2FA after the grace period):
# Settings -> Authentication security in the console is the supported way; the REST API has no stable endpoint to set this.
```

## Terraform / IaC
Not applicable for the enforcement toggle (no provider support). Org membership can still be code-managed with the `integrations/github` provider.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only github.org.2fa_required
trust status <slug> --json
```
