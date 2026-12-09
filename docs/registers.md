# Program registers

Readiness tooling for the registers an auditor asks for: policies, risks, vendors, privacy (RoPA, DPIA, DSAR) and assets.
Output is readiness evidence, not an audit opinion. All commands take the client `<slug>`; global `--no-git` skips the client-repo commit.
Registers are YAML files in the client repo, validated with strict schemas (unknown keys are rejected). Owners and approvers are
**roles**, never emails; a register containing an email address is refused. Evidence is only ever added through
`EvidenceStore.add_bytes` after redaction.

| Register | File | Controls / evidence | Commands |
|---|---|---|---|
| Policies | `policies/*.md` | POL-01.M1 (approved policy), POL-01.M2 (acknowledgements), plus each policy's `evidence_for` | `trust policy init|list|approve|due|ack` |
| Risks | `risks/register.yaml` | RSK-01.M1 | `trust risk init|validate|list|report` |
| Vendors | `vendors/register.yaml` | VEN-01.M1 | `trust vendor init|list|due|score|review` |
| Privacy | `privacy/ropa.yaml`, `privacy/dpia/<id>.md`, `privacy/dsar.yaml` | PRV-90.M1, PRV-91.M1, PRV-92.M1 | `trust privacy ropa|dpia|dsar` |
| Assets | latest dataset snapshots + `assets/manual.yaml` | AST-93.M1 | `trust assets` |

New controls (id namespace 90-94, `catalog/controls/registers.yaml`): PRV-90 RoPA maintained (SOC 2 P1.1, P4.1, P4.2; ISO A.5.34),
PRV-91 DPIA for high-risk processing (P3.1, P4.1; A.5.34), PRV-92 data subject requests within statutory deadlines (P5.1, P5.2, P8.1;
A.5.34), AST-93 asset inventory (CC6.1; A.5.9). Mappings live in the fragments `catalog/mappings/*--registers.yaml`.

The status engine checks that evidence exists and is fresh; it does not read its content. For that reason the commands refuse to
register evidence when the register is invalid (risk report, RoPA, DSAR) or when an open request is overdue (DSAR).

## Policies

Templates live in `templates/policies/*.md` with front matter `id, title, version, owner_role, review_cycle_months, evidence_for, approved_at, approved_by`.

- `trust policy init <slug>` copies templates into `<client>/policies/`, replacing `{{COMPANY}}` with the program name. Existing files are never overwritten.
- `trust policy list <slug>` shows version and approval state.
- `trust policy approve <slug> <policy-id> --by <role>` sets `approved_at` and `approved_by`, bumps `0.x` to `1.0`, and registers the policy file as manual evidence for each spec in `evidence_for` (unknown specs are skipped with a warning).
- `trust policy due <slug>` lists unapproved policies and those past `approved_at + review_cycle_months`.
- `trust policy ack <slug> <policy-id> --person <person_id> ...` and the Python function `trustkit.policies.record_acknowledgements(ctx, policy_id, person_ids, now)` append to `policies/acknowledgements.jsonl` and register the cumulative, de-duplicated log as POL-01.M2. Only the pseudonymous `person_id` is accepted (emails are rejected). The policy must be approved. This is the hook for the portal.
- `trustkit.policies.record_acknowledgement_rows(ctx, policy_id, rows, now)` takes rows of `{person_id, version, acknowledged_at}` and keeps each acknowledgement's real version and time. An acknowledgement of a version older than the current one is kept as-is (it was approved when acknowledged); a newer-than-current version or a future timestamp is refused. The portal uses this, so acknowledgements of superseded versions reach the client log. The POL-01.M2 evidence note counts how many are for superseded versions.

## Risks

`risks/register.yaml`: `risks: [{id, title, asset, threat, vulnerability?, likelihood 1-5, impact 1-5, treatment mitigate|accept|transfer|avoid, controls: [ids], residual_likelihood, residual_impact, owner_role, accepted_by?, review_date, status open|closed}]`.

- `trust risk init <slug>` writes a starter register of 10 common SaaS risks (never overwrites).
- `trust risk validate <slug>`: linked controls exist in the catalog; residual likelihood and impact are each <= inherent; `accept` needs `accepted_by`; `review_date` of an open risk is not in the past; ids unique. Warning: `mitigate` with no controls.
- `trust risk report <slug>` writes `reports/risk-register-<ts>.md` with inherent and residual 5x5 heat maps and registers it as RSK-01.M1. A risk is flagged **treatment ineffective** when a linked control's current status (`trustkit.status.compute`) is fail, error, stale or no-evidence. Levels: 1-4 Low, 5-9 Medium, 10-15 High, 16-25 Critical.

