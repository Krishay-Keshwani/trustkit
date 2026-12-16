# Portal Dossier Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace every trustportal page's visual design with the approved "Dossier" system, add the employee "Your tasks" home with per-client deadlines, and prove each page with a browser suite (screenshots, CSP, overflow, axe-core).

**Architecture:** Server-rendered Jinja templates stay; routes, auth, CSRF, cookies and permissions do not change except the two approved route changes (new `GET /tasks`; employee home `/policies` → `/tasks`). Display-only data comes from read-only helpers in a new `trustportal/views.py`. One stylesheet (`static/dossier.css`), one small script (`static/portal.js`) plus self-hosted GSAP core; pages are complete without JS.

**Tech Stack:** Python 3.12+, FastAPI, Jinja2, SQLite, pytest; Playwright 1.66.0 + axe-core 4.11.0 (dev only); GSAP 3.15.1 core; Newsreader / Instrument Sans / IBM Plex Mono (OFL).

**Spec:** `docs/superpowers/specs/2026-12-15-portal-ui-design.md` (sections 5-12). Visual reference: `C:/Users/Krishay/AppData/Local/hermes/cache/scratch/portal-dirs/` (`dossier.css`, `dossier.js`, `dossier-signin.html`, `dossier-tasks.html`, `dossier-readiness.html`).

## Global Constraints

- No change to sign-in, CSRF, cookie, session or authorisation behaviour. Every existing route keeps its method, path, `require()` roles and response codes; only `/tasks` is new and `home_for("employee")` returns `/tasks`.
- CSP stays as is: no inline `<style>`, `style=""`, inline scripts or event handlers; no external requests (fonts, JS, images all from `/static`).
- Pages work with JavaScript off; motion respects `prefers-reduced-motion` (nothing moves).
- View helpers are read-only: no writes, no new permissions, `compute()` called at most once per request and only for owner/admin/auditor pages, nav counts cached on `request.state`.
- Deadlines: `deadlines.policy_days` default **30**, `deadlines.training_days` default **60**, per client in `portal/config.yaml`. Policy due = max(current version `approved_at`, `users.created_at`) + policy_days; training due = `users.created_at` + training_days. "Overdue since <date>" past due; "Due in N days" when 0 ≤ N ≤ 7; else "Due <d Mon>". No reminder emails.
- Status words: pass → "Passing", fail → "Failing", stale → "Out of date", no-evidence → "Needs evidence", manual → "Manual check", error → "Check could not run", approved → "Approved", pending → "Pending". Raw token stays as the element class.
- Copy: plain, specific, sentence case, no apologies; the headline sentence is built from data by fixed rules (no invented claims). Every report page ends with "Readiness information, not an audit opinion."
- People appear by name only where the current page already shows them; emails stay masked (`mask_email`) wherever they are today.
- Budgets: CSS under 14 KB gzip (raw under 64 KB), served compressed from /static only; HTML is never compressed (BREACH: constant per-session CSRF token); own JS < 5 KB, fonts < 120 KB total per page.
- Tests: `uv run pytest -q -p no:cacheprovider -n 6` passes before each commit; gate on the exit code. Native paths as `C:/...`.
- Tests that assert visible words are updated in the same commit, named in the commit message.

## Review Focus

1. **A person added after a policy was approved** must get the full 30 days from their own `created_at`, not appear overdue on day one → test in Task 2.
2. **A policy with no `approved_at`, or a new version approved after someone acknowledged the old one** → unapproved policies never appear as tasks; a newly approved version reappears as a task with a fresh deadline from the new `approved_at` → tests in Task 2.
3. **Clock and time zone at day boundaries**: "Due in 0 days" vs "Overdue" uses the portal clock (`p.now()`, UTC) and date arithmetic on dates, not datetimes → test in Task 2 with a fixed clock.
4. **Long or hostile content** (60-character policy titles, a client name with `<script>`, markdown with links) must wrap without horizontal overflow and stay escaped → covered by the UI suite fixtures in Task 3 (long title + `<b>` in client name) and an escaping assertion in Task 4.
5. **Roles with no tasks or no data** (employee with everything done; admin on a fresh client with no evidence; auditor with an expired window) must show the designed empty/expired state, not an error or a blank section → tests in Tasks 4, 6 and 7.

---

## File Structure

