---
name: grc-ai-governance
description: "Use when assessing AI use, ISO 42001 or EU AI Act readiness"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, ai, iso42001, ai-act, governance]
    related_skills: [grc-risk, grc-vendor-review, grc-policy, grc-integrations]
---

# AI Governance (ISO 42001 / EU AI Act / NIST AI RMF)

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- The client builds or uses AI systems and needs an AI inventory, impact assessment and controls.
- Discovery found AI apps (`apps.is_ai`).
- ISO 42001, NIST AI RMF or EU AI Act readiness.

## Commands
```
trust ai list <slug>                                  # AI system inventory
trust ai propose <slug> --name "<system>" --purpose "<...>" --provider "<vendor>"   # draft an inventory entry (a proposal for human review)
trust ai validate <slug>                              # schema + risk-tier + owner/impact checks
trust discover <slug>                                 # AI apps seen in datasets
trust catalog coverage iso42001-2023
trust status <slug> --json
trust vendor score <slug> <ai-vendor-id>
```

## Workflow
1. State client slug and the AI system.
2. Inventory: `trust ai list`; `trust discover` finds unsanctioned AI apps. Use `trust ai propose` for new entries; a human confirms them.
3. Classify: purpose, data used (personal data?), affected persons, human oversight, provider/model, EU AI Act risk tier (state your reasoning; it is the client's determination, not a legal opinion).
4. `trust ai validate <slug>` until clean; link to risks (`grc-risk`), vendor review (`grc-vendor-review`), DPIA (`grc-privacy`).
5. Check ISO 42001 / NIST AI RMF coverage with `trust catalog coverage`; list gaps and policies needed (acceptable use, model lifecycle).

## Pitfalls
- Regulatory classification is a client/legal decision; give the reasoning and flag "confirm with counsel".
- Do not send client data to AI services to "test" them.
- No claims of compliance with the AI Act or certification to ISO 42001.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
AI system: <id>  Owner role: <role>  Purpose: <..>  Provider: <vendor>
Data: <types, personal y/n>  Oversight: <..>  Risk tier (client determination): <..>
Controls: <IDs>  Risks: <IDs>  DPIA: <ref>  Gaps: <..>
```
