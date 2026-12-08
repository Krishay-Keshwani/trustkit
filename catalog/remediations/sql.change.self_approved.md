# Changes approved by their own author

Merged changes were approved only by the author.

Check id: `sql.change.self_approved`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC8.1 and ISO 27001 A.8.32 / A.8.25: review must come from someone other than the author. Control CHG-01.

## Console steps
1. List change IDs from the check output.
2. For each, obtain retrospective review from another engineer and record it, or document an emergency-change exception with approver.
3. Tighten branch protection: require review from someone other than the last pusher (`require_last_push_approval`) and disallow admin bypass.
4. Re-sync the changes dataset and re-run the check.

## CLI
Read-only verify (safe to run):

```
trust dataset sync <slug> && trust check run <slug> --only sql.change.self_approved   # read-only; exception rows are person_id / ids, not names
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself (repository settings): gh api -X PUT repos/<org>/<repo>/branches/<branch>/protection --input C:/path/protection.json  # with require_last_push_approval=true
```

## Terraform / IaC
```hcl
resource "github_branch_protection" "main" {
  repository_id  = github_repository.repo.node_id
  pattern        = "main"
  enforce_admins = true
  required_pull_request_reviews {
    required_approving_review_count = 1
    require_last_push_approval      = true
  }
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only sql.change.self_approved
trust status <slug> --json
```
