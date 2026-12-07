# Content library

Reviewed, original-wording starter content. It is a template set: adapt it, have it approved, and do not describe the company as compliant or certified on the strength of it.

| Path | What | Schema (`trustkit.content`) |
|---|---|---|
| `content/training/*.yaml` | 7 awareness modules, 6-10 questions each, `pass_score: 80` | `TrainingModule` |
| `content/questionnaires/*.yaml` | `vendor-security-lite` (69 questions), `vendor-ai` (25), `vendor-privacy` (25) | `Questionnaire` |
| `templates/policies/*.md` | 20 policy templates, YAML front matter + markdown | `PolicyMeta` |

## Training modules

```yaml
id: security-awareness          # equals the file name
title: ...
minutes: 20
pass_score: 80
body_md: |                      # markdown; {{COMPANY}} placeholder
  ...
questions:
  - {q: "...", options: ["...", "...", "..."], answer: 1}   # answer = index into options
```

Modules: security-awareness, phishing-and-social-engineering, data-protection-dpdp-gdpr, secure-coding-basics, ai-acceptable-use, incident-reporting, remote-work-and-devices. Correct answers are spread across positions. `TrainingModule.score(answers)` and `.passed(answers)` compute the percentage deterministically. The DPDP/GDPR module is awareness material and not legal advice; the regulatory facts it states (72-hour GDPR notification, CERT-In 6-hour reporting, INR 250 crore DPDP cap, 18 as the DPDP child threshold) should be rechecked when the law changes.

## Questionnaires

```yaml
id: vendor-ai
title: ...
sections:
  - title: ...
    questions:
      - {id: VAI-GOV-01, text: "...", type: yesno|text|choice, options: [...], maps_to: [AIG-100]}
```

`options` are required for `choice` and forbidden otherwise; `maps_to` lists catalog **control ids** (at least one) and question ids are unique across the file. The privacy questionnaire maps to the nearest existing controls (POL-01, VEN-01, CRY-01, IAM-02, INC-01...), because the catalog has no dedicated privacy controls yet.

## Policy templates

Front matter:

```yaml
id: POL-101               # POL-101..POL-120 so they never collide with control POL-01
title: ...
version: 0.1
owner_role: CEO
review_cycle_months: 12
evidence_for: [POL-01.M1]  # evidence spec ids that the approved policy supports
approved_at: null          # filled in on adoption
approved_by: null
```

Policies: information-security, access-control, acceptable-use, asset-management, business-continuity-dr, change-management, cryptography, data-classification, data-retention-disposal, incident-response, logging-monitoring, authentication-passwords, physical-security, privacy-data-protection, risk-management, secure-development, vendor-management, vulnerability-management, hr-security, ai-acceptable-use.

Placeholders (`{{COMPANY}}`, `{{SECURITY_OWNER}}`, `{{INCIDENT_CONTACT}}`, `{{PRIVACY_CONTACT}}`, `{{AI_APPROVER}}`, `{{CUSTOMER_DATA_DELETION_DAYS}}`, `{{RISK_APPETITE_THRESHOLD}}`) must be replaced before approval. Numbers in the templates (quarterly access review, 15-minute screen lock, vulnerability SLAs 15/30/90/180 days, annual restore and incident-response tests) match the catalog's controls and the default client `sla`.

## Validation

`tests/endpoint/test_content_library.py` parses every file against its schema and checks that every `maps_to` id is a catalog control and every `evidence_for` id is an existing evidence spec (`trustkit.content.check_references`). Run `uv run pytest -q tests/endpoint`.
