# GuardDuty detector exists in home region

GuardDuty is not enabled in the home region, so there is no managed threat detection.

Check id: `aws.guardduty.enabled`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.1 / CC7.2 (detection of anomalies and security events) and ISO 27001 A.8.16 (monitoring activities). Control MON-01.

## Console steps
1. GuardDuty console (home region) -> Get started -> Enable GuardDuty.
2. Enable relevant protection plans (S3, EKS, Malware) as budget allows.
3. Route findings to the security contact (EventBridge -> SNS/email/ticket).
4. Repeat in other regions in use, or enable via a delegated administrator for the organisation.

## CLI
Read-only verify (safe to run):

```
aws guardduty list-detectors --region <region> --profile <readonly-profile>
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself:
aws guardduty create-detector --enable --region <region>
```

## Terraform / IaC
```hcl
resource "aws_guardduty_detector" "main" {
  enable = true
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only aws.guardduty.enabled
trust status <slug> --json
```
