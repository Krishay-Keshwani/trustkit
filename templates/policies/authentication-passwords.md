---
id: POL-112
title: "Authentication and Password Policy"
version: 0.1
owner_role: "Head of IT"
review_cycle_months: 12
evidence_for: [POL-01.M1]
approved_at: null
approved_by: null
---

# Authentication and Password Policy

> Template v0.1. Replace the {{PLACEHOLDERS}} and adapt to {{COMPANY}}; it is not effective until approved.

## 1. Purpose

Define strong, usable authentication for people and systems.

## 2. Scope

All user accounts, service accounts and credentials used to access {{COMPANY}} systems.

## 3. Policy

1. Multi-factor authentication is mandatory for workforce accounts. Authenticator apps or security keys are preferred; SMS is used only where nothing else is available.
2. Passwords and passphrases are at least 14 characters, not reused across systems and not found in known breach lists. Complexity rules are not required; length is.
3. Passwords are not changed on a calendar schedule but must be changed immediately when compromise is suspected.
4. The approved password manager is used to generate and store passwords. Passwords must not be written down or shared.
5. Accounts lock or throttle after repeated failed attempts. Default and vendor-supplied passwords are changed before use.
6. Single sign-on is used wherever supported so access is controlled and revoked in one place.
7. Service accounts and API keys have an owner, are scoped to least privilege, stored in a secrets manager and rotated at least annually.
8. Customer-facing applications store passwords only as salted slow hashes and offer MFA.

## 4. Responsibilities

- **Head of IT** owns this policy, reviews it every 12 months and approves exceptions.
- **Managers** make sure their teams know and follow it.
- **All personnel** comply with it and report violations or concerns.

## 5. Exceptions and enforcement

Exceptions need a written request, a risk assessment, compensating controls and approval by the policy owner, and expire within 12 months. Violations may result in disciplinary action up to termination of employment or contract.

## 6. Review

Reviewed at least every 12 months and after significant change. Approval, version and date are recorded in the front matter above when this policy is adopted.