- Create `src/trustportal/deadlines.py` — pure deadline arithmetic (no I/O).
- Create `src/trustportal/views.py` — read-only view models (tasks, nav counts, readiness brief, evidence notes, headline sentences).
- Create `src/trustportal/tasks.py` — router for `GET /tasks`.
- Modify `src/trustportal/config.py` (add `Deadlines`), `src/trustportal/auth.py` (`home_for`), `src/trustportal/app.py` (include router), `src/trustportal/admin.py`, `policies.py`, `training.py`, `owner.py`, `auditor.py`, `vendor.py`, `trustcenter.py`, `access_review.py` (pass view-model data to templates only).
- Replace `src/trustportal/templates/*.html` (all 31; delete `home.html` if unreferenced); rewrite `macros.html` and `base.html`.
- Create `src/trustportal/static/dossier.css`, `static/portal.js`, `static/vendor/gsap-3.15.1.min.js`, `static/fonts/*.woff2` + `OFL-*.txt`; delete `static/style.css` at the end.
- Create `tests/portal/test_deadlines.py`, `tests/portal/test_views.py`, `tests/portal/test_tasks.py`, `tests/portal/ui/conftest.py`, `tests/portal/ui/test_pages.py`, `tests/portal/ui/axe.min.js` (4.11.0, MPL-2.0 header kept).
- Modify `docs/portal.md` (design section, deadline settings).

---

### Task 1: Deadline settings

**Files:** Modify `src/trustportal/config.py`; Create `src/trustportal/deadlines.py`; Test `tests/portal/test_deadlines.py`

**Interfaces:**
- Produces: `class Deadlines(_S): policy_days: int = Field(30, ge=1, le=365); training_days: int = Field(60, ge=1, le=365)`; `PortalConfig.deadlines: Deadlines = Field(default_factory=Deadlines)`.
- Produces: `@dataclass(frozen=True) class Due: date: datetime.date; state: Literal["overdue","soon","later"]; days: int` (days = (due − today), negative when overdue).
- Produces: `policy_due(approved_at: str, user_created_at: str, days: int, today: date) -> Due`; `training_due(user_created_at: str, days: int, today: date) -> Due`; `due_label(d: Due) -> str`.

- [ ] **Step 1: Write the failing tests**

```python
from datetime import date
from trustportal.config import PortalConfig
from trustportal.deadlines import policy_due, training_due, due_label

def test_defaults_are_30_and_60():
    c = PortalConfig()
    assert (c.deadlines.policy_days, c.deadlines.training_days) == (30, 60)

def test_config_overrides_per_client():
    c = PortalConfig.model_validate({"deadlines": {"policy_days": 14, "training_days": 90}})
    assert (c.deadlines.policy_days, c.deadlines.training_days) == (14, 90)

def test_policy_due_counts_from_later_of_approval_and_join():
    d = policy_due("2026-10-01", "2026-12-01T09:00:00+00:00", 30, today=date(2026, 12, 15))
    assert d.date == date(2026, 12, 31) and d.state == "later"

def test_overdue_and_soon_and_boundaries():
    t = date(2026, 12, 15)
    assert due_label(policy_due("2026-11-02", "2026-01-01T00:00:00+00:00", 30, today=t)) == "Overdue since 2 Dec"
    assert due_label(training_due("2026-10-20T23:59:00+00:00", 60, today=t)) == "Due in 4 days"
    assert due_label(policy_due("2026-11-15", "2026-01-01T00:00:00+00:00", 30, today=t)) == "Due today"
    assert policy_due("2026-11-14", "2026-01-01T00:00:00+00:00", 30, today=t).state == "overdue"
```

- [ ] **Step 2: Run** `uv run pytest tests/portal/test_deadlines.py -q -p no:cacheprovider` → FAIL (import error).
- [ ] **Step 3: Implement.** Parse both inputs to `date` (ISO date or datetime; datetimes converted to UTC then `.date()`). state: `days < 0` overdue, `0 ≤ days ≤ 7` soon, else later. Labels: `Overdue since {d} {Mon}` (no leading zero), `Due today`, `Due tomorrow`, `Due in {n} days`, `Due {d} {Mon}`.
- [ ] **Step 4: Run** → PASS. Then `uv run pytest tests/portal -q -p no:cacheprovider -n 6` → PASS (config is additive).
- [ ] **Step 5: Commit** `feat(portal): per-client task deadlines (policies 30 days, training 60)`.

### Task 2: Read-only view models for tasks and nav

**Files:** Create `src/trustportal/views.py`; Test `tests/portal/test_views.py`

