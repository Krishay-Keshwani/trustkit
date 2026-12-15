---
name: grc-auditor-pbc
description: "Use when preparing for or answering an auditor"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, audit, pbc, auditor, fieldwork]
    related_skills: [grc-evidence, grc-gap, grc-questionnaire, grc-program]
---

# Auditor Preparation & PBC

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- The client's independently chosen auditor/certification body issues a PBC list or requests.
- Readiness walkthrough before fieldwork; sampling for Type II.
- Exporting an auditor-facing evidence pack.

## Commands
```
trust audit create <slug> --name "SOC 2 Type II 2026" --framework soc2-2017 --period 2026-01-01..2026-12-31
trust audit list <slug>
trust audit request <slug> <audit-id> --item "Sample of access reviews" --control IAM-02
trust audit pbc <slug> <audit-id>                    # PBC list with status and evidence IDs
trust export <slug> --framework soc2-2017            # pseudonymised pack
trust sample <slug> --control CHG-01 --size 25
trust evidence verify <slug>
```
`trust export ... --reidentify` needs explicit user approval for each use.

## Workflow
1. State client slug and audit ID. The auditor is chosen by the client; never suggest one.
2. `trust monitor <slug>`, `trust evidence verify <slug>` (0 problems) before sharing anything.
3. Map every PBC line to a control/spec: `trust audit request`, then `trust audit pbc`; lines with no evidence become tasks.
4. Samples: use `trust sample` with the population and record the selection method; the auditor makes the final selection.
5. Export with `trust export` (pseudonymised). Do not re-identify unless the user approved; record that approval.
6. Never answer an auditor with an opinion ("we are compliant"); provide evidence IDs and dates.

## Pitfalls
- Do not attach raw evidence by hand; use the export.
- Auditor requests can include personal data; supply the minimum.
- Evidence freshness: stale items must be refreshed before fieldwork, not explained away.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
PBC tracker - <slug> - <audit id> - <date>
| # | Request | Control/spec | Evidence IDs | Status | Owner role | Due |
```
