# Portal UI redesign: design

Status: draft for approval, 2026-12-15
Mockup (chosen direction, Dossier): `C:/Users/Krishay/AppData/Local/hermes/cache/scratch/portal-dirs/` (sign-in, employee tasks, admin readiness brief), served by `scratch/serve_dirs.py` on 127.0.0.1:8898 with the portal's own security headers. Earlier mockups are superseded.

## 1. Intent

The portal is the face of Agentyo's compliance service. Client staff use it to acknowledge policies and finish training, control owners upload evidence, admins run the programme, auditors review evidence, vendors answer questionnaires and buyers read the trust center. The current visual design is not good enough to show clients or auditors. This project replaces it completely and makes it production-ready. Nothing from the current visual design is carried over; behaviour, routes, security and data stay as they are.

Who it must work for: everyone above. Employees need it plain and fast (what do I have to do, how long will it take). Auditors and buyers judge Agentyo's credibility from it, so it must be precise, calm and obviously trustworthy.

## 2. Goals, non-goals, anti-goals

Goals
- A new design system and every portal page rebuilt on it: all 31 rendered templates plus the shared base, for every role, at 320 to 1440 px, light and dark.
- Production quality floor: WCAG 2.2 AA, every state designed (empty, error, expired, no access, success), print layout for auditor pages, no layout shift, fast on a slow laptop.
- Proof by tooling, not opinion: Playwright screenshots of every page at four widths, an axe-core accessibility scan with zero violations, a page-weight budget, the full test suite green.

Non-goals
- No change to existing routes, URLs, form field names, sign-in, CSRF, sessions, audit logging, data access rules or what each role may see. Exceptions decided in review (section 12): one new read-only page for Your tasks, and read-only view-model code that loads the data the new pages show.
- No hosted deployment work, no new features. (A page may gain a link to an existing page, never a new capability.)
- No front-end framework, build toolchain or Node at runtime.

Anti-goals (would make this a failure even if it "works")
- Loosening the Content Security Policy, or any request to a third party (fonts, CDNs, analytics).
- Client data inside JavaScript, `data-` attributes meant for scripts, or anything cached in the browser beyond the page itself.
- A page that only works with JavaScript on.
- Status shown by colour alone.
- Readiness percentages on the public trust center (it keeps neutral labels; existing rule).
- A templated look: identical rounded cards with soft grey shadows everywhere, gradient washes, ALL-CAPS eyebrow labels, "→" glued to buttons, fade-in-on-scroll.

## 3. Constraints (from the code, all binding)

- Server-rendered Jinja templates in `src/trustportal/templates/`, rendered through `web.render()`, which supplies `auth`, `csrf`, `flash`, `client_name`, `slug`. Static files are served from `src/trustportal/static/` at `/static/`.
- Content Security Policy `default-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'` (`web.py`). Consequences: no inline `<script>`, no `style=""` attributes, no event-handler attributes, no external fonts or scripts. Everything ships from `/static/`. Inline `<svg>` (e.g. the TOTP QR code) is fine.
- Tests check wording, not layout. These strings must survive exactly: `Key: <code>` on the TOTP enrolment page, `class="qr"` on the QR `<svg>`, and the text the portal tests assert on each page. The builder runs `tests/portal` after every phase and treats any failure caused by changed wording as a bug in the redesign, not in the test.
- The auditor framework matrix is currently built as Markdown and converted to HTML (`auditor.matrix` → `framework_matrix_md` → `md_html`). It cannot carry the new structure; the route must pass structured rows to the template instead (same data, same audit log entry). This is the only Python change beyond template names and small view-model helpers.
- Status vocabulary in the data: `pass`, `fail`, `stale`, `no-evidence`, `manual` for controls; `draft`, `approved`, `pending` for policies and requests.

