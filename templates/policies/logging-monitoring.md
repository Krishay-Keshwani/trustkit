---
id: POL-111
title: "Logging and Monitoring Policy"
version: 0.1
owner_role: "Head of Engineering"
review_cycle_months: 12
evidence_for: [POL-01.M1]
approved_at: null
approved_by: null
---

# Logging and Monitoring Policy

> Template v0.1. Replace the {{PLACEHOLDERS}} and adapt to {{COMPANY}}; it is not effective until approved.

## 1. Purpose

Create reliable records of security-relevant activity and detect suspicious behaviour in time to act.

## 2. Scope

Production systems, cloud control planes, identity providers, endpoints and security tooling.

## 3. Policy

1. Cloud control-plane activity is logged in all regions with log integrity validation enabled.
2. Authentication events, administrative actions, access to Restricted data and security tool alerts are logged centrally.
3. Logs record who, what, when and from where, but must not contain passwords, tokens, full request bodies or unnecessary personal data.
4. Logs are protected from alteration and deletion, access is restricted, and they are retained for at least 12 months.
5. Managed threat detection is enabled on production accounts. Alerts are triaged by a named owner within agreed targets and outcomes are recorded.
6. Clocks are synchronised to a trusted time source.
7. Monitoring coverage and alert rules are reviewed at least annually and after significant incidents.

## 4. Responsibilities

- **Head of Engineering** owns this policy, reviews it every 12 months and approves exceptions.
- **Managers** make sure their teams know and follow it.
- **All personnel** comply with it and report violations or concerns.

## 5. Exceptions and enforcement

Exceptions need a written request, a risk assessment, compensating controls and approval by the policy owner, and expire within 12 months. Violations may result in disciplinary action up to termination of employment or contract.

## 6. Review

Reviewed at least every 12 months and after significant change. Approval, version and date are recorded in the front matter above when this policy is adopted.
