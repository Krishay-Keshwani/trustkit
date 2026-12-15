---
name: grc-program
description: "Use when starting a client or reviewing overall readiness"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, program, onboarding, readiness, status]
    related_skills: [grc-evidence, grc-gap, grc-integrations, grc-framework-ingest]
---

# GRC Program Setup & Readiness Review

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- A new client engagement starts (create folder, board, program.yaml).
- You need the current readiness picture across frameworks for a client.
- A framework, period or system scope changes.
- You need SOC 2 criteria IDs: see `references/tsc-criteria.md` (never invent criterion IDs).

## Commands
```
trust client init <slug> --name "<Client Name>" --frameworks soc2-2017,iso27001-2022 --board
trust catalog list [--mapped|--digitised]
trust catalog coverage <framework>
trust catalog validate
trust status <slug> --json          # work from this, not from raw evidence
trust status <slug>                 # human summary
trust report <slug> --framework <framework>
trust soa <slug>                    # ISO 27001 Statement of Applicability draft
trust period <slug> --from 2026-01-01 --to 2026-12-31   # audit period (Type II)
trust monitor <slug>                # sync + checks + prints ONLY changes
trust parity <slug>                 # compare repo state against the portal/expected layout
```

## Workflow
1. State the client slug and the folder: `C:/Users/Krishay/compliance/clients/<slug>/`.
2. New client: run `trust client init ... --board`; then fill `engagement.md` (scope, auditor chosen by client, key dates) and `program.yaml` (systems with credential NAMES, exclusions with real reasons).
3. Check scope: `trust catalog list --mapped`; a framework without a mapping file is only *digitised*, so say readiness cannot be computed for it.
4. Baseline: `trust monitor <slug>` then `trust status <slug> --json`. Summarise per framework: readiness %, counts per status, top failing controls with control and requirement IDs.
5. Set the period with `trust period` for Type II / surveillance audits and record it in engagement.md.
6. Hand off: gaps to `grc-gap`, evidence to `grc-evidence`, integrations to `grc-integrations`.

## Pitfalls
- A framework showing "unmapped" requirements is a catalog gap, not a client failure; propose mappings via `grc-framework-ingest`.
- Exclusions need a justification of 10+ characters (ISO SoA relies on it); never exclude a control just to raise readiness.
- Readiness % is not an opinion on conformity; always add "not an audit opinion".
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
Client: <slug>   Frameworks: <list>   Prepared: <date>   Evidence head: <id>
| Framework | Readiness | pass | fail | stale | no-evidence | unmapped |
Top gaps (control | requirement | status | evidence IDs | severity)
Open items / decisions needed from client
Readiness assessment only - not an audit opinion.
```
