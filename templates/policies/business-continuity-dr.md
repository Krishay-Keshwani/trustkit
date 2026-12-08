---
id: POL-105
title: "Business Continuity and Disaster Recovery Policy"
version: 0.1
owner_role: "Head of Engineering"
review_cycle_months: 12
evidence_for: [POL-01.M1]
approved_at: null
approved_by: null
---

# Business Continuity and Disaster Recovery Policy

> Template v0.1. Replace the {{PLACEHOLDERS}} and adapt to {{COMPANY}}; it is not effective until approved.

## 1. Purpose

Ensure {{COMPANY}} can continue critical services and recover from disruption within agreed objectives.

## 2. Scope

Production systems, supporting services, critical suppliers and the people and facilities needed to operate them.

## 3. Policy

1. A business impact analysis identifies critical services and sets recovery time objectives (RTO) and recovery point objectives (RPO) for each.
2. Production data is backed up on a schedule that meets the RPO. Backups are encrypted, access-controlled and stored separately from the primary environment.
3. Restores are tested at least annually and the results, including time taken and issues found, are recorded.
4. Critical systems are designed for resilience, for example across availability zones, with documented failover procedures.
5. A continuity and disaster recovery plan lists roles, contacts, communication channels and recovery steps, and is exercised at least annually.
6. Dependencies on critical suppliers are identified and alternatives or mitigations are documented.
7. Plans are updated after tests, incidents and significant infrastructure or organisational change.

## 4. Responsibilities

- **Head of Engineering** owns this policy, reviews it every 12 months and approves exceptions.
- **Managers** make sure their teams know and follow it.
- **All personnel** comply with it and report violations or concerns.

## 5. Exceptions and enforcement

Exceptions need a written request, a risk assessment, compensating controls and approval by the policy owner, and expire within 12 months. Violations may result in disciplinary action up to termination of employment or contract.

## 6. Review

Reviewed at least every 12 months and after significant change. Approval, version and date are recorded in the front matter above when this policy is adopted.
