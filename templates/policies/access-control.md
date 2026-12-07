---
id: POL-102
title: "Access Control Policy"
version: 0.1
owner_role: "Head of Engineering"
review_cycle_months: 12
evidence_for: [POL-01.M1, POL-01.M2]
approved_at: null
approved_by: null
---

# Access Control Policy

> Template v0.1. Replace the {{PLACEHOLDERS}} and adapt to {{COMPANY}}; it is not effective until approved.

## 1. Purpose

Make sure only authorised people and services can reach {{COMPANY}} systems and data, and only to the extent their role requires.

## 2. Scope

All systems, applications, networks, cloud accounts and data stores used for {{COMPANY}} business, including those operated by vendors on our behalf.

## 3. Policy

1. Every user has a unique identity. Shared or generic accounts are not permitted except documented service accounts with a named owner.
2. Access is requested, approved by the system owner or manager, and recorded before it is granted. Role-based access is preferred.
3. Least privilege applies: users receive the minimum access needed. Administrative and production access is limited to named individuals and reviewed at least quarterly.
4. Multi-factor authentication is required for all workforce access to production, cloud consoles, source control, identity provider and email.
5. Access is reviewed at least quarterly by the system owner; unneeded access is removed and the review is retained as evidence.
6. Access is revoked within one business day of termination or role change, and company assets are returned.
7. Cloud root and break-glass accounts are protected by MFA, have no long-lived access keys, are not used for daily work and their use is alerted.
8. Remote access to internal systems uses approved, encrypted channels.
9. Customer data access by staff is limited to what support or engineering tasks require and is logged.

## 4. Responsibilities

- **Head of Engineering** owns this policy, reviews it every 12 months and approves exceptions.
- **Managers** make sure their teams know and follow it.
- **All personnel** comply with it and report violations or concerns.

## 5. Exceptions and enforcement

Exceptions need a written request, a risk assessment, compensating controls and approval by the policy owner, and expire within 12 months. Violations may result in disciplinary action up to termination of employment or contract.

## 6. Review

Reviewed at least every 12 months and after significant change. Approval, version and date are recorded in the front matter above when this policy is adopted.
