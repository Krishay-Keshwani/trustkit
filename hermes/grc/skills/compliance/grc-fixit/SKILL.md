---
name: grc-fixit
description: "Use when explaining how to fix a failing check"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, remediation, fixit, checks, terraform]
    related_skills: [grc-gap, grc-evidence, grc-integrations, grc-risk]
---

# Remediation Guidance (fixit)

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- A check fails or errors and the client needs concrete steps.
- You want a ticket-ready fix with a verify command.

## Commands
```
trust status <slug> --json
trust fixit <slug>                                   # for each failing automated spec: remediation path + summary
trust check run <slug> --only <check-id>             # verify after the CLIENT has applied the fix
```
Remediation guides: `catalog/remediations/<check-id>.md` (console steps, CLI, Terraform, verify).

## Workflow
1. State client slug. Run `trust fixit <slug>`; it prints the guide path per failing spec and executes nothing.
2. Read the guide in `catalog/remediations/<check-id>.md`; adapt names to the client's resources (read `program.yaml`).
3. Present: why it matters (requirement IDs), console steps, the read-only verify command, then the change command clearly labelled "run this yourself" (the client or their admin applies it).
4. Offer a task for the owner role (`trust task`).
5. After the client confirms, run `trust check run <slug> --only <check-id>` and report the new status and evidence ID.

## Pitfalls
- NEVER run the change command yourself, even if credentials seem to allow it; if they do, tell the user the credential is not read-only.
- Do not mark the control fixed before the check passes.
- Terraform snippets are examples; they need review against the client's state.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
Fix: <check id> (control <ID>; requirements <ids>)  Status: fail  Evidence: <id>
Why: <one line>   Owner role: <role>   Effort: <S/M/L>
Steps: 1..n   Verify: trust check run <slug> --only <check-id>
Run-this-yourself command: <cmd>   (not executed by the analyst)
```
