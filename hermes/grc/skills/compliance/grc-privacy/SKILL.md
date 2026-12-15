---
name: grc-privacy
description: "Use when handling GDPR, DPDP, HIPAA privacy or DSARs"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, privacy, gdpr, dpdp, hipaa, dsar, ropa, dpia]
    related_skills: [grc-policy, grc-vendor-review, grc-risk, grc-ai-governance]
---

# Privacy (RoPA, DPIA, DSAR, Incidents)

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- Building or updating the Record of Processing Activities (GDPR Art. 30), DPDP notices/consent, HIPAA safeguards.
- A DPIA/PIA is needed for new processing.
- A data subject request arrives, or a personal-data incident occurs (breach clocks: GDPR 72h, CERT-In 6h).

## Commands
```
trust privacy ropa <slug>                              # RoPA draft/validation from privacy/ropa.yaml
trust privacy dpia <slug> --name "<processing>"        # DPIA skeleton
trust privacy dsar <slug> --id DSAR-001 --type access  # open/track a request (due-date clock)
trust incident add <slug> --severity high --title "<..>" --detected-at 2026-12-08T09:00:00Z
trust incident list <slug>
trust incident due <slug>                              # regulator deadlines still open
trust assets <slug>
trust catalog coverage gdpr-2016-679
trust status <slug> --json
```

## Workflow
1. State client slug and the regime(s) in scope (GDPR, DPDP, HIPAA, ...); read `engagement.md`.
2. RoPA: processing purposes, data categories, subjects, recipients/processors (link vendors), transfers, retention, security measures (control IDs). `trust privacy ropa`.
3. DPIA when high risk (large-scale special data, profiling, new tech incl. AI): `trust privacy dpia`; human DPO/owner signs off.
4. DSAR: identify by `person_id` or the requester's reference; do not paste personal data into notes. Track the deadline (GDPR one month, DPDP as rules prescribe) and finish via the owner.
5. Incidents: `trust incident add` then `trust incident due`; regulator notification is a human/legal decision, and you prepare the facts.

## Pitfalls
- Don't open `datasets/_identities.jsonl` or re-identify people unless the task requires it and the user approved.
- Legal conclusions (lawful basis, adequacy, breach notifiability) are the client's/counsel's; present options and cite the requirement.
- Never write names/emails into logs or tasks; use IDs.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
RoPA entry: <id> Purpose: <..> Lawful basis (client determination): <..>
Data categories: <..> Subjects: <..> Recipients: <vendor ids> Transfers: <..> Retention: <..> Controls: <IDs>
DSAR: <id> type <..> received <date> due <date> status <..>
```
