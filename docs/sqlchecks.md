# SQL checks

45 cross-system checks in `catalog/sqlchecks/*.yaml` (model `SqlCheck`). Each is a portable DuckDB `SELECT`/`WITH` over the latest snapshot
of the datasets it `requires` (all sources of a dataset are unioned with `union_by_name`); the returned rows are the **exceptions**, and the
check passes when there are none. Run with `trust check run <client>`. Every check has a `pass` and a `fail` fixture under
`tests/sqlchecks/fixtures/<id>/` exercised by `tests/sqlchecks/test_pack.py`.

## Conventions
* **null = unknown, not a failure.** Boolean checks use `col = false` (not `col is not true`), so a connector that cannot see MFA, encryption
  or branch protection does not generate noise. The gap is reported separately by `sql.accounts.mfa_unknown_system` and
  `sql.repos.protection_unknown`.
* **Required columns.** Datasets must carry every contract column the query touches (connectors always emit the full contract with nulls;
  CSV imports must map them or the query reports a missing-column error). Columns used: see each query.
* **Dates.** `read_json` types ISO strings as `DATE`/`TIMESTAMP`/`TIMESTAMPTZ` depending on the data, and a `TIMESTAMPTZ` is neither
  fetchable without `tzdata` nor independent of the machine's time zone. The pack therefore normalises every date through one expression
  (`timezone('UTC', try_cast(<text> as timestamptz))`, with naive values and plain dates read as UTC) and casts date columns in the
  result to text. UTC offsets in the source are honoured; `YYYY-MM-DD` means 00:00 UTC. Do the same in new checks.
* **Params table** (`select value from params where key = ...`): `now`, `sla_<severity>` (from `program.sla`), `regulators`,
  `regulator_<id>`. `sql.incidents.cert_in_6h` returns nothing unless `regulator_cert-in` exists (program `regulators: [cert-in]`);
  `sql.vuln.sla_breach` ignores severities without an SLA param.
* **Joins use `person_id`** (pseudonymised). Rows never contain emails.
* **MFA merge.** `sql.accounts.*mfa*` and `admins_over_threshold` first merge rows per `(system, person_id|username)`: this lets the Entra
  users connector (status, last login) and `microsoft-entra-mfa` (MFA, admin) describe the same account. Status-less rows count as active.

## Interpretation notes
* `sql.people.active_without_account_owner`: an **active account with no `person_id`** (cannot be attributed to a person). GitHub/GitLab/
  Bitbucket accounts often fail this until an identity map exists.
* `sql.change.self_approved`: all approvers are the author. `merged_without_review`: `approvals = 0`, or no approvers when `approvals` is null;
  changes whose approvals are unknown (null) are not flagged.
* `sql.devices.os_end_of_life` is a dated table in the query (2026-12: Windows 10 and older = major < 10 or build < 22000; macOS < 14);
  update it when vendors move. Linux is not evaluated.
* `sql.incidents.cert_in_6h` applies to every incident in the dataset: load only reportable security incidents (or filter in the source).
  Offsets in timestamps are honoured; reported-at minus detected-at above 6 hours, or unreported after 6 hours, is an exception.
* `sql.people.training_overdue_new_joiner`: joiners of the last 365 days that started more than 30 days ago without training completed within
  30 days of start. `sql.accounts.admins_over_threshold`: more than 5 active admins in one system.
* `sql.apps.ai_discovered` and `sql.accounts.shared_generic` are **review lists** (an exception row is a prompt to confirm approval),
  as are `sql.repos.public_visibility` and `sql.people.bgv_consider_active`.