## 4. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Keep server rendering; new hand-written CSS design system; rewrite all templates; a small amount of self-hosted JavaScript for motion only | Security model untouched, works without JS, no build step. More hand-written CSS. |
| B | A plus Tailwind/Vite build compiling into `static/` | Faster styling, but a Node toolchain and more dependencies to keep patched, with no visible difference. |
| C | Separate React app over a new JSON API | Rebuilds sign-in, CSRF, sessions and every data path; weeks of security risk for no user-visible gain. |

Krishay handed over the how ("production ready" for everyone). A was picked because production-ready here means safe and dependable first.

## 5. Visual direction: "Dossier" (chosen 2026-12-15)

The portal reads like a well-set brief. Auditors and buyers judge Agentyo's credibility from it, and employees need to
know in one sentence what to do. So each page opens with a sentence that states the situation in words, then the
detail, with evidence cited the way a report cites sources. Chosen over two other directions ("control room", a field of
status cells; "the seal", a certification emblem) after a side-by-side review. An earlier "instrument panel" mockup was
rejected as too generic.

Reference implementation (the source of truth for tokens and components):
`C:/Users/Krishay/AppData/Local/hermes/cache/scratch/portal-dirs/` — `dossier.css`, `dossier.js`,
`dossier-signin.html`, `dossier-tasks.html`, `dossier-readiness.html` (served for review on 127.0.0.1:8898 with the
portal's own security headers).

### 5.1 Page grammar (every signed-in page)

```
┌ masthead: Demo Co security portal │ section links │ name, role · Sign out ┐
│ index      │ dateline                                 │ margin notes      │
│ (long      │ H1: the situation in one sentence        │ definitions,      │
│  pages     │ stand: two or three sentences with the   │ owners, next due, │
│  only)     │   key numbers, linking to the detail     │ "your record"     │
│ 1 Summary  │ ── Section ───────────── scope note ──── │                   │
│ 2 ...      │ rows, findings, tables                   │                   │
│            │ colophon: source, time, "not an audit opinion"               │
└────────────┴──────────────────────────────────────────┴───────────────────┘
```

- **Masthead**: wordmark (client name, then "security portal" in italic), the role's sections as text links with an
  underline for the current page, the signed-in name and Sign out. Below 1100 px it collapses into a `<details>` Menu
  (works without JavaScript).
- **Index** (left, sticky) only on long pages (readiness brief, auditor matrix, audit log). Hidden below 1180 px.
- **Reading column** up to 680 px: dateline, H1, stand, then sections. Each section has a heading over a full ink rule
  and a short scope note on the right ("Failing controls, longest-failing first").
- **Margin notes** (right, sticky, 250 px): definitions, small ledgers, next scheduled dates, the person's record. Below
  860 px they move under the reading column.
- **Colophon** at the end of reports: where the data came from and when, and "Readiness information, not an audit
  opinion".
- **The headline sentence is generated from data** by the view model (e.g. "Demo Co is a third of the way to SOC 2.",
  "Three things to do, about 20 minutes in all."), with fixed wording rules per page so it never invents a claim.

### 5.2 Tokens

Type: **Newsreader** (variable, optical sizes; SIL OFL) for headlines, the stand, section and item titles, large numbers;
**Instrument Sans** (OFL) for everything functional (labels, meta lines, buttons, forms, tables); **IBM Plex Mono** (OFL)
only for evidence hashes. Scale: H1 58 / section 33 / item 23-25 / stand 22 / body 16 / meta 14 / small 13. Lining
tabular figures for numbers in tables and counts; old-style figures in running serif text.

Colour, light / dark (dark follows `prefers-color-scheme`):

| Token | Light | Dark | Use |
|---|---|---|---|
| paper / sheet | #f5f6f6 / #ffffff | #15181d / #1b1f26 | page / masthead, inputs |
| ink / ink-2 / ink-3 | #141922 / #3c4552 / #56606d | #ecebe7 / #cdd0d5 / #b3b9c1 | text levels |
| rule / rule-2 | #dde1e6 / #bfc6cf | #3c434d / #66707c | hairlines / stronger rules, borders |
| act (+hover) | #2338b5 | #a9b6ff | buttons, focus, footnote markers; text links are ink with an action-colour underline |
| pass / need / stale / fail / manual | #1c6a44 / #8a5600 / #5f6a78 / #a3201a / #2f5a8f | #6fc79a / #e2ad5c / #a3abb7 / #ff8f86 / #9dbbe8 | status |

Status is a shape plus a word: Passing ● / Needs evidence ◐ / Out of date ◌ / Failing ▲ / Manual check ◆, plus
"Check could not run" (hollow triangle). Shapes are CSS, so they print and need no icon font.

Space: 4-based (8, 12, 16, 24, 32, 56, 64). Radius 4 px on buttons and inputs only; no cards, no shadows except the
mobile menu sheet. Structure comes from rules and type, not boxes.

### 5.3 Components

- **Finding** (failing control): red serif numeral, serif title stating the problem in plain words, meta line (control
  id and name, failing since, owner), one or two sentences, footnote markers to evidence notes, and a link to the control.
- **Evidence notes**: numbered entries in the order cited, each with when, what, the chain entry hash and result; a
  `:target` highlight when reached from a footnote. Closed by an attestation line with a stamp mark: "The evidence chain
  is intact: N entries, each sealed to the one before it, verified at 02:00."
- **Framework row**: name and scope, a large serif percentage, an 8 px segmented bar, counts with status shapes, the
  30-day change.
- **Task** (employee): number, serif title, status first in the meta line (Overdue since / Due in N days / Due date),
  type and time, one-line purpose, one action button. "Already done" list beneath with dates.
- **Tally**: one thin mark per person (acknowledged in ink, not yet in a lighter shorter mark) with a labelled scale.
- **Buttons**: one solid primary per area (action colour), others plain (sheet with an ink-3 border). Forms: 50 px
  inputs with visible labels and helper text.

### 5.4 Motion

One quiet settling moment per page: the H1 and stand fade up 12 px once; on the readiness brief the framework bars
draw once and the tally rises. Hover and press feedback on links, buttons and masthead items (150 ms). Nothing animates
on scroll. Reduced motion: nothing moves. GSAP core 3.15.1 self-hosted, loaded with `defer`; the page is complete
without it.

## 6. Pages by role

Navigation shows only pages the signed-in role may already open (derived from the existing `require()` rules, not a new permission model). Counts are open items the person can act on.

| Role | Navigation (masthead) | Pages |
|---|---|---|
| Everyone | none | Sign in (`login`), Enter code (`login_code`), Authenticator set-up and check (`login_totp`), Error (`error`) |
| Employee | Your tasks, Policies, Training | Your tasks (new home: open policies and training, oldest and overdue first; "Done recently" disclosure; "Your record" meters); Policies list; Policy reader with acknowledge form; Training list; Training module with quiz and result |
| Owner | adds My controls | My controls (`owner_inbox`): each control row with status, due/age, upload form, and its evidence thread |
| Admin | Readiness, People, Policies, Access reviews, Vendors, Trust requests, Audit log | Readiness (`admin_dashboard`: summary numbers with scope note, framework bars with legend counts and 30-day change, Needs attention with evidence threads, 30-day trend with labelled ends, open work by owner); People (`admin_users`: list, add, revoke with confirmation); Policies (`admin_policies`: approval state, acknowledgement coverage, record acknowledgements); Access reviews (`campaigns`, `reviews`, `review`); Vendors (`admin_vendors`, `admin_vendor`); Trust requests (`admin_requests`: approve with days, deny); Audit log (`admin_audit`: chain status first, then entries) |
| Auditor | Overview, Frameworks, Evidence, Requests | Overview (`auditor_home`: access window and expiry, frameworks in scope); Framework matrix (`auditor_matrix`: requirement → controls → status → evidence thread; print layout; export link); Evidence (`auditor_evidence`: searchable-by-browser list, download); Requests (`auditor_audits`) |
| Vendor | Questionnaires | Questionnaire list (`vendor_list`) and form (`vendor_form`, with locked/read-only state after submit) |
| Public / guest | none (simple header) | Trust center (`trust_home`), Request access (`trust_request`), Request sent (`trust_requested`), Documents (`trust_downloads`) |

The current `home.html` is not rendered by any route; the builder deletes it if nothing references it.

Every page has: a designed empty state (what it means and the next action), field-level errors next to the field plus a summary at the top for forms with more than two fields, a flash message region announced to screen readers (`role="status"`), and a "no access" and "session expired" path through `error.html` with a way back.

The public trust center is the one marketing-like page. The `design-taste-frontend` skill guides its copy and composition (what is offered, one clear action, no captions), but not its effects rules: no photographs or shader effects, because it shows a client's compliance posture, not a product.

## 7. Accessibility and quality floor

- WCAG 2.2 AA: contrast 4.5:1 text and 3:1 UI, visible focus everywhere (2 px action-colour ring), skip link first in tab order, headings in order, labels on every field, `aria-current` on nav and steps, accessible names for icon-only controls, targets at least 44 px (48 px in forms).
- Status: shape + word, and a visually hidden word inside threads and bars; charts have a text equivalent.
- Responsive at 320, 390, 768, 1024, 1440; no horizontal scroll; tables become stacked rows below 768 px.
- Print stylesheet for auditor matrix, evidence list and audit log: no masthead, index or buttons, disclosures expanded, rules kept.
- Performance budget per page: CSS under 14 KB gzip (raw under 64 KB), served compressed from /static only; HTML is never compressed (BREACH: constant per-session CSRF token); own JS under 5 KB, GSAP 73 KB (cached, deferred), fonts under 120 KB in total after subsetting and instancing, no layout shift from the font (`font-display: swap` with metric-compatible fallback stack).

## 8. Assets and dependencies

- Newsreader (variable, roman + italic), Instrument Sans and IBM Plex Mono as Latin-subset woff2 files from google/fonts, with their OFL texts; the variable Newsreader files are instanced to the used weights/optical sizes for production (target under 120 KB of fonts per page in total).
- GSAP 3.15.1 core only (no plugins), vendored file with its version in the filename comment.
- Dev-only: Playwright 1.66.0 (already a pinned dev dependency), axe-core 4.11.0 vendored under `tests/portal/ui/` for the scan, fonttools for subsetting (one-off, not a dependency).
- Nothing new at runtime in Python.

## 9. Proof

- `tests/portal/ui/`: a Playwright suite that starts the real `trust portal serve` on a free loopback port with a seeded synthetic client (users at example.com), signs in as each role, visits every page, and for each: screenshots at four widths (light) and two (dark) into a git-ignored folder; asserts no console errors, no CSP violations, no failed requests, no horizontal overflow, fonts loaded; runs axe-core (WCAG 2.2 AA + best practice) and fails on any violation. Marked so it can be skipped where no browser is installed.
- The full suite (`uv run pytest -q -p no:cacheprovider -n 6`) passes before each commit.
- A screenshot review of each phase against the mockup.

## 10. Phases (each ends with tests green, screenshots reviewed, one commit)

1. Foundation: tokens, base layout (masthead and menu, index, reading column, margin notes, colophon, buttons, forms, status, flash, empty state), icon sprite, fonts, `portal.js`, `error.html`; sign-in, code, TOTP.
2. Employee and owner: Your tasks, policies, policy reader, training, module, My controls with evidence thread.
3. Admin: Readiness, People, Policies, Access reviews, Vendors, Trust requests, Audit log.
4. Auditor and vendor: overview, framework matrix (structured rows replacing the Markdown table), evidence, requests, print; vendor list and form.
5. Public trust center and downloads; final accessibility and performance pass across all pages; docs (`docs/portal.md` design section).

## 11. Left to the builder

Exact component markup and class names (follow the mockup); copy for empty states and errors in the voice of the mockup (plain, specific, sentence case, no apologies); how the view models compute counts and the "Your tasks" ordering; how the matrix rows are structured; subsetting details; the Playwright suite's fixtures.

## 12. Decisions from the builder review

Calls made by the designer (marked so Krishay can check them):

1. **Your tasks gets its own page.** A new read-only `GET /tasks` (staff roles) becomes the employee home; `home_for("employee")` points there, and `test_portal_live_server` changes its expected redirect from `/policies` to `/tasks`. `/policies` stays the policy list. Reason: the home must list policies and training together; reusing `/policies` would leave the policy list homeless.
2. **Read-only view models are allowed.** New helpers in `trustportal/views.py` may load data the routes do not load today: evidence history per control (for the thread), first-failed date, next due date from the control's frequency, acknowledgement coverage, chain status and nav counts. Rules: no writes, no new permissions, every helper tested, nav counts computed once per request and cached on `request.state`, and `compute()` runs only for roles that already see status (owner, admin, auditor). Reason: the evidence thread and the dashboard cannot exist without them; they change what is shown, not what anyone can do.
3. **Field-level errors only where a route already re-renders** (`login_code`, `login_totp`, `trust_request`, and any other form whose route already returns the page on error). Every other form keeps redirect-with-flash; the flash shows as an alert directly above that form. Reason: no behaviour change in about 10 POST handlers.
4. **Actions without a backing capability are dropped:** no "Remind owner", no "Export evidence pack" on the admin dashboard (export stays auditor-only). "Open control" links to the control's row on My controls (`/owner#<ID>`), which admins can already open.
5. **Navigation follows `require()` exactly.** Staff see Your tasks, Policies, Training (plus My controls for owners, Access reviews for reviewers). Admins see Readiness, Controls, People, Policies, Reviews, Vendors, Requests, Audit log in the masthead, and their own staff tasks through "Your tasks" in the name menu. Admins land on the readiness brief.
6. **Session expiry keeps today's behaviour** (303 to `/login`); the sign-in page shows a one-line notice when a session ended. `error.html` handles 403, 404 and 500 only.
7. **Status component:** words and shapes as in section 5.1, plus `error` → "Check could not run" with a hollow-triangle shape. The raw status token stays in the markup as the element's class (e.g. `class="status no-evidence"`). Tests that assert a raw token keep passing; tests that assert visible words are updated to the new words in the same commit, listed in the commit message.

Decided by Krishay (2026-12-15):

8. **Task deadlines are a per-client rule.** Policies must be acknowledged within **30 days** and training completed within **60 days**. A policy deadline counts from the later of the current version's `approved_at` and the person's `users.created_at`; a training deadline counts from `users.created_at` (modules carry no publish date). Both numbers are portal settings per client (`deadlines.policy_days`, `deadlines.training_days`; defaults 30 and 60). "Overdue since <date>" when past the deadline, "Due in N days" within 7 days, otherwise "Due <date>". Overdue items sort first on Your tasks and count in the admin's acknowledgement numbers. No reminders are sent by this change.

Decided by Krishay (2026-12-16, review of Task 7b):

9. **A new person's role defaults to Employee** (least privilege). The role list on People preselects `employee`; choosing a higher role is a deliberate act. A test pins `selected` on that option.
10. **The admin people list shows each person's name with their email address.** This is admin-only and shows data the admin entered, so it adds no exposure; the name leads and the address sits under it. Sign-in and the audit log are unchanged (the audit log still names people by user number only).
11. **Destructive confirmations are a native `<details>` disclosure that holds the route's own POST form** (two deliberate clicks, no JavaScript), not a second POST form or a separate confirmation page. Revoking a person, denying a request and completing an access review use it; routes, methods, form fields and flash texts do not change. Each summary and button carries a hidden disambiguator (user number, request id, review id) so two rows never share an accessible name.
