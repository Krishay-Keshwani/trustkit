# Audit-facing capabilities

Everything here produces **readiness** material, not an audit opinion. Nothing in this stream changes a client system: access-review revocations are a list the client actions, regulator notifications are tracked, never sent.

All commands take a client slug and write inside `$TRUST_HOME/clients/<slug>/`. Evidence is added only through `EvidenceStore.add_bytes`. Pass the global `--no-git` before the command to skip the client-repo commit.

| Command | What it does | Writes |
|---|---|---|
| `trust soa <slug>` | ISO/IEC 27001:2022 Statement of Applicability | `reports/soa-<ts>.md` + `.csv`, evidence for `GOV-95.M1` |
| `trust period <slug> --from D --to D [--framework F]` | Type II period coverage | `reports/period-<fw>-<from>-<to>.md` + `.json` |
| `trust audit create\|list\|show\|pbc` and `trust audit request add\|provide\|close` | Audit engagements and PBC list | `audits/<id>.yaml`, `pbc/<id>-pbc-<date>.md/.csv` |
| `trust export <slug> --framework F [--audit ID] [--reidentify]` | Auditor zip | `reports/export-<fw>-<ts>.zip` |
| `trust incident add\|list\|due\|report\|update\|export` | Incident register + regulator clocks | `incidents/register.yaml`, dataset `incidents`, evidence for `INC-96.M1` |
| `trust access-review create\|decide\|complete\|list\|show` | Access review campaigns | `campaigns/<id>.yaml`, evidence for `IAM-02.M1` |
| `trust sample <slug> --dataset D --from --to --size N --seed S --spec SPEC` | Deterministic sample | evidence (`meta.sample=true`) for the given manual spec |

New controls (ID namespace 95-99, `catalog/controls/audit.yaml`, mapped by the `*--audit.yaml` fragments):

* `GOV-95` Statement of Applicability maintained: `GOV-95.M1`; ISO 27001 clause 6.1.3.
* `INC-96` Regulatory incident notifications made within mandated deadlines: `INC-96.M1`; SOC 2 CC7.4, CC7.5; ISO A.5.24, A.5.26.

## Statement of Applicability

One row per Annex A control (the 93 `A.*` requirements of `iso27001-2022`; the framework must be in `program.yaml`).

* **Applicable** is `Y` unless *every* control mapped to the Annex A control is excluded in `program.exclusions`; then `N` and the justification is the exclusion reason(s).
* **Justification**: `Implemented via <controls>` (non-excluded mapped controls); `Not yet assessed` when no control is mapped (applicable stays `Y`: an unmapped control is a gap, not an exclusion).
* **Implementation status** comes from `status.compute` (`pass`, `fail`, `stale`, `no-evidence`, `unmapped`, `excluded`, ...).

The CSV and the markdown are both registered as `GOV-95.M1` evidence (markdown last, so it is the latest entry).

## Type II period coverage

`trust period acme --from 2026-01-01 --to 2026-06-30 --framework soc2-2017`. Deterministic; exit code 0. The JSON has the same content as the markdown plus per-interval evidence IDs.

Automated specs (CLI checks per zone, SQL checks zone-agnostic):

* For each day, the most recent result *as of that day* (UTC date of `collected_at`, ties broken by manifest order) is looked up per zone. A day passes only if every applicable zone's latest result is `pass`.
* Coverage = passing days / days in the window. Freshness is *not* applied: a result stays current until a newer one arrives. Pair this with `trust status` for staleness.
* A **gap** is a run of consecutive non-pass days (latest result failed or errored, or no result yet) longer than 7 days; exactly 7 is not reported. Each gap lists `fail_days` and `no_data_days`.
* Specs with no configured system/dataset are `n/a`. Excluded controls are skipped.

Manual specs: the window is cut into the intervals the control frequency demands and each needs at least one evidence record (matching `meta.spec`, collected in the interval):

| Frequency | Intervals |
|---|---|
| quarterly | every calendar quarter touching the window |
| monthly | every calendar month touching the window |
| weekly / daily | every ISO week / every day |
| continuous | consecutive blocks of the spec's `freshness_days` |
| annual, event | one interval = the whole window |

Edge intervals are clipped to the window; evidence collected before the window does not count.

## Audits and PBC

`audits/<id>.yaml` (strict schema): `id, framework, type (soc2-type1|soc2-type2|iso-stage1|iso-stage2|iso-surveillance|other), period_start?, period_end?, firm, status (planning|fieldwork|reporting|closed), requests[]`. A `soc2-type2` audit requires a period. Each request: `id, text, controls[], due, status (open|provided|accepted|rejected), evidence_ids[], notes`, plus an optional `provided_at` set by `provide`.

```
trust audit create acme soc2-2026 --framework soc2-2017 --type soc2-type2 --firm "Example LLP" --period-start 2026-01-01 --period-end 2026-06-30
trust audit request add acme soc2-2026 --text "Q1 access review" --due 2026-07-15 --controls IAM-02   # id PBC-001
trust audit request provide acme soc2-2026 PBC-001 --evidence EV-000012,EV-000013   # ids must exist
trust audit request close acme soc2-2026 PBC-001 --accept        # or --reject --notes "..."
trust audit pbc acme soc2-2026                                   # pbc/soc2-2026-pbc-<date>.md/.csv
```

SLA column: `on track`, `due soon` (due within 3 days), `overdue by Nd` for open requests; `met` / `late by Nd` for provided ones (from `provided_at`); `rework needed` for rejected. Accepting needs linked evidence.

## Auditor export

