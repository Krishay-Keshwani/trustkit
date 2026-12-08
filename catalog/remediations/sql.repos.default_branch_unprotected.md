# Repositories with unprotected default branch

Repositories' default branches have no branch protection.

Check id: `sql.repos.default_branch_unprotected`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC8.1 and ISO 27001 A.8.32 / A.8.4: protection stops unreviewed or force-pushed changes. Control CHG-01.

## Console steps
1. List repositories from the check output.
2. Repository -> Settings -> Branches/Rulesets: protect the default branch with required PR reviews (see github.repo.review_required).
3. Disallow force-pushes and deletions; include administrators.
4. Re-sync the repos dataset and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.repos.default_branch_unprotected   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself: gh api -X PUT repos/<org>/<repo>/branches/<branch>/protection --input C:/path/protection.json
```

## Terraform / IaC
```hcl
resource "github_branch_protection" "main" {
  repository_id  = github_repository.repo.node_id
  pattern        = "main"
  enforce_admins = true
  required_pull_request_reviews {
    required_approving_review_count = 1
    dismiss_stale_reviews           = true
  }
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.repos.default_branch_unprotected
trust status <slug> --json
```
