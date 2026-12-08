---
id: POL-106
title: "Change Management Policy"
version: 0.1
owner_role: "Head of Engineering"
review_cycle_months: 12
evidence_for: [POL-01.M1]
approved_at: null
approved_by: null
---

# Change Management Policy

> Template v0.1. Replace the {{PLACEHOLDERS}} and adapt to {{COMPANY}}; it is not effective until approved.

## 1. Purpose

Make sure changes to production systems are authorised, reviewed, tested and traceable.

## 2. Scope

Changes to application code, infrastructure, configuration, databases and security tooling in production and pre-production environments.

## 3. Policy

1. Every production change is made through a pull request or ticket and has an identifiable author, approver and timestamp.
2. A person other than the author reviews and approves each change before it is merged. Branch protection enforces this on default branches.
3. Automated tests and security scans must pass before deployment. Failing checks are not overridden without recorded approval.
4. Infrastructure is defined as code where practical, and changes pass through the same review process.
5. High-risk changes have a rollback plan and are scheduled to limit customer impact.
6. Emergency changes may be deployed with verbal approval but must be reviewed retrospectively within two business days.
7. Developers do not have unreviewed write access to production; deployment credentials are held by the pipeline, not individuals.
8. Changes are linked to a ticket or reference so that auditors can trace requirement, approval and deployment.

## 4. Responsibilities

- **Head of Engineering** owns this policy, reviews it every 12 months and approves exceptions.
- **Managers** make sure their teams know and follow it.
- **All personnel** comply with it and report violations or concerns.

## 5. Exceptions and enforcement

Exceptions need a written request, a risk assessment, compensating controls and approval by the policy owner, and expire within 12 months. Violations may result in disciplinary action up to termination of employment or contract.

## 6. Review

Reviewed at least every 12 months and after significant change. Approval, version and date are recorded in the front matter above when this policy is adopted.
