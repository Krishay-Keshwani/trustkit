---
name: grc-questionnaire
description: "Use when answering customer security questionnaires"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, questionnaire, trust, sales, answers]
    related_skills: [grc-evidence, grc-policy, grc-auditor-pbc, grc-privacy]
---

# Security Questionnaire Answers

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- A prospect or customer sends a security questionnaire (SIG, CAIQ, custom spreadsheet).
- The client wants a reusable answer bank backed by evidence.

## Commands
```
trust kb add <slug> C:/path/policy-or-faq.md --title "Access control policy"     # add to the client's knowledge base
trust answers build <slug>                           # answer bank: question -> answer + control + evidence IDs
trust questionnaire fill <slug> C:/path/questionnaire.xlsx --out C:/path/filled.xlsx
trust status <slug> --json
trust mcp                                            # expose answers/status read-only to other agents
```

## Workflow
1. State client slug and questionnaire file.
2. Ensure the knowledge base has current policies (`trust kb add`); `trust answers build`.
3. `trust questionnaire fill`; review each auto-filled row: answers must be supported by a control with `pass` status and evidence IDs.
4. Where status is not `pass`, answer truthfully ("in progress", "planned <date>") or leave for the human; never overclaim.
5. Flag items with no basis for a human decision; list evidence IDs per answer.
6. A human reviews before it goes to the customer.

## Pitfalls
- No "compliant"/"certified" claims. Say "we operate controls aligned to X; report/certificate available under NDA" only if true.
- Do not paste other clients' answers.
- Confidential details (IP ranges, vendor names under NDA) need human approval.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
| Q# | Question | Answer | Basis (control / evidence IDs) | Confidence | Needs human? |
```
