# Multi-region CloudTrail with log file validation

No multi-region CloudTrail trail with log file validation exists, so account activity is not reliably logged or tamper-evident.

Check id: `aws.cloudtrail.multi_region`. Readiness guidance only; the platform never applies changes to client systems.

## Why it matters
SOC 2 CC7.2 (monitoring of system components) and ISO 27001 A.8.15 (logging). Auditors expect complete, protected audit logs. Control LOG-01.

## Console steps
1. CloudTrail console -> Trails -> Create trail (or edit the existing one).
2. Enable 'Apply trail to all regions' and 'Log file validation'.
3. Deliver to a dedicated S3 bucket with Block Public Access, versioning and restricted write access; optionally send to CloudWatch Logs.
4. Enable management events (read + write).

## CLI
Read-only verify (safe to run):

```
aws cloudtrail describe-trails --region <region> --profile <readonly-profile> --query 'trailList[].{n:Name,mr:IsMultiRegionTrail,v:LogFileValidationEnabled}'
```

Change command - **run this yourself** (or have the client's administrator run it; the analyst never executes it):

```
# Run this yourself (creates a trail in the client's account):
aws cloudtrail create-trail --name org-trail --s3-bucket-name <log-bucket> --is-multi-region-trail --enable-log-file-validation
aws cloudtrail start-logging --name org-trail
```

## Terraform / IaC
```hcl
resource "aws_cloudtrail" "main" {
  name                          = "org-trail"
  s3_bucket_name                = aws_s3_bucket.trail_logs.id
  is_multi_region_trail         = true
  enable_log_file_validation    = true
  include_global_service_events = true
}
```

## Verify
After the change is applied by the client, re-run the check and confirm it passes:

```
trust check run <slug> --only aws.cloudtrail.multi_region
trust status <slug> --json
```
