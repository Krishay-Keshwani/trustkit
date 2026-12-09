# Trust portal

`trust portal serve <slug>` runs a small web app for **one client**. It is server-rendered (FastAPI + Jinja2, no CDN scripts) and the client's git repo stays the source of truth: every compliance-relevant action becomes evidence through `EvidenceStore.add_bytes` or `trustkit.datasets.write_snapshot` (redacted first) and is committed with `trustkit.client.git_commit`. App state (users, sessions, one-time codes, audit log) is SQLite at `<client>/portal/app.db`; `portal/` is added to the client's `.gitignore`.

Wording: the portal shows **readiness**, never "compliant", and is not an audit opinion.

## Run it

```
trust portal user add <slug> admin@example.com --role admin
trust portal serve <slug> [--host 127.0.0.1] [--port 8800] [--allow-remote]
```

**Deployment today is local only**: the server binds `127.0.0.1` (default) and refuses any other address unless `--allow-remote` is passed, which is not used in the current setup (see `deploy-portal.md`). The public trust center at `/` is therefore reachable only on the analyst's machine, not from the internet. Env: `TRUST_HOME` (client root).

Other commands:

| Command | Purpose |
|---|---|
| `trust portal user add <slug> <email> --role admin|owner|employee|auditor|vendor [--owner-roles "Head of Engineering,..."] [--expires YYYY-MM-DD]` | add or update a user (auditors should always get an expiry) |
| `trust portal user list <slug>` | list users (emails masked) |
| `trust portal user revoke <slug> <email>` | revoke; existing sessions get 403 immediately |
| `trust portal audit-export <slug>` | write new audit-log rows as hash-chained JSONL evidence (`portal-audit-log.jsonl`); run nightly |
| `trust portal token-hash --env NAME` | print the sha256 of a bearer token held in an env var (for `api.token_sha256`) |

## Roles and pages

