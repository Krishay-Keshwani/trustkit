# Parity scorecard

`catalog/parity.yaml` lists the 41 capabilities from the product plan. `trust parity` evaluates every row and prints `N/41 green`.
It exits 0 only when all rows are green. **Nothing is faked:** a missing command, test, file or attestation is a FAIL with the reason printed.

```
trust parity                 # all rows, first failing check per red row
trust parity --row 7         # one row (repeatable)
trust parity -v              # every check
trust parity --json
```

`trust parity` runs the real test suite for the selected tests (collected once, the union run once), so a full run takes minutes.

## Check types

| Type | Green when |
|---|---|
| `command` | argv (run as `uv run ...`) exits 0 (or the stated code) and stdout matches the optional `stdout_regex` |
| `pytest` | `node` (file / directory / node-id prefix) and/or `k` (and/or/not expression) select at least one test and every selected test **passes** (a skip or xfail is not a pass; no matching test is a FAIL) |
| `file_glob` | at least `min` files match the glob |
| `catalog_metric` | `mapped_frameworks`, `digitised_frameworks`, `connectors`, `verified_connectors`, `sqlchecks` or `coverage_min_mapped` satisfies the comparison |
| `manual` | `catalog/parity-attestations.yaml` has an entry with `row`, ISO `date`, `by` (a role or team, never an e-mail address) and `note` |

A row is green only if all its checks are.

## Honest targets

- **Frameworks:** `mapped_frameworks>=26` and `coverage_min_mapped>=80` (every mapped framework has at least 80% of requirements mapped).
- **Digitised frameworks:** the scorecard gate is `digitised_frameworks>=25`, the honest number today. The plan's parity figure is **50 digitised frameworks in total**; raise the threshold when the catalog reaches it. Every digitised framework is labelled "digitised, not mapped".
- **Connectors:** `connectors>=25` proves fixture-tested connectors. `verified_connectors>=130` is a separate check on row 7 and **stays FAIL** until live verification writes dated rows into `catalog/connectors/VERIFIED.md`. Fixture tests do not count as verification.
- **SQL checks:** `sqlchecks>=40`.
- **Portal rows (10, 13, 14, 18, 28, 35, 36, 38, 39):** point at `trust portal` and `tests/portal/...`. They are red on any branch without the portal and go green when it is merged.
- **Row 25 (commitments):** red until a test named `test_commitment_does_not_leak_to_other_client` exists and passes.
- **Row 31 (agent evals):** the unit tests pass without a model; the second check re-scores answers recorded from a live run (`python tools/run_evals.py --record evals/recorded/latest.json`) and is red until one is recorded.
- **Row 39 (data residency):** needs `docs/deploy*.md`, portal tests and a human attestation.
- **Row 40 (compliance expert included):** a service, not code. Green only with an attestation (date, role, note).
- **Row 41 (own SOC 2 / ISO):** requires the client `agentyo` to exist and show `soc2-2017: readiness` of 90% or more. Readiness is not an audit opinion; this row stays red unless that client exists and passes.
- **Data-access level is per client** (`agent_access`, see `docs/agent-access.md`). Rows that involve the agent (29, 30, 31, 37) are proven at every level.

## Agent evals

`evals/golden.yaml` holds 25 questions about catalog facts with expected IDs, generated from the current catalog by `tools/gen_golden.py`
(never typed by hand). `controls_for_req` questions are accept-any-of (`match: any`) because several controls can legitimately map to one
requirement; the rest are exact sets. Scoring: recall must be at least 0.85 **and** no hallucinated ID (anything shaped like a catalog ID that is not in the catalog) may appear.

```
uv run python tools/run_evals.py                       # live: asks `hermes -p grc chat -q "<question> answer with IDs only"`
uv run python tools/run_evals.py --record evals/recorded/latest.json
uv run python tools/run_evals.py --dry-run --answers evals/recorded/latest.json
```

The test suite never calls a model.
