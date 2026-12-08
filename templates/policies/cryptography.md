---
id: POL-107
title: "Cryptography Policy"
version: 0.1
owner_role: "Head of Engineering"
review_cycle_months: 12
evidence_for: [POL-01.M1]
approved_at: null
approved_by: null
---

# Cryptography Policy

> Template v0.1. Replace the {{PLACEHOLDERS}} and adapt to {{COMPANY}}; it is not effective until approved.

## 1. Purpose

Protect information with appropriate, current cryptography and manage keys safely.

## 2. Scope

All systems and data where encryption, hashing, signing or key management is used.

## 3. Policy

1. Customer data and credentials are encrypted at rest using strong algorithms (for example AES-256) and in transit using TLS 1.2 or higher.
2. Disk encryption is enabled on all workforce laptops and mobile devices that can access company data.
3. Passwords are stored only as salted hashes made with a slow algorithm such as argon2id, bcrypt or scrypt.
4. Only well-known, peer-reviewed algorithms and libraries are used. MD5, SHA-1 (for security purposes), DES and TLS versions below 1.2 are prohibited.
5. Keys are generated and stored in a managed key service or hardware module, access is limited and logged, and keys are rotated at least annually or on suspected compromise.
6. Secrets are never stored in source code, tickets or chat. They are held in a secrets manager and rotated when exposed.
7. Certificates are inventoried, monitored for expiry and renewed before they lapse.

## 4. Responsibilities

- **Head of Engineering** owns this policy, reviews it every 12 months and approves exceptions.
- **Managers** make sure their teams know and follow it.
- **All personnel** comply with it and report violations or concerns.

## 5. Exceptions and enforcement

Exceptions need a written request, a risk assessment, compensating controls and approval by the policy owner, and expire within 12 months. Violations may result in disciplinary action up to termination of employment or contract.

## 6. Review

Reviewed at least every 12 months and after significant change. Approval, version and date are recorded in the front matter above when this policy is adopted.
