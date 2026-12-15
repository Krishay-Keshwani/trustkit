---
name: grc-framework-ingest
description: "Use when adding a framework or mapping to the catalog"
version: 1.0.0
metadata:
  hermes:
    tags: [grc, catalog, framework, mapping, ingest]
    related_skills: [grc-program, grc-gap, grc-privacy, grc-ai-governance]
---

# Framework Ingest (catalog proposals)

Readiness support only; not an audit opinion. Evidence and status come from the `trust` CLI; the slug `<slug>` is the client folder name under `C:/Users/Krishay/compliance/clients/`.

## When to use
- A new framework, regulation, or client contract must be digitised and mapped to the common controls.
- An existing mapping is missing requirements or a framework needs verification against the official text.

## Commands
```
trust catalog list --digitised
trust catalog coverage <framework>
trust catalog validate                    # must exit 0 on the catalog AND on your proposal copy
trust status <slug> --json                # which controls a mapping would touch
```

## Workflow
1. Never write into `catalog/` directly. Produce a PROPOSAL folder: `C:/Users/Krishay/compliance/proposals/<framework-id>/` (or `<client>/commitments/` for client-specific contract frameworks, which load for that client only).
2. Framework file `<framework-id>.yaml` per `docs/CONTRACTS.md`: `id, name, version, source_url, license_note, category, jurisdiction, verified: false, requirements: {id: short title}`. Quote numeric-looking IDs (`"5.2"`). For licensed standards (ISO, PCI, ISA, CSA) use IDs plus PARAPHRASED titles only; never paste the standard's text.
3. Mapping fragment `<framework-id>--<area>.yaml`: `{framework, map: {CONTROL: [req ids]}}`; the file name must start with the framework id. Beside it write `<framework-id>--<area>.rationale.md` with one line per mapping: `CONTROL -> requirement | rationale | confidence (high/medium/low)`.
4. Only use control IDs that exist in `catalog/controls/*.yaml`; if no control fits, list it under "proposed new controls" instead of stretching a mapping.
5. Validate by copying the proposal into a scratch copy of the catalog (set `TRUST_CATALOG`) and running `trust catalog validate`; report errors.
6. A human reviews the rationale, spot-checks low-confidence lines against the official text, then moves files into `catalog/`. Only then may `verified: true` be set, by the human.

## Pitfalls
- Windows: `TRUST_CATALOG=C:/...` style paths for native tools.
- Never set `verified: true` yourself.
- Mapping for a client contract belongs in `<client>/commitments/`, never in the shared catalog (client isolation).
- Do not edit `catalog/controls/core.yaml` or existing mappings; propose fragments.
- Windows: native tools need `C:/Users/...` paths, never `/c/...` or `~`. Client folders live at `C:/Users/Krishay/compliance/clients/<slug>/`.
- Never hand-edit `evidence/`, `manifest.jsonl`, `status/` or `datasets/`; add evidence only with `trust evidence add`, `trust check run`, `trust dataset sync|import`.
- Readiness wording only: "readiness", "not an audit opinion". Never write "compliant" or "certified".
- Client isolation: state the client slug first; never open another client's folder or cite its facts.
- Credentials by NAME only (env var / profile name). Never echo values.
- Read-only toward client systems: recommend, never apply.

## Output template
```
# proposals/<framework-id>/<framework-id>--<area>.rationale.md
| Control | Requirement | Rationale | Confidence |
| IAM-01 | A.5.17 | MFA enforcement supports authentication info management | high |
Unmapped requirements: <ids>   Proposed new controls: <list>
```
