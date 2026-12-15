---
name: grc-integrations
description: "Use when connecting a client system or running discovery"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, integrations, connectors, datasets, discovery, hris]
    related_skills: [grc-evidence, grc-program, grc-vendor-review, grc-ai-governance]
---

# Integrations, Connectors & Discovery

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- A client needs HRIS, IdP, MDM, ticketing, code, cloud or LMS data feeding datasets.
- Adding systems to program.yaml for automated checks.
- Endpoint or SaaS/AI discovery.

## Commands
```
trust connector list [--verified]                    # catalog connectors (verified = tested against the vendor API)
trust dataset sync <slug>                            # run configured connectors (read-only HTTP)
trust dataset import <slug> accounts C:/path/accounts.csv --map person="Email" --map system="App" --source idp-export
trust dataset list <slug>
trust endpoint ingest <slug> C:/path/endpoint-report.json    # osquery/MDM-style device report
trust discover <slug>                                # shadow-IT / AI app discovery from datasets
trust assets <slug>                                  # asset inventory
trust check run <slug>
trust monitor <slug>
```

## Workflow
1. State client slug and the system. Pick a connector with `trust connector list` (prefer `--verified`).
2. Ask the client to create a READ-ONLY credential and export it to an env var; record only the env var NAME in `program.yaml` (`integrations.<id>.secret_env`) plus non-secret `settings`.
3. `trust dataset sync <slug>`; check `trust dataset list` for record counts (counts, not contents).
4. No connector? Ask for a CSV export and use `trust dataset import ... --map field="CSV Column" --source <name>`.
5. Datasets pseudonymise emails into `person_id`; joins use `person_id`.
6. Run `trust check run <slug>` and `trust monitor <slug>`; report new statuses.

## Pitfalls
- Never put a token in program.yaml, a URL, a log or chat.
- Connectors are GET (or GraphQL query) only; a request that would modify the client's system is refused. Don't work around it.
- Edit only `program.yaml` (names/settings); datasets are written by trust.
- Windows: CSV paths as `C:/...`.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
Integration: <connector id> for <slug>   Secret env var NAME: <NAME>
Datasets: <name: records, date>   Gaps: <fields missing>   Next sync: monitor (daily 06:00 IST)
```