`trust export acme --framework soc2-2017 [--audit soc2-2026]` writes `reports/export-<fw>-<ts>.zip` (deterministic bytes for a given time):

* `README.md`: client, framework, generated_at, evidence chain head, "readiness assessment, not an audit opinion", how to verify (chain recomputation snippet and per-file SHA-256 check).
* `matrix-<fw>.md` (`trustkit.reports.framework_matrix_md`) and `.csv`.
* `evidence/files/...`: the latest evidence of every in-scope, non-excluded spec (per zone for CLI checks), the dataset snapshots SQL checks depend on, and, with `--audit`, all evidence linked to its requests. `evidence-index.csv` lists id, spec/check, collected_at, sha256, path.
* `manifest.jsonl` (full chain), `verify.txt` (`EvidenceStore.verify` output), and with `--audit` the PBC list under `pbc/`.

**Privacy.** By default no email appears anywhere in the zip. Datasets already hold pseudonymous `person_id` values. Any email found in a text evidence file or in the manifest is masked and disclosed in `redactions.txt` (those bytes then differ from the recorded hash by design; a manifest with masked metadata will not recompute). `--reidentify` is for **local use only**: it prints a warning and adds `people-mapping.csv` (`person_id,email`, restricted to person_ids that occur in the exported files) from `trustkit.datasets.identities()`. Never send that zip to an external service.

## Incidents and regulator clocks

`incidents/register.yaml` (strict): `incidents: [{id, title, severity sev1-sev4, detected_at, contained_at?, resolved_at?, personal_data_breach, regulators: [{name, required, reported_at?}], customers_notified_at?, root_cause?, lessons?}]`. Timestamps are UTC (naive input is read as UTC). `regulators[].detailed_report_at` is an optional extra for `dpdp-board`.

| Regulator | Clock (from `detected_at`) |
|---|---|
| `cert-in` | report within **6 hours** |
| `dpdp-board` | intimation **without delay** (no fixed hours: shown as `asap` until `reported_at` is set) plus detailed report within **72 hours** (`detailed_report_at`), per DPDP Rules 2025 |
| `gdpr-sa` | **72 hours** |
| `sec` | 4 business days after a materiality determination, **approximated as 4 calendar days (96h) from detection**; stricter than the rule, and detection is not the same as materiality |
| `other` | no clock |

Only `required: true` regulators generate obligations. `program.regulators` auto-adds `cert-in` to every incident and `dpdp-board`/`gdpr-sa` to personal data breaches (`--no-auto-regulators` to skip); `sec` and `other` are never added automatically. Override on the command line: `--regulator cert-in:optional`, `--regulator sec@2026-11-03T09:00:00Z` (`NAME[:required|:optional][@reported_at]`).

* `trust incident due <slug>` lists open obligations (`overdue`, `asap`, `pending` with hours left); `--all` adds reports already made (`on-time` / `late`); `--fail-on-overdue` exits 1 when anything is overdue. `trust monitor` prints overdue/asap obligations through a monitor hook.
* `trust incident report <slug> <id> --regulator cert-in --at <ts> [--detailed]` records a notification; `trust incident update` records containment, resolution, customer notice, root cause and lessons.
* `trust incident export <slug>` writes the register as dataset `incidents` (source `register`; `detected_at`, `resolved_at`, `reported_to_regulator_at` = **CERT-In report time**, plus `contained_at`, `personal_data_breach`, `customers_notified_at`, `cert_in_required`, `cert_in_due_at`, `dpdp_board_reported_at`, `gdpr_sa_reported_at`, `sec_reported_at`) so SQL checks can use it, and writes the register with the evaluated clocks as `INC-96.M1` evidence. With zero incidents the dataset snapshot is skipped (an empty JSONL breaks DuckDB reads) and only the evidence is written. These dates are not legal advice: confirm obligations with counsel.

## Access review campaigns

```
trust access-review create acme --system okta --reviewer-role "Head of Engineering"   # AR-okta-<date>
trust access-review decide acme AR-okta-20261201 --item 2 --revoke --note "left the team"
trust access-review complete acme AR-okta-20261201 --by "Head of Engineering"
```

`campaigns/<id>.yaml` is built from the latest `accounts` snapshot rows of the system (deprovisioned accounts excluded; items numbered 1..N ordered by username). `complete` refuses while any item is undecided, writes `IAM-02.M1` evidence (decisions, revoke list, source snapshot evidence IDs) and prints the revoke list. **It never revokes anything**; the client actions the list in its own systems. A completed campaign is final. Portal code can call `trustkit.accessreview.create_campaign`, `decide`, `complete`, `load_campaign`, `list_campaigns`.

## Sampling

`trust sample acme --dataset changes --from 2026-01-01 --to 2026-06-30 --size 25 --seed 2026 --where author=dev1 --spec CHG-01.M1`

Population: latest snapshot of every source of the dataset, rows whose date field (`changes` merged_at, `people` start_date, `incidents` detected_at, `findings` opened_at; override with `--date-field`) falls in the inclusive window and match every `--where field=value` (case-insensitive). Sorted by canonical JSON, then `random.Random(seed).sample(range(N), k)` positions, reported in population order. The evidence records population count, sample, seed, method, Python version and a population SHA-256; its `meta` has `sample: true` and deliberately no `dataset` key (so it is not mistaken for a dataset snapshot). If the population is not larger than `--size`, everything is selected and the evidence says so; an empty population is recorded as such. `--spec` must be a manual spec.

## Tests

`uv run pytest -q tests/audit` (synthetic data only; uses the `trust_home` fixture).
