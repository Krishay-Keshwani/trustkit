# Changes merged without any review

Changes were merged with zero approvals.

Check id: `sql.change.merged_without_review`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC8.1 and ISO 27001 A.8.32 / A.8.25 / A.8.4. Control CHG-01.

## Console steps
1. List change IDs from the check output.
2. For each, perform and record a retrospective review or log it as an approved emergency change.
3. Enable branch protection requiring >= 1 approving review (see github.repo.review_required) and block bypass.
4. Re-sync the changes dataset and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.change.merged_without_review   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself (repository settings): enable required reviews; see github.repo.review_required.md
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
trust check run <slug> --only sql.change.merged_without_review
trust status <slug> --json
```
