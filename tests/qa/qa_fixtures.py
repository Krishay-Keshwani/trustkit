"""Constants for the qa tests: a synthetic client with a known mix of passing and unevidenced controls."""
from datetime import datetime, timezone

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
PASSING = ["IAM-02", "IAM-03", "HR-01", "HR-02", "POL-01", "RSK-01", "END-01"]   # manual-only controls
POLICY_APPROVED = """---
id: POL-RET
title: Data retention policy
version: 2
approved_at: 2026-11-15
approved_by: ceo
---
# Data retention policy

## Retention periods
Customer data is retained for the duration of the contract and deleted within 90 days after termination, unless a legal hold applies.

## Deletion
Deletion requests are executed by the platform team and logged for audit.
"""
POLICY_DRAFT = """---
id: POL-SEC
title: Secrets handling policy
approved_at: null
---
# Secrets handling

## Storage
Secrets and API keys are stored in a managed vault and rotated every 90 days.
"""
