# Default branch requires at least one approving review

The repository's default branch does not require a pull-request approving review before merge.

Check id: `github.repo.review_required`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC8.1 (authorised, reviewed changes) and ISO 27001 A.8.32 / A.8.25 / A.8.4. Enforced review is the primary evidence of change authorisation. Control CHG-01.

## Console steps
1. Repository -> Settings -> Branches -> Add branch protection rule (or Rulesets -> New branch ruleset).
2. Pattern: the default branch (e.g. main). Tick 'Require a pull request before merging' and 'Require approvals' >= 1.
3. Also enable 'Dismiss stale approvals' and 'Do not allow bypassing'; include administrators.
4. Add required status checks if CI exists.

## CLI
Read-only verify (safe to run):

```
gh api repos/<org>/<repo>/branches/<branch>/protection --jq '.required_pull_request_reviews.required_approving_review_count'
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself (changes the repository's protection):
gh api -X PUT repos/<org>/<repo>/branches/<branch>/protection --input C:/path/protection.json
# protection.json: {"required_status_checks":null,"enforce_admins":true,"required_pull_request_reviews":{"required_approving_review_count":1},"restrictions":null}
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
trust check run <slug> --only github.repo.review_required
trust status <slug> --json
```