## Catalog
| id | requires | flags | wired to |
|---|---|---|---|
| `sql.accounts.admin_without_mfa` | accounts | Every active administrator has MFA | IAM-04.A2 |
| `sql.accounts.admins_over_threshold` | accounts | No system has more than 5 active administrators | - |
| `sql.accounts.dormant_90d` | accounts | No active account is unused for more than 90 days | IAM-02.A1 |
| `sql.accounts.mfa_unknown_system` | accounts | MFA status is reported for every account source (evidence gap list) | - |
| `sql.accounts.no_matching_person` | accounts, people | Every active account maps to a person known to the HRIS | - |
| `sql.accounts.no_mfa` | accounts | Every active account has MFA where the system reports it | IAM-01.A3 |
| `sql.accounts.shared_generic` | accounts | No active shared or generic account names (admin, root, test, service...) | - |
| `sql.apps.ai_discovered` | apps | No AI application was discovered (list for review against the approved-use register) | - |
| `sql.apps.unknown_vendor` | apps | Every discovered application has an identified vendor | - |
| `sql.change.merged_without_review` | changes | No change was merged without at least one approval | CHG-01.A3 |
| `sql.change.no_ticket_ref` | changes | Every change references a ticket | - |
| `sql.change.self_approved` | changes | No change was approved only by its own author | CHG-01.A2 |
| `sql.devices.leaver_device_active` | devices, people | Devices of terminated people stopped checking in after their end date | - |
| `sql.devices.no_antimalware` | devices | All devices have anti-malware enabled | - |
| `sql.devices.no_auto_update` | devices | All devices have automatic OS updates enabled | - |
| `sql.devices.no_firewall` | devices | All devices have host firewall enabled | - |
| `sql.devices.no_screen_lock` | devices | All devices have screen lock enabled | - |
| `sql.devices.os_end_of_life` | devices | No device runs an end-of-life OS (Windows 10 and older, macOS before 14; table dated 2026-12) | - |
| `sql.devices.person_without_device_record` | people, devices | Every active person has a managed device record | - |
| `sql.devices.stale_checkin_14d` | devices | No device has been silent for more than 14 days | END-01.A2 |
| `sql.devices.unencrypted` | devices | All devices have disk encryption | END-01.A1 |
| `sql.devices.unowned` | devices | Every device is assigned to a person | - |
| `sql.incidents.cert_in_6h` | incidents | Incidents were reported to CERT-In within 6 hours of detection (only when program.regulators has cert-in) | INC-01.A1 |
| `sql.incidents.resolved_before_detected` | incidents | No incident is resolved before it was detected (data quality) | - |
| `sql.incidents.unresolved_30d` | incidents | No incident has been unresolved for more than 30 days | - |
| `sql.people.active_past_end_date` | people | No active person has an end date in the past | - |
| `sql.people.active_without_account_owner` | accounts | Every active account is attributable to a person (person_id present) | - |
| `sql.people.bgv_consider_active` | people, bgv | Active people whose background check returned 'consider' were adjudicated (list for review) | - |
| `sql.people.bgv_pending_14d` | people, bgv | No active person has background verification pending more than 14 days after start | - |
| `sql.people.leaver_active_account` | people, accounts | Terminated people have no active account in any connected system | IAM-03.A1 |
| `sql.people.no_bgv` | people, bgv | Every active person has a background-verification record | HR-02.A1 |
| `sql.people.no_training_365d` | people, training | Every active person completed security training in the last 365 days | HR-01.A1 |
| `sql.people.terminated_without_end_date` | people | Every terminated person has an end date | - |
| `sql.people.training_overdue_new_joiner` | people, training | Joiners of the last year completed training within 30 days of their start date | - |
| `sql.repos.default_branch_unprotected` | repos | Every default branch is protected | CHG-01.A4 |
| `sql.repos.protection_unknown` | repos | Branch protection is known for every repository (evidence gap list) | - |
| `sql.repos.public_visibility` | repos | No repository is public (list of public repositories for review) | - |
| `sql.repos.review_not_required` | repos | Protected default branches require at least one approving review | - |
| `sql.training.low_score` | training | Completed training scored at least 80 | - |
| `sql.vendors.high_usage_discovered` | vendors_discovered | No discovered vendor has more than 25 users (add it to the vendor register) | - |
| `sql.vendors.oauth_grant_wide` | vendors_discovered | No OAuth grant is held by more than 10 users | - |
| `sql.vuln.closed_without_date` | findings | Every closed finding has a closing date | - |
| `sql.vuln.critical_open` | findings | No critical finding is open | - |
| `sql.vuln.no_owner` | findings | Every open finding names an asset to own it | - |
| `sql.vuln.sla_breach` | findings | No open finding is older than its severity SLA (params sla_<severity>, now) | VUL-01.A1 |
