---
id: POL-116
title: "Secure Development Policy"
version: 0.1
owner_role: "Head of Engineering"
review_cycle_months: 12
evidence_for: [POL-01.M1]
approved_at: null
approved_by: null
---

# Secure Development Policy

> Template v0.1. Replace the {{PLACEHOLDERS}} and adapt to {{COMPANY}}; it is not effective until approved.

## 1. Purpose

Build security into software from design to deployment.

## 2. Scope

All software developed, configured or operated by or for {{COMPANY}}, including infrastructure code and AI-enabled features.

## 3. Policy

1. Security and privacy requirements are considered at design time; significant features receive a threat-modelling or design review.
2. Developers follow secure-coding guidance covering input validation, parameterised queries, output encoding, authorisation checks per object, safe error handling and secret management, and complete secure-coding training annually.
3. Source code is held in a managed repository with branch protection, required review and secret scanning.
4. Dependencies are inventoried, pinned and scanned. New third-party packages are reviewed before use. Critical findings are fixed within the vulnerability SLAs.
5. Static analysis, dependency scanning and automated tests run in the pipeline for every change.
6. Development, test and production environments are separated; production secrets and customer data are not available in development.
7. Releases are built and deployed by the pipeline from reviewed code. Third-party code and models are evaluated before inclusion.
8. An independent penetration test of production-facing applications is carried out at least annually, with findings tracked to closure.

## 4. Responsibilities

- **Head of Engineering** owns this policy, reviews it every 12 months and approves exceptions.
- **Managers** make sure their teams know and follow it.
- **All personnel** comply with it and report violations or concerns.

## 5. Exceptions and enforcement

Exceptions need a written request, a risk assessment, compensating controls and approval by the policy owner, and expire within 12 months. Violations may result in disciplinary action up to termination of employment or contract.

## 6. Review

Reviewed at least every 12 months and after significant change. Approval, version and date are recorded in the front matter above when this policy is adopted.
