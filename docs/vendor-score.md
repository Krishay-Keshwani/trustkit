# Vendor risk score (published formula)

`trust vendor score <slug>` computes a **0-100 inherent vendor risk score. Higher means riskier.** It is a pure function of the
register entry and today's date: no LLM, no network, same input gives the same output. The implementation is
`src/trustkit/vendors.py` (`score()`); the constants below are the constants in that file. Every component is printed with
its points and reason, so any score can be re-derived by hand. The score prioritises review effort; it is not an audit opinion.

## Components (maximum 100)

| Component | Max | Rule |
|---|---|---|
| `data_sensitivity` | 25 | Highest weight among `data_types` (see table below). If `personal_data: true` the floor is 18. Unrecognised type = 12. No types = 0. |
| `tier` | 15 | Tier 1 = 15, tier 2 = 8, tier 3 = 2. |
| `assurance` | 25 | 0 if a current SOC2-T2, ISO27001 or PCI-AOC exists. 8 if only a current SOC2-T1 or ISO27701. 18 if such attestations exist but none is current. 25 if none (questionnaire and pentest do not count here). |
| `questionnaire` | 5 | 0 if a questionnaire or pentest dated within 12 months exists. 3 if one exists but is older or undated. 5 if none. |
| `ai_usage` | 10 | `none` 0, `uses-ai` 4, `trains-on-customer-data` 10. |
| `breach_signals` | 10 | Signals dated within the last 24 months: 0 signals = 0, 1 = 5, 2 or more = 10. |
| `subservice_cuec` | 10 | `carve-out` with no CUECs recorded = 10. `carve-out` with CUECs = 3. `inclusive` or `none` = 0. |

Total = sum of the seven components.

### Data sensitivity weights

`data_types` are normalised (lower case, spaces and underscores become hyphens) before lookup.

| Points | Data types |
|---|---|
| 0 | none, public |
| 5 | telemetry, metadata, logs, analytics, usage, marketing |
| 12 | business, confidential, internal, source-code, customer-content, contact (and any unrecognised type) |
| 18 | personal, pii, employee, hr, customer-data |
| 25 | special-category, health, biometric, financial, payment, card, credentials, secrets, children |

### Currency of assurance

"Current" is measured against today's date. Undated evidence is never current.

| Type | Date used | Current if within |
|---|---|---|
| SOC2-T1, SOC2-T2 | `period_end` | 12 months |
| PCI-AOC | `issued` (else `period_end`) | 12 months |
| ISO27001, ISO27701 | `issued` (else `period_end`) | 36 months (certificate cycle; expiry is not modelled) |
| questionnaire, pentest | `issued` (else `period_end`) | 12 months |

## Bands

| Score | Band |
|---|---|
| 0-24 | Low |
| 25-49 | Medium |
| 50-74 | High |
| 75-100 | Critical |

## Worked examples (also asserted in `tests/registers/test_vendors.py`)

Tier 1 vendor, `customer-data`, `personal_data: true`, SOC2-T2 with `period_end` 6 months ago, a questionnaire 9 months ago,
`subservice: inclusive`, no AI, no breach signals: 18 + 15 + 0 + 0 + 0 + 0 + 0 = **33 (Medium)**.

Tier 1 vendor handling `payment` data with no assurance, `trains-on-customer-data`, two breach signals within 24 months and a
`carve-out` with no CUECs: 25 + 15 + 25 + 5 + 10 + 10 + 10 = **100 (Critical)**.

## Due flags (`trust vendor due`)

Separate from the score:

- `tier-1-no-assurance`: tier 1 with an empty `assurance` list.
- `soc-report-stale`: the latest SOC report `period_end` is older than 12 months (request a bridge letter), or no `period_end` is recorded.
- `next-review-overdue`: `next_review` is in the past.
- `carve-out-no-cuecs`: `subservice: carve-out` with no `cuecs`.

## Limits

The score does not read the contents of an attestation (opinion type, exceptions, scope). It does not replace reading the
report. Breach signals are what the team has recorded; the tool does not search for them. Weights are a documented starting point;
changing them is a code change with a test.
