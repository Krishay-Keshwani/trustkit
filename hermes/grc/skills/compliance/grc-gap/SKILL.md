---
name: grc-gap
description: "Use when assessing gaps against one or more frameworks"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, gap-analysis, readiness, report]
    related_skills: [grc-program, grc-fixit, grc-evidence, grc-risk]
---

# Gap Assessment

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- The client wants to know what stands between them and audit-readiness for a framework.
- Before fieldwork, after a monitor alert, or at each readiness milestone.

## Commands
```
trust monitor <slug>
trust status <slug> --json
trust report <slug> --framework soc2-2017          # writes reports/<framework>-<ts>.md
trust soa <slug>                                    # ISO 27001 SoA
trust fixit <slug>                                  # remediation guide per failing automated spec
trust catalog coverage <framework>
```

## Workflow
1. State client slug and frameworks in scope; read `engagement.md` scope (Type I/II, period).
2. `trust monitor <slug>` to refresh; `trust status <slug> --json` is the source of truth.
3. Group non-pass controls by status: fail > error > stale > no-evidence. Note excluded controls and their reasons.
4. For each gap cite requirement ID(s) from `frameworks[fw].requirements[id].controls`, the control ID and the evidence IDs (`controls[ID].specs[spec].evidence`).
5. Rate High/Medium/Low (High = would likely be an auditor exception or a hard requirement, e.g. MFA, access removal).
6. For failing automated specs run `trust fixit <slug>`; for manual gaps, name the document or record needed and the owner role.
7. Generate the matrix with `trust report`; do not paste raw evidence into it.

## Pitfalls
- `unmapped` requirements are catalog work, not client gaps.
- `stale` means evidence exists but is older than its freshness window; ask for a refresh, do not claim a failure.
- Separate designed / operating / evidenced. No evidence = "not evidenced".
- Honest statuses: do not net off a fail against a pass in another zone; the worst zone wins.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
Gap register - <slug> - <frameworks> - <date>
| # | Requirement | Control | Status | Evidence IDs | Severity (reason) | Fix / owner role | Target date |
Not an audit opinion.
```