## Vendors

`vendors/register.yaml`: `vendors: [{name, service, data_types, personal_data, tier 1|2|3, subservice carve-out|inclusive|none, assurance: [{type, period_end?, issued?, file?}], cuecs, ai_usage none|uses-ai|trains-on-customer-data, breach_signals: [{date, summary, source_url}], next_review, owner_role}]`.

- `trust vendor due`: tier-1 without assurance; SOC report `period_end` older than 12 months (needs a bridge letter); overdue `next_review`; carve-out without CUECs.
- `trust vendor score`: 0-100, higher is riskier, seven components all printed. Formula, weights and worked examples: [vendor-score.md](vendor-score.md).
- `trust vendor review <slug> [--evidence]` writes `reports/vendor-review-<ts>.md` (register, scores, due items); with `--evidence` it registers it as VEN-01.M1.

## Privacy

- `privacy/ropa.yaml`: `reviewed_at?`, `activities: [{id, activity, purpose, lawful_basis, data_categories, data_subjects, recipients, transfers, retention, security_measures, dpia_required}]`. `lawful_basis` is a GDPR art. 6 basis (`consent, contract, legal-obligation, vital-interests, public-task, legitimate-interests`) or `dpdp-consent` / `dpdp-legitimate-use`. `trust privacy ropa <slug> [--init] [--evidence]` validates (duplicates are errors; a required DPIA that is missing, high-risk categories without `dpia_required`, and a stale `reviewed_at` are warnings); `--evidence` registers PRV-90.M1.
- DPIA: `trust privacy dpia new <slug> <id>` (id is a RoPA activity id) creates `privacy/dpia/<id>.md` from `templates/privacy/dpia.md` (GDPR art. 35(7) structure; also usable for a DPDP Significant Data Fiduciary). `dpia approve <slug> <id> --by <role>` refuses while `TODO:` placeholders remain, then sets status approved and registers PRV-91.M1. `dpia list` shows approved, draft and required-but-missing.
- DSAR: `privacy/dsar.yaml` `requests: [{id, received_at, type access|correction|erasure|portability|grievance|nomination, jurisdiction gdpr|dpdp|ccpa, due_days?, closed_at?}]`. There is deliberately no field for requester identity. Default periods: GDPR 30 days (extendable to a 90-day ceiling), CCPA 45 days (ceiling 90), DPDP 90 days (the grievance-redressal ceiling in DPDP Rules 2025, rule 14(3)). **Verify the periods against current law and your published policy**; override per request with `due_days`. `dsar add|close|list|due`; `list --evidence` registers PRV-92.M1 unless an open request is overdue. Requests closed after the deadline are shown as LATE in the evidence, not hidden.

## Commitments

Security and privacy promises from customer contracts, DPAs, SLAs, order forms, RFPs and certifications, each mapped to the controls that keep it. Register: `<client>/commitments/register.yaml` (per client, never shared). Counterparties are organisations; owners are roles; emails are rejected.

- `trust commitments init <slug>` writes a one-entry template (status `draft`).
- `trust commitments validate <slug>`: errors for unknown controls and duplicate ids; warnings for active commitments with no mapped controls or a passed renewal date.
- `trust commitments list <slug> [--control IAM-01]`: all commitments, or the active ones that depend on one control ("which customers does this failing control affect?").
- `trust commitments report <slug>`: table with state per commitment (`on track`, `AT RISK`, `unmapped`) and an at-risk section naming the failing controls; registered as CMP-10.M1. Refused while the register has errors.
- `trust monitor` prints `COMMITMENT COM-xxx (...) at risk: <control> now <status>` only in the run where a mapped control goes from good to bad (silent on the first run and when nothing changed).
- MCP: `list_commitments` (pseudonymised and full data-access levels only).

## Assets

`trust assets <slug>` reads the latest snapshot per source of `devices`, `repos`, `apps` and `accounts` (accounts are summarised per system; no usernames) plus optional `assets/manual.yaml` (`assets: [{id, name, type, owner_role, classification?, location?, notes?}]`), writes `reports/assets-<ts>.md`, and registers AST-93.M1. It errors if there is no source at all.