**Interfaces:**
- Consumes: `policy_due`, `training_due`, `due_label`, `Due` (Task 1); `content.policies(p)`, `content.training_modules(p)`.
- Produces: `@dataclass class TaskItem: kind: Literal["policy","training"]; id: str; title: str; detail: str; minutes: int; due: Due; label: str; href: str; action: str`.
- Produces: `my_tasks(p: Portal, user: dict, today: date) -> tuple[list[TaskItem], list[dict]]` → (open tasks sorted overdue first then by due date then title; done items `{title, detail, at}` newest first, this calendar year).
- Produces: `tasks_headline(items: list[TaskItem]) -> str`; `nav_counts(request) -> dict[str, int]` (keys `tasks`, `controls`, `reviews`; cached on `request.state._nav`).

- [ ] **Step 1: Write the failing tests** (use the `env` fixture from `tests/portal/conftest.py`, add an employee, write two approved policies into `env.dir / "policies"` and use the platform training modules; freeze `today=date(2026,12,15)`):
  - `test_tasks_lists_unacked_approved_policies_and_untaken_training` — an unapproved policy never appears; an acknowledged current version is in `done`, not in tasks.
  - `test_new_version_reappears_with_deadline_from_its_approval` — ack v1.0, approve v1.1 on 2026-12-10 → task present, `due.date == date(2027,1,9)`.
  - `test_new_joiner_gets_full_window` — user `created_at` 2026-12-14, policy approved 2026-01-01 → `label == "Due 13 Jan"`.
  - `test_order_overdue_first_then_date` — assert `[t.due.state for t in items]` is non-decreasing in (overdue, soon, later) and dates ascend within a state.
  - `test_headline_rules` — 0 items → `"Nothing to do. You're up to date."`; 1 → `"One thing to do, about N minutes."`; 3 → `"Three things to do, about N minutes in all."` (numbers one-nine spelled, 10+ as digits; minutes = sum, rounded to nearest 5 when > 10).
  - `test_views_do_not_write` — compare `p.db.q("SELECT COUNT(*) FROM audit_log")` and the evidence head before and after `my_tasks` and `nav_counts` → unchanged.
