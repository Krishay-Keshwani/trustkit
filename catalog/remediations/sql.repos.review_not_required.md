# Protected branches without required review

Protected default branches do not require an approving review.

Check id: `sql.repos.review_not_required`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC8.1 and ISO 27001 A.8.32. Control CHG-01.

## Console steps
1. Require at least one approving review (and dismiss stale approvals) on the default branch.
2. Prevent administrators from bypassing the rule.
3. Re-sync datasets (`trust dataset sync <slug>`) and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.repos.review_not_required   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: Enable 'require pull request reviews before merging' in branch protection or rulesets.
```

## Terraform / IaC
GitHub provider: `github_branch_protection` with `required_pull_request_reviews { required_approving_review_count = 1 }`.

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.repos.review_not_required
trust status <slug> --json
```
