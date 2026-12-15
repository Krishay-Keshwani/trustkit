---
name: grc-risk
description: "Use when running a risk assessment or risk register"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, risk, register, treatment]
    related_skills: [grc-gap, grc-policy, grc-vendor-review, grc-ai-governance]
---

# Risk Assessment & Register

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- Annual (or after a major change) risk assessment for ISO 27001 6.1.2/6.1.3, SOC 2 CC3, NIST, DORA.
- Risk treatment plan or SoA needs updating.
- A gap or incident should be reflected in the risk register.

## Commands
```
trust risk validate <slug>          # schema + scoring + owner/treatment checks on risks/*.yaml
trust risk report <slug>            # register summary into reports/
trust soa <slug>                    # ties treated risks to controls (ISO 27001)
trust status <slug> --json
trust playbook run <slug> annual-risk-assessment --dry-run
```

## Workflow
1. State client slug and the file (`risks/<id>.yaml` or the register file) before writing.
2. Collect context from `engagement.md`, `program.yaml`, `trust status --json` (failing controls = known weaknesses) and vendors/assets lists; ask for missing scope.
3. For each risk: asset/process, threat, vulnerability, likelihood, impact, inherent score, treatment (mitigate/accept/transfer/avoid), owner ROLE, controls (IDs) and residual score.
4. Run `trust risk validate <slug>` until it exits 0; then `trust risk report <slug>`.
5. Risk acceptance is a human decision recorded with approver role and date; never accept on the client's behalf.
6. Link each treatment to control IDs so `trust status` reflects it; list controls without a risk and risks without a control.

## Pitfalls
- Use IDs and roles, not named individuals.
- Scores must be reproducible: state the scale used.
- Don't copy risks from another client; use the generic catalog risk examples only.
- Readiness language: "risk is treated / evidenced", not "compliant".
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
risk: R-001
title: <short>
asset: <asset id>
threat: <...>   vulnerability: <...>
likelihood: <1-5>   impact: <1-5>   inherent: <n>
treatment: mitigate   owner_role: <role>
controls: [IAM-01, ...]   residual: <n>   review_by: <date>
```
