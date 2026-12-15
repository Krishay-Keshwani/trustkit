---
name: grc-policy
description: "Use when drafting, approving or tracking policies"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, policy, documentation, approval]
    related_skills: [grc-program, grc-evidence, grc-gap, grc-privacy]
---

# Policy Drafting & Lifecycle

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- A control needs a policy (POL-* evidence) and none exists or it is out of date.
- Policies are due for annual review or approval.
- A client's own template must be aligned to the framework requirements.

## Commands
```
trust policy init <slug> information-security      # create a draft from the template in policies/
trust policy list <slug>                           # status, owner, version, next review
trust policy approve <slug> information-security --approver "<role>"
trust policy due <slug>                            # policies due or overdue for review
trust evidence add <slug> C:/Users/Krishay/compliance/clients/<slug>/policies/<file>.md --spec POL-01.M1
trust status <slug> --json
```

## Workflow
1. State client slug and the policy file you will write (`policies/<name>.md`).
2. `trust policy list <slug>`; do not duplicate an existing policy; update with a new version.
3. Draft from `trust policy init`, then tailor to the client's actual practice (read `engagement.md`; ask when practice is unknown). A policy that promises what the client does not do is a gap.
4. Map the policy to requirement IDs via `trust status --json` (controls with POL specs); cite them in the document header.
5. Approval is a human decision: put the draft in front of the named approver; only after they confirm run `trust policy approve`.
6. File the approved version as evidence with `trust evidence add`, then `trust policy due <slug>` to schedule the next review.

## Pitfalls
- Never mark a policy approved on the approver's behalf.
- Never copy another client's policy text; use catalog/generic templates only.
- Avoid absolute claims ("all", "never") unless the client can evidence them.
- Windows: pass `C:/` paths to `trust evidence add`.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
# <Policy name>   Client: <slug>   Version: <n>   Owner: <role>   Approved by: <role/date or PENDING>
Requirements addressed: <framework req IDs> via control <ID>
Purpose / Scope / Roles / Policy statements / Exceptions / Review cycle / Change log
```
