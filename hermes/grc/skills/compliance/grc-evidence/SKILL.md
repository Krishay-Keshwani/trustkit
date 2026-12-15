---
name: grc-evidence
description: "Use when collecting, adding or verifying compliance evidence"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, evidence, checks, datasets, integrity]
    related_skills: [grc-integrations, grc-gap, grc-auditor-pbc, grc-fixit]
---

# Evidence Collection & Verification

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- A control shows `no-evidence` or `stale` and needs fresh evidence.
- A client sends a document (policy, screenshot export, review record) to file against an evidence spec.
- You need to prove the evidence chain is intact before an audit.

## Commands
```
trust status <slug> --json                              # find specs needing evidence (spec IDs like IAM-01.M1)
trust check run <slug> [--only <check-id>]              # automated evidence (read-only CLI/SQL checks)
trust evidence add <slug> C:/path/to/file.pdf --spec POL-01.M1 --note "Approved 2026-03-01"
trust evidence verify <slug>                            # hash-chain integrity
trust dataset sync <slug>                               # pull connector datasets
trust dataset import <slug> people C:/path/hris.csv --map person="Employee ID" --map status="Status" --source hris
trust dataset list <slug>
trust connector list [--verified]
trust sample <slug> --control <ID> --size 25            # audit sample from a population
```

## Workflow
1. State client slug and the spec ID you are filing against (`<CONTROL>.M<n>` manual, `<CONTROL>.A<n>` automated).
2. Automated specs (`.A`): never add by hand; run `trust check run <slug> --only <check-id>`.
3. Manual specs (`.M`): confirm the file is relevant, dated, complete and secret-free; then `trust evidence add` with a `--note` that records source and date.
4. Datasets: prefer `trust dataset sync` (read-only connectors); for CSV use `trust dataset import` with `--map` and `--source`. Datasets are pseudonymised (`person_id`).
5. Run `trust evidence verify <slug>`; expect 0 problems. If INTEGRITY lines appear, stop and tell the user; do not repair files.
6. Re-run `trust status <slug> --json` and report the status change with evidence IDs.

## Pitfalls
- Never open raw evidence files or `datasets/_identities.jsonl` unless the task says so and the user approved.
- Text evidence is redacted on add; binary files are stored as-is, so check them for secrets/PII first.
- A `fail` evidence entry is evidence too; do not "re-run until green"; fix the cause (see `grc-fixit`) then re-run.
- `trust evidence add` refuses automated specs by design.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
Evidence filed: <evidence id> -> <spec id> (control <ID>, requirements <ids>)
Source: <system/doc>  Collected: <date>  Freshness window: <days>
Integrity: trust evidence verify -> <n> entries, 0 problems
Status before -> after: <status> -> <status>
```