| Role | Pages |
|---|---|
| anonymous | `/` trust center, `/request-access` |
| guest (approved trust-center requester) | `/trust/downloads` for the approved window |
| employee | `/policies`, `/training` |
| owner | employee pages + `/owner` task inbox (controls matching their owner roles; manual evidence upload) + `/reviews` (access reviews where the campaign's reviewer role is one of theirs) |
| admin | everything above + `/admin` dashboard, `/admin/users`, `/admin/policies`, `/admin/campaigns`, `/admin/vendors`, `/admin/requests`, `/admin/audit` |
| auditor | `/auditor` only: framework matrices, evidence list and downloads, PBC request status, per-framework evidence pack. Access can expire and be revoked |
| vendor | `/vendor` questionnaires addressed to their email |

Role checks are made on the server from the session row, never from the client.

## Features and where the data goes

| # | Feature | Evidence / data written |
|---|---|---|
| 1 | Admin dashboard: readiness per framework, failing and no-evidence controls, owner workload, trend from the git history of `status/latest.json` if present | none (read-only; `trustkit.status.compute`) |
| 2 | Owner inbox with manual-evidence upload (text is redacted) | `EvidenceStore.add_bytes`, spec = the control's manual spec, then commit |
| 3 | Policies: list approved policies (`<client>/policies/*.md`, `trustkit.policies`), employee acknowledgement | `trustkit.policies.record_acknowledgements` -> `policies/acknowledgements.jsonl` + **POL-01.M2** evidence; `person_id` (HMAC) only, never emails. Mode `policy_ack_evidence: each` writes evidence per acknowledgement, `manual` (default) when an admin presses *Record acknowledgements* |
| 4 | Training: platform `content/training/*.yaml` + `<client>/training/*.yaml` (client wins by id), validated with `trustkit.content.TrainingModule`; pass at `pass_score` | `write_snapshot(dataset="training", source="portal")` with **all completions to date** + **HR-01.M1** summary evidence (counts only) |
| 5 | Access review campaigns: built from the latest `accounts` snapshot by `trustkit.accessreview.create_campaign`; reviewers decide keep/revoke (never their own account); `complete` | **IAM-02.M1** evidence from `trustkit.accessreview.complete`; the portal **never revokes** anything, it lists what the client must revoke |
| 6 | Auditor workspace | reads only; every view and download is audit-logged; `datasets/_identities.jsonl` and `.salt` are never listed or served; evidence pack = `trustkit.export.build_export(reidentify=False)` |
| 7 | Vendor questionnaires (`content/questionnaires/*.yaml`, `trustkit.content.Questionnaire`): admin invites a vendor contact, answers are saved, submit locks them | **VEN-01.M1** JSON evidence (vendor contact email never stored in evidence) |
| 8 | Public trust center `/` | none. Shows client name, frameworks in scope with neutral labels, and document titles from `<client>/trustcenter/docs/`. Never percentages, evidence, accounts or system names. Gated documents need an access request (name, company, email, NDA click-through from `<client>/trustcenter/nda.md`) approved by an admin; the requester then signs in with an email code and downloads within the approved window. No token appears in any URL |
| 9 | Ingest API | see below |
| 10 | Status API | see below |

## Authentication

* **Email one-time code**: 6 digits, stored as a salted hash (per-code salt), 10 minute expiry, 5 attempts, rate-limited per email and per IP, entered in a POST body. Unknown emails get the same response and no mail. Delivery goes through the `Mailer` interface: the default writes `<client>/portal/outbox/*.eml`; `mailer.type: smtp` reads the connection settings from env vars whose **names** are in the config.
* **OIDC** (authlib, authorization-code + PKCE + nonce + state): enabled when `oidc:` is configured. `form_post` response mode keeps the code out of URLs. The IdP email must match an active portal user.
* **Admins** must also pass **TOTP** (pyotp); the first login enrols the authenticator with an inline SVG QR code (segno; no image fetch, CSP-safe) and the typed key as a fallback. The account label is the person_id, never the email.
* Session: random id, server-side row, signed `HttpOnly`, `SameSite=Lax` cookie (`Secure` unless `cookie_secure: false` on loopback dev), idle and absolute expiry, id rotated at login. CSRF token on every POST. Security headers: `Content-Security-Policy: default-src 'self'`, `X-Frame-Options: DENY`, `Referrer-Policy`, `X-Content-Type-Options`.
* **Audit log**: append-only SQLite table (UPDATE/DELETE blocked by triggers) with `ts`, `actor_user_id`, `action`, `object_id` and a hash chain. `audit-export` turns it into evidence.

## Configuration: `<client>/portal/config.yaml`

Secrets are referenced by env-var **name** only; literal secrets are rejected and unknown keys are an error.

```yaml
base_url: https://trust.example.com
cookie_secure: true            # false only for loopback dev
session_hours: 8
idle_minutes: 60
session_secret_env: PORTAL_SESSION_SECRET   # optional; otherwise portal/session.key is generated
client_ip_header: CF-Connecting-IP          # only behind Cloudflare Tunnel
policy_ack_evidence: manual    # or "each"
ingest_secret_env: TRUST_INGEST_SECRET
oidc:
  issuer: https://idp.example.com
  client_id_env: PORTAL_OIDC_CLIENT_ID
  client_secret_env: PORTAL_OIDC_CLIENT_SECRET
mailer:
  type: smtp                   # or file (default)
  from_addr: trust@example.com
  smtp: {host_env: SMTP_HOST, port_env: SMTP_PORT, user_env: SMTP_USER, password_env: SMTP_PASSWORD}
api:
  token_env: PORTAL_API_TOKEN  # or token_sha256: <hex>
trustcenter:
  report_available: [soc2-2017]
  default_access_days: 7
```

## Ingest API

`POST /api/ingest/{source}/{dataset}` with the raw JSON list as the body and header `X-Trust-Signature: sha256=<hex HMAC-SHA256 of the raw body>`. The key is the env var named by `ingest_secret_env` (the endpoint agent uses `TRUST_INGEST_SECRET`).

| Status | Meaning |
|---|---|
| 200 | `{"evidence": "EV-...", "records": n}`; a snapshot was written with `write_snapshot` |
| 401 | missing or bad signature (counted toward a per-IP failure limit, then 429) |
| 413 | body larger than 2 MB (`ingest_max_bytes`) |
| 422 | unknown dataset, invalid source name, bad JSON, or a record that violates the dataset contract in `docs/CONTRACTS.md` (errors name positions and fields, never values) |
| 503 | no secret configured |

`/api/ingest/endpoint-agent/devices` is validated with the strict `trustkit.endpoint.DeviceRecord` contract and **merged** with the previous endpoint-agent snapshot (newest `last_seen` wins, devices not in the batch are kept), so each snapshot is complete.

## Status API

`GET /api/v1/status` with `Authorization: Bearer <token>`. The token is compared in constant time against a sha256 stored in config (`api.token_sha256`) or computed at start-up from the env var named in `api.token_env`. Returns the JSON from `trustkit.status.compute`. 401 on a bad token, 503 when not configured.

## Logging

Logs carry status codes, ids, counts and sizes. Never emails, codes, tokens, cookies, auth headers or bodies. A test enforces this.

## Tests

`uv run pytest -q tests/portal` (synthetic users at `example.com` only). `tests/portal/test_portal_live_server.py` starts the real `trust portal serve` process on a free loopback port and drives the employee journey over real HTTP (login by emailed code, cookie flags, policy acknowledgement, forged CSRF refused, sign-out).

Manual browser check (done 2026-12-09 in Chrome against `trust portal serve` on 127.0.0.1): trust center, employee code login and acknowledgement, owner evidence upload through the file input, admin TOTP enrolment with QR code, dashboard, acknowledgement evidence, sign-out. The `__Host-` session cookie (`Secure`, `HttpOnly`, `SameSite=Lax`) works on plain-http loopback because browsers treat 127.0.0.1 as a secure context. There is no JavaScript to test.
