# Trust portal

`trust portal serve <slug>` runs a small web app for **one client**. It is server-rendered (FastAPI + Jinja2; every page works without JavaScript; nothing is loaded from a CDN or any other origin) and the client's git repo stays the source of truth: every compliance-relevant action becomes evidence through `EvidenceStore.add_bytes` or `trustkit.datasets.write_snapshot` (redacted first) and is committed with `trustkit.client.git_commit`. App state (users, sessions, one-time codes, audit log) is SQLite at `<client>/portal/app.db`; `portal/` is added to the client's `.gitignore`.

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
| employee | `/tasks` (Your tasks: open policies and training with their deadlines; the employee home), `/policies`, `/training` |
| owner | employee pages + `/owner` (My controls: controls matching their owner roles, their evidence thread, manual evidence upload) + `/reviews` (access reviews where the campaign's reviewer role is one of theirs) |
| admin | everything above + `/admin` readiness brief (the admin home), `/admin/users`, `/admin/policies`, `/admin/campaigns`, `/admin/vendors`, `/admin/requests`, `/admin/audit` |
| auditor | `/auditor` only: framework matrices, evidence list and downloads, PBC request status, per-framework evidence pack. Access can expire and be revoked |
| vendor | `/vendor` questionnaires addressed to their email |

Role checks are made on the server from the session row, never from the client.

## Features and where the data goes

| # | Feature | Evidence / data written |
|---|---|---|
| 1 | Admin dashboard: readiness per framework, failing and no-evidence controls, owner workload, trend from the git history of `status/latest.json` if present | none (read-only; `trustkit.status.compute`) |
| 2 | My controls (owner) with manual-evidence upload (text is redacted) | `EvidenceStore.add_bytes`, spec = the control's manual spec, then commit |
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
deadlines:
  policy_days: 30
  training_days: 60
```

### Task deadlines: `deadlines`

Each client's `portal/config.yaml` sets how long people have to acknowledge a policy and to finish training. Both are whole days from 1 to 365; leaving the block out gives the defaults (30 and 60). For a client that wants two weeks for policies and a month for training:

```yaml
# <client>/portal/config.yaml
deadlines:
  policy_days: 14      # acknowledge within 14 days of the later of the version's approval and the person's portal account being created
  training_days: 30    # finish each training module within 30 days of the person's portal account being created
```

Your tasks then shows each open item as "Overdue since 3 Dec" (past its deadline, listed first), "Due today", "Due tomorrow", "Due in 4 days" (due within the next 7 days) or "Due 19 Jan". A newly approved version of a policy gets a fresh deadline from its own approval date. Dates are computed on whole days with the portal clock (UTC). No reminder emails are sent.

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

`tests/portal/ui/` is the browser proof (Playwright Chromium, marked `ui`; skipped where Chromium cannot launch, a failure instead with `TRUST_UI_REQUIRED=1`). It starts the real server with a synthetic client whose display name and document titles carry HTML, signs in as every role through the real forms and checks each page: no console errors, CSP violations, failed or off-origin requests, no horizontal overflow at 320, 390, 768, 1024 and 1440 px, the web fonts loaded, and an axe-core 4.11.0 scan (WCAG 2.2 AA plus best practice) with zero violations in light and dark. Screenshots go to `tests/portal/ui/_shots/` (git-ignored). `test_budgets` and `test_no_js` are described under Design. The `__Host-` session cookie (`Secure`, `HttpOnly`, `SameSite=Lax`) works on plain-http loopback because browsers treat 127.0.0.1 as a secure context.

## Design

The portal uses one design system, "Dossier": each page reads like a well-set brief (spec: `docs/superpowers/specs/2026-12-15-portal-ui-design.md`). Everything is in `src/trustportal/static/dossier.css` (tokens at the top), the Jinja macros in `templates/macros.html` and the read-only view models in `trustportal/views.py`.

* **Page grammar.** A masthead (the client's name, *security portal*, the role's sections, the person's name and Sign out; below 1100 px a `<details>` Menu), an index on long pages (readiness brief, auditor matrix; hidden below 1180 px), a reading column of at most 680 px and margin notes (under the column below 860 px). Each page opens with a dateline, a headline sentence built from data by fixed rules ("Three things to do, about 20 minutes in all."), and a short stand. "Readiness information, not an audit opinion." appears once per page: in the footer, or in the colophon of report pages.
* **Typography.** Newsreader for headlines, the stand, item titles and large numbers; Instrument Sans for everything functional (labels, forms, tables, buttons); IBM Plex Mono only for evidence ids and hashes. Latin subsets, self-hosted in `static/fonts/` with their OFL texts, `font-display: swap` with metric-matched Georgia and Arial fallbacks so text does not reflow when the fonts arrive. Tabular lining figures in tables and counts.
* **Status is a shape and a word, never colour alone.** Passing ● / Needs evidence ◐ / Out of date ◌ / Failing ▲ / Manual check ◆ / Check could not run (hollow triangle). The shapes are CSS, so they print and survive forced colours; the raw status token stays on the element as its class.
* **Light and dark** follow `prefers-color-scheme`; both palettes are tokens in `dossier.css` and both pass the contrast checks.
* **Print.** The auditor matrix, evidence list, audit requests and the audit log print black on white with a header line (client, page, time, the disclaimer); masthead, index and buttons are hidden and no requirement or table row is split across pages.
* **No JavaScript needed.** Every page, form and disclosure (the menu, confirmations, the upload form) works with JavaScript off; `test_no_js` signs an employee in by emailed code, acknowledges a policy from Your tasks and has an admin record the acknowledgement evidence, all with JavaScript disabled. `static/portal.js` and the self-hosted GSAP core only add one settle-in motion per page; with `prefers-reduced-motion` nothing moves. The Content Security Policy is unchanged: no inline script or style, nothing from another origin.
* **Budgets**, measured from the browser's own network log by `test_budgets` on the sign-in page, the trust center and the auditor matrix: CSS under 14 KB gzip and 64 KB raw (served compressed from `/static` only; HTML is never compressed because of BREACH), first-party JavaScript under 5 KB, fonts under 120 KB per page, and no request leaving the portal's origin (every page the UI suite visits is checked for that too).
* **Accessibility target: WCAG 2.2 AA.** Text contrast 4.5:1 and UI 3:1, a visible 2 px focus ring, a skip link first in the tab order, one `<h1>` and headings in order, a label on every field, `aria-current` on navigation and steps, targets of at least 44 px, tables that stack into labelled blocks below 768 px, no horizontal scrolling from 320 px. Where a route re-renders a form on an error (sign-in code, authenticator code, trust-center access request) the error sits at the field (`aria-invalid`, `aria-describedby`), with a summary of links to the fields above a form of more than two fields; other forms keep redirect-with-flash and show the message directly above the form, announced with `role="status"`.