- [ ] **Step 2: Run** `uv run pytest tests/portal/test_views.py -q -p no:cacheprovider` → FAIL.
- [ ] **Step 3: Implement.** Policy `minutes` = max(2, round(words / 200)); training `minutes` = `TrainingModule.minutes`; detail = `"Policy, version {v}"` / `"Training, {n} questions"`; href `/policies/{id}` / `/training/{id}`; action `"Read and acknowledge"` / `"Start the course"`. `nav_counts` uses only `my_tasks` for `tasks`, `owner.my_controls` + one `compute()` for `controls` (owner/admin only), open campaign items for `reviews` (reviewers only).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(portal): read-only task view models`.

### Task 3: Design foundation and browser proof harness

**Files:** Create `static/dossier.css` (from the reference, all tokens and components of spec §5), `static/portal.js` (port of `dossier.js`, < 5 KB: settle-in motion, `:target` focus for footnotes, menu close on Escape), `static/vendor/gsap-3.15.1.min.js`, `static/fonts/` (Newsreader roman+italic instanced, InstrumentSans, PlexMono-Regular, OFL texts); rewrite `templates/base.html`, `templates/macros.html`, `templates/error.html`; Create `tests/portal/ui/conftest.py`, `tests/portal/ui/test_pages.py`, `tests/portal/ui/axe.min.js`.

**Interfaces:**
- Produces (macros): `status(token)`, `mark(token)`, `masthead(auth, nav, current)`, `page_head(dateline, h1, stand)`, `section(id, title, scope)` (call block), `empty(title, text, action_href=None, action_label=None)`, `field(name, label, type, help=None, error=None, **attrs)`, `flash(msg)` with `role="status"`, `colophon(text)`.
- Produces (base.html blocks): `title`, `index` (optional left column), `body`, `margin` (optional); body class `narrow` when no index.
- Produces (UI harness): fixture `ui_server` → `(base_url, users)` running `trust portal serve <slug> --port <free>` with a seeded synthetic client (example.com users for every role, a 60-character policy title, client name `Demo <b>Co</b>`), and `signed_in(page, role)` which signs in through the real forms (code read from the outbox file, TOTP from the seeded secret — never printed). `check_page(page, name)` asserts: no console errors, no CSP violation reports, no failed requests, `scrollWidth <= clientWidth` at 320/390/768/1024/1440, fonts loaded, axe-core (`wcag2a, wcag2aa, wcag21aa, wcag22aa, best-practice`) zero violations; saves screenshots (4 widths light, 2 dark) to `tests/portal/ui/_shots/` (git-ignored).

- [ ] **Step 1:** Add `tests/portal/ui/test_pages.py::test_error_pages_and_signin` covering `/login`, a 404 and a 403 page with `check_page`; mark module `pytest.mark.ui` and skip when Playwright's Chromium is missing. Register the marker in `pyproject.toml`.
- [ ] **Step 2: Run** `uv run pytest tests/portal/ui -q -p no:cacheprovider` → FAIL (old pages: axe/overflow/visual).
- [ ] **Step 3:** Build the foundation and rewrite `base.html`, `macros.html`, `error.html` (403 "This page is not part of your role", 404 "Page not found", 500 "Something went wrong on our side", each with a way back to `home_for(role)` or `/login`).
- [ ] **Step 4: Run** the UI test and `uv run pytest tests/portal -q -p no:cacheprovider -n 6` → PASS; review screenshots against `dossier-signin.html`.
- [ ] **Step 5: Commit** `feat(portal): Dossier foundation (tokens, base layout, macros, errors) + browser proof harness`.

### Task 4: Sign-in pages

**Files:** Rewrite `login.html`, `login_code.html`, `login_totp.html`; Modify `tests/portal/test_portal_auth.py` only where visible words change.

- [ ] **Step 1:** Extend `test_pages.py` with `test_signin_flow_pages` (email step, code step with field error after a wrong code, TOTP enrol page with the QR, TOTP check page, session-ended notice after the session row is deleted while the cookie is kept, and no notice after a normal sign-out); add `test_client_name_is_escaped` asserting the literal `Demo &lt;b&gt;Co&lt;/b&gt;` in `/login` HTML.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3:** Rewrite the three templates to the mockup (three-step indicator; field-level errors re-render per spec §12.3; keep `Key: <code>` text on the enrol page; OIDC button only when `oidc`). Session-ended notice: `login_page` passes `ended = sessions.cookie_name(p) in request.cookies and get_session(request) is None`; the template shows "Your session ended. Sign in again to continue." when true. No change to the `NeedLogin` handler, redirect target or status (still 303 to `/login`); sign-out clears the cookie, so it never shows the notice.
- [ ] **Step 4: Run** UI test + `tests/portal` → PASS.
- [ ] **Step 5: Commit** `feat(portal): Dossier sign-in, code and authenticator pages`.

### Task 5: Your tasks (new employee home)

**Files:** Create `src/trustportal/tasks.py`, `templates/tasks.html`; Modify `auth.py` (`home_for`), `app.py` (router), `tests/portal/test_portal_live_server.py` (expected redirect `/tasks`); Test `tests/portal/test_tasks.py`.

**Interfaces:** Consumes `my_tasks`, `tasks_headline`, `nav_counts` (Task 2).

- [ ] **Step 1: Write the failing tests**
  - `test_employee_lands_on_tasks` — after sign-in, `Location == "/tasks"`.
  - `test_tasks_requires_staff_role` — auditor → 403; anonymous → 303 `/login`.
  - `test_tasks_page_shows_overdue_first_and_counts` — fixed clock; HTML order of titles matches `my_tasks`; contains `Overdue since`.
  - `test_tasks_empty_state` — all done → `"Nothing to do. You're up to date."` and the done list.
  - UI: `test_pages.py::test_tasks_page` with `check_page`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3:** `@router.get("/tasks")` with `require("employee","owner","admin")`, renders `tasks.html` (dateline "Your tasks, <Weekday d Month yyyy>", headline, stand naming overdue count and that completions are kept as evidence, "To do" list, "Already done", margin "Your record" meters with text equivalents).
- [ ] **Step 4: Run** → PASS; full `tests/portal` → PASS.
- [ ] **Step 5: Commit** `feat(portal): Your tasks home with deadlines; employees land on /tasks` (name the live-server test change).

### Task 6: Employee and owner pages

**Files:** Rewrite `policies.html`, `policy.html`, `training.html`, `training_module.html`, `owner_inbox.html`; Modify `policies.py`, `training.py`, `owner.py` to pass `due`/evidence-history display data from `views.py` (add `owner_rows(p, a, st) -> list[dict]` with first-failed date and last evidence per spec, read-only, test in `test_views.py`).

- [ ] **Step 1:** UI tests per page (`check_page`) + `test_views.py::test_owner_rows_first_failed_and_last_evidence` + an empty-state test for an owner with no controls.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3:** Templates per spec §5.3 (policy reader: serif body at 680 px, version and approval in the margin, one acknowledge button; quiz: one question per fieldset, result with score and pass mark; My controls: each control as a finding-style row with status, failing since, upload form, evidence thread).
- [ ] **Step 4: Run** → PASS (+ `tests/portal`).
- [ ] **Step 5: Commit** `feat(portal): Dossier policies, training and My controls`.

### Task 7: Admin pages

**Files:** Rewrite `admin_dashboard.html` (readiness brief), `admin_users.html`, `admin_policies.html`, `campaigns.html`, `reviews.html`, `review.html`, `admin_vendors.html`, `admin_vendor.html`, `admin_requests.html`, `admin_audit.html`; Modify `admin.py` and friends to pass view data; add to `views.py`: `readiness_brief(p, st, trend) -> dict` (headline, stand, framework rows with counts and 30-day change, findings = failing controls longest-failing first with first-failed date and cited evidence-note numbers, evidence notes, chain status from `c.store.verify()`, acknowledgement tally from `policy_acks` and deadlines).

- [ ] **Step 1:** Tests: `test_views.py::test_readiness_headline_fractions` ("a third of the way" for 30-36%, "a quarter" 22-28%, "halfway" 47-53%, otherwise "N% of the way"), `test_findings_order_and_footnotes` (footnote numbers point to existing notes; each note's hash is a real evidence entry id/hash), `test_fresh_client_brief_empty_state` (no evidence → "No evidence yet" state, no exception), plus UI `check_page` on every admin page; audit log page shows chain status first.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3:** Templates per mockup `dossier-readiness.html` and spec §6 (destructive actions - revoke a person, deny a request, complete a review - sit behind a native `<details>` disclosure that contains the route's own POST form: two deliberate clicks, no JS, same route, field names and flash texts; spec §12 decisions 9-11: new-person role defaults to Employee, the people list shows name with email, confirmations are disclosures).
- [ ] **Step 4: Run** → PASS (+ `tests/portal`, updating word assertions in `test_portal_features.py` / `test_portal_more.py` in the same commit).
- [ ] **Step 5: Commit** `feat(portal): Dossier readiness brief and admin pages`.

### Task 8: Auditor and vendor pages

**Files:** Rewrite `auditor_home.html`, `auditor_matrix.html`, `auditor_evidence.html`, `auditor_audits.html`, `vendor_list.html`, `vendor_form.html`; Modify `auditor.py` to pass structured matrix rows (`views.matrix_rows(p, fw, st) -> list[dict]` replacing the Markdown table render; the export route unchanged).

- [ ] **Step 1:** Tests: `test_views.py::test_matrix_rows_match_export` (same requirement ids and statuses as the existing export), UI `check_page` including print emulation (`page.emulate_media(media="print")`: masthead hidden, no overflow), expired-auditor state.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3:** Templates (matrix: index of requirement groups on the left, requirement → controls → status → evidence thread; vendor form locked state read-only).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(portal): Dossier auditor workspace and vendor questionnaires`.

### Task 9: Public trust center, cleanup, budgets, docs

**Files:** Rewrite `trust_home.html`, `trust_request.html`, `trust_requested.html`, `trust_downloads.html`; delete `home.html` (if `grep -r "home.html" src` finds nothing) and `static/style.css`; Modify `docs/portal.md`.

- [ ] **Step 1:** Tests: UI `check_page` on the four public pages; `test_pages.py::test_budgets` (CSS < 14 KB gzip and < 64 KB raw, own JS < 5 KB, fonts requested per page < 120 KB, no request leaves the loopback origin); `test_pages.py::test_no_js` (JS disabled: tasks, policy acknowledge and sign-in still work end to end).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3:** Templates (trust center: what is offered, framework status in words, one action "Request access"; no photographs); docs: design section and `deadlines` settings example.
- [ ] **Step 4: Run** UI suite + full suite `uv run pytest -q -p no:cacheprovider -n 6` → PASS; screenshot review of all pages.
- [ ] **Step 5: Commit** `feat(portal): Dossier trust center; remove old styles; budgets and no-JS proof; docs`.
