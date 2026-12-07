# trustkit contracts (read before changing anything)

The repo is `C:/Users/Krishay/compliance/platform`. Python package `trustkit` lives in `src/trustkit`, with tests in `tests/`, catalog data in `catalog/` and templates in `templates/`. Run the suite with `uv run pytest -q`, which must stay green. Validate the catalog with `uv run trust catalog validate`, which must report 0 errors.

## Non-negotiable rules
1. **Read-only toward client systems.** Every outbound command goes through `trustkit.readonly.assert_read_only`, and every HTTP request through `assert_http_read_only`, *before* it executes. The platform never changes client systems. Remediation is generated text the client applies.
2. **Readiness, never compliance.** Never write "compliant" or "certified" in output. Use "readiness" and "not an audit opinion".
3. **Deterministic status.** No LLM in status computation (`trustkit.status.compute`).
4. **Evidence is immutable.** Only ever add evidence through `EvidenceStore.add_bytes(data, name=..., meta=..., now=...)`. Never edit or delete files under `evidence/`. Redact before storing (`trustkit.redact.redact`).
5. **Secrets.** Refer to them by env-var NAME only. Never put secrets in YAML, tests, fixtures, logs or URLs. Tokens go in headers.
6. **Client isolation.** Each client lives in `$TRUST_HOME/clients/<slug>/` as its own git repo. Never read one client's data while working on another. Tests use `tmp_path` and `monkeypatch.setenv("TRUST_HOME", ...)` (fixture `trust_home`).
7. **No real customer data in tests or fixtures.** Use synthetic names such as `alice@example.com`.
8. **Logging.** Log status codes, IDs and sizes only. Never log emails, tokens, cookies, auth headers or request/response bodies.
9. **Dependencies.** Only well-known packages, added in `pyproject.toml` and pinned through `uv.lock` (run `uv add <pkg>`).
10. **Windows.** Pass native tools `C:/...` paths. Client repos keep `.gitattributes` = `* -text`.

## Adding a CLI command
Create `src/trustkit/commands/<area>.py` with `register(sub)`. Discovery is automatic, so **don't edit `cli.py`**. Use `_util.subparsers(sub, "<noun>")` to add verbs under a shared noun, and `_util.ctx(slug)` to get `Ctx(slug, dir, program, catalog, store)`. Handlers are `func(args) -> int`. After writing to a client repo, call `_util.commit(args, slug, msg)`. Errors are signalled by raising `ValueError`, `FileNotFoundError` or `FileExistsError`; `main` turns these into exit code 2.

To act on monitor results, append a hook to `trustkit.commands.core.MONITOR_HOOKS`: `hook(ctx, old_status, new_status, change_lines) -> list[str]`. Register it at import time of your command module.

## Catalog layout (`catalog/`)
| Dir | Model (`trustkit.models`) | Notes |
|---|---|---|
| `frameworks/*.yaml` | `Framework` | `requirements: {id: short title}`. **Quote numeric-looking IDs** (`"5.2"`). Licensed standards (ISO, PCI, ISA, CSA) get IDs plus *paraphrased* titles only. `verified: false` until checked against the official text |
| `mappings/<framework>.yaml` | `Mapping` | `{framework, map: {CONTROL: [req ids]}}`. A framework with no mapping file counts as **digitised**, not mapped |
| `controls/*.yaml` | `Control` | Common control set, IDs like `IAM-01`. Evidence spec IDs `<CTRL>.A<n>` (automated) or `<CTRL>.M<n>` (manual). **Quote any description containing commas** |
| `checks/*.yaml` | `Check` | CLI checks (aws, gcp, github, azure), JMESPath assertion |
| `sqlchecks/*.yaml` | `SqlCheck` | DuckDB SELECT over dataset tables; returns exception rows; `expect: no_rows` |
| `connectors/*.yaml` | `ConnectorSpec` | Declarative HTTP connectors producing normalised datasets |
| `remediations/<check-id>.md` | markdown | Fix guidance for each automated check: console steps, CLI, Terraform. Never executed |

## Normalised datasets
Datasets are stored at `<client>/datasets/<dataset>/<source>/<YYYY-MM-DD>.jsonl`, one JSON object per line, and each snapshot is registered as evidence with `meta.dataset`.

When `program.pseudonymize` is true (the default), any `email` field is replaced by `person_id` (16 hex chars, HMAC-SHA256 with the client salt). Joins must therefore use `person_id`.

| Dataset | Fields (all optional except the first) |
|---|---|
| `people` | person_id, status (`active`/`terminated`/`leave`), start_date, end_date, department, manager_id, employment_type, location, source |
| `accounts` | system, person_id, username, status (`active`/`suspended`/`deprovisioned`), is_admin (bool), mfa (bool), last_login (ISO), source |
| `devices` | device_id, person_id, os (`windows`/`macos`/`linux`), os_version, encrypted, screen_lock, antimalware, firewall, auto_update (bools), last_seen (ISO), source |
| `repos` | system, repo, default_branch, protected (bool), required_reviews (int), visibility, source |
| `changes` | system, repo, change_id, author, approvers (list of str), approvals (int), merged_at (ISO), ticket_ref, source |
| `findings` | finding_id, source, severity (`critical`/`high`/`medium`/`low`), title, asset, status (`open`/`closed`), opened_at, closed_at |
| `incidents` | incident_id, severity, title, status, detected_at, resolved_at, reported_to_regulator_at, source |
| `apps` | app, vendor, users (int), category, is_ai (bool), first_seen, source (SaaS/AI discovery) |
| `training` | person_id, module, completed_at, score (0–100), source |
| `bgv` | person_id, provider, completed_at, result (`clear`/`consider`/`pending`), source |
| `vendors_discovered` | vendor, app, evidence (e.g. `oauth-grant`, `sso-app`, `expense`), users (int), first_seen, source |

CSV import: `trust dataset import <slug> <dataset> <file> --map field="CSV Column" ... --source <name>`.

## Evidence `meta` keys in use
`source`, `spec` (manual), `check` and `result` (automated: `pass`/`fail`/`error`), `zone`, `dataset` and `records` (dataset snapshots), `method`, `note`. New modules may add keys but must not change the meaning of existing ones.

## Status values
`pass`, `fail`, `error`, `stale`, `no-evidence`, `n/a`, `excluded`, `unmapped`. Precedence is fail > error > stale > no-evidence > pass.
