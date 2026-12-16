"""Browser proof for the Dossier foundation: console/CSP/failed requests, overflow at five widths, fonts, axe-core
(WCAG 2.2 AA + best practice) and screenshots. Skipped as a whole where Chromium cannot launch."""
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from ui_harness import (CLIENT_NAME, SHOTS, check_page, off_origin, placeholder_contrast, settle, signed_in, skip_ui,
                        totp_after)

# TRUST_UI_REQUIRED=1 turns "Chromium cannot launch" into a failure (the `browser` fixture) instead of a skip
pytestmark = [pytest.mark.ui, pytest.mark.skipif(skip_ui(), reason="Playwright Chromium cannot launch here")]

NAV = 'header.mast nav[aria-label="Portal"]'


def nav_links(page) -> dict[str, dict]:
    """Masthead links on a wide screen: label -> {href, current}. Count badges are stripped from the label."""
    out = {}
    for a in page.locator(f"{NAV} a").all():
        label = re.sub(r"\s+\d+\s+open\s*$", "", a.inner_text().strip().replace("\n", " "))
        out[label] = {"href": a.get_attribute("href"), "current": a.get_attribute("aria-current")}
    return out


def test_error_pages_and_signin(page):
    page.goto("/login")
    assert page.locator("h1").count() == 1
    # axe does not check placeholders: the field's own hint text must reach 4.5:1 in both schemes (WCAG 1.4.3)
    page.set_viewport_size({"width": 390, "height": 844})
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        pc = placeholder_contrast(page, 'form[action="/login/email"] input[name="email"]')
        print(f"placeholder contrast {scheme}: {pc['ratio']:.2f}:1 (text {pc['fg']} on {pc['bg']})")
        assert pc["opacity"] == "1" and pc["ratio"] >= 4.5, f"placeholder contrast {pc['ratio']:.2f}:1 in {scheme}"
    page.emulate_media(color_scheme="light")
    page.set_viewport_size({"width": 1440, "height": 900})
    check_page(page, "login")

    page.goto("/this-page-does-not-exist")
    assert page.locator("h1").inner_text().strip() == "Page not found."
    assert page.locator("main a[href='/login']").count() == 1
    check_page(page, "error-404", status=404)

    signed_in(page, "employee")
    page.goto("/admin")
    assert page.locator("h1").inner_text().strip() == "This page is not part of your role."
    assert page.locator("main a[href='/tasks']").count() == 1             # a way back: home_for(employee)
    check_page(page, "error-403", status=403)


def test_masthead_by_role(page):
    signed_in(page, "employee")
    page.goto("/policies")
    links = nav_links(page)
    assert {"Your tasks", "Policies", "Training"} <= set(links)
    assert "Readiness" not in links and "Audit log" not in links and "My controls" not in links
    assert links["Policies"]["current"] == "page" and links["Your tasks"]["current"] is None
    assert links["Your tasks"]["href"] == "/tasks"
    # open-item badge: a 13px/700 pill holding the number, followed by visually hidden " open" for screen readers
    badge = page.locator(f"{NAV} a[href='/tasks'] .n")
    assert badge.count() == 1, "employee with an approved policy to acknowledge must see a task count"
    assert re.fullmatch(r"\d+", badge.inner_text().replace("open", "").strip())
    assert badge.locator(".vh").text_content() == " open"
    assert page.evaluate("(() => { const s = getComputedStyle(document.querySelector('header.mast .n')); "
                         "return [s.fontSize, s.fontWeight, s.display, s.borderRadius]; })()") == ["13px", "700", "inline-block", "10px"]
    assert page.locator("header.mast form[action='/logout'] input[name='csrf']").count() >= 1
    # no name menu for this role, so Sign out stands alone but is visibly separated by a rule
    assert page.locator("header.mast .who > form").count() == 1
    assert page.evaluate("getComputedStyle(document.querySelector('header.mast .who > form')).borderLeftWidth") == "1px"
    # the client's display name is text, never markup
    mark = page.locator("header.mast .mark")
    assert mark.inner_text().replace("\n", "") .startswith(CLIENT_NAME) and mark.locator("b").count() == 0
    assert "security portal" in mark.inner_text()

    # below 1100 px the links collapse into the Menu disclosure (works without JavaScript)
    page.set_viewport_size({"width": 390, "height": 844})
    menu = page.locator("header.mast details.menu")
    assert menu.is_visible() and not page.locator(NAV).is_visible()
    menu.locator("summary").click()
    assert menu.get_attribute("open") is not None
    sheet = [a.get_attribute("href") for a in menu.locator(".sheet a").all()]
    assert "/policies" in sheet and "/training" in sheet and "/tasks" in sheet
    assert menu.locator(".sheet form[action='/logout'] button").is_visible()
    page.keyboard.press("Escape")
    assert menu.get_attribute("open") is None                            # portal.js: Escape closes the sheet
    page.set_viewport_size({"width": 1440, "height": 900})
    assert not page.locator("header.mast details.menu").is_visible()

    page.context.clear_cookies()
    signed_in(page, "admin")
    page.goto("/admin/users")
    links = nav_links(page)
    assert {"Readiness", "People", "Policy approvals", "Reviews", "Vendors", "Requests", "Audit log"} <= set(links)
    assert links["People"]["current"] == "page" and links["Readiness"]["current"] is None
    assert "Policies" not in links and "Your tasks" not in links         # admin's own staff links live in the name menu
    own = [a.get_attribute("href") for a in page.locator("header.mast .who details a").all()]
    assert "/tasks" in own and "/policies" in own and "/training" in own and "/owner" in own and "/reviews" in own
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    # a narrow page under the (wider) admin masthead: wordmark and page content share one left edge at 1440
    assert page.locator("body.narrow").count() == 1
    mark_left, main_left = page.evaluate("[document.querySelector('header.mast .mark').getBoundingClientRect().left, "
                                         "document.querySelector('main').getBoundingClientRect().left]")
    assert abs(mark_left - main_left) <= 1, f"wordmark at {mark_left}px but main at {main_left}px"
    assert page.locator(NAV).is_visible() and not page.locator("header.mast details.menu").is_visible()
    # the name menu is one control with Sign out inside it as the last item; no second, ambiguous Sign out beside it
    assert page.locator("header.mast .who > form").count() == 0
    assert page.locator("header.mast details.acct summary").get_attribute("aria-label").startswith("Account menu for Alice Admin")
    # no overflow anywhere from 1201 to 1440 (the admin masthead is the tightest)
    for w in (1201, 1280, 1366, 1440):
        page.set_viewport_size({"width": w, "height": 800})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), w
        assert page.evaluate("(() => { const m = document.querySelector('header.mast .mast-in'); return m.scrollWidth <= m.clientWidth; })()"), w
        assert page.evaluate("getComputedStyle(document.querySelector('header.mast .mast-in')).columnGap") == "40px"
    page.set_viewport_size({"width": 1440, "height": 900})
    SHOTS.mkdir(exist_ok=True)
    page.screenshot(path=str(SHOTS / "masthead-admin-1440.png"), clip={"x": 0, "y": 0, "width": 1440, "height": 200})
    page.locator("header.mast details.acct summary").click()
    assert page.locator("header.mast .acct-sheet").is_visible()
    page.screenshot(path=str(SHOTS / "masthead-admin-menu-1440.png"), clip={"x": 0, "y": 0, "width": 1440, "height": 420})
    page.keyboard.press("Escape")
    assert not page.locator("header.mast .acct-sheet").is_visible()
    page.set_viewport_size({"width": 1200, "height": 800})                # admin masthead collapses at 1200 px and below
    assert page.locator("header.mast details.menu").is_visible() and not page.locator(NAV).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.set_viewport_size({"width": 1440, "height": 900})

    # an admin signs out from inside the name menu: POST /logout lands on the sign-in page
    page.locator("header.mast details.acct summary").click()
    page.locator("header.mast .acct-sheet form[action='/logout'] button").click()
    page.wait_for_url(lambda url: url.endswith("/"))                      # POST /logout redirects to the public home...
    assert page.locator("header.mast form[action='/logout']").count() == 0
    page.goto("/admin")                                                  # ...and the admin session is really gone
    assert page.url.endswith("/login") and page.locator("form[action='/login/email']").count() == 1
    page.ui_server._cookies.pop("admin", None)                           # that session is gone: sign in afresh next time

    page.context.clear_cookies()
    signed_in(page, "auditor")
    page.goto("/auditor")
    assert {"Overview", "Evidence", "Requests"} <= set(nav_links(page))

    page.context.clear_cookies()
    page.goto("/")
    links = nav_links(page)
    assert set(links) == {"Trust center", "Sign in"} and links["Trust center"]["current"] == "page"
    assert page.locator("header.mast form[action='/logout']").count() == 0


def test_tagline_stacks_flush_on_phones(page):
    page.goto("/login")
    em = page.locator("header.mast .mark em")
    page.set_viewport_size({"width": 390, "height": 844})
    mark_left, em_left, display = page.evaluate(
        "(() => { const m = document.querySelector('header.mast .mark'), e = m.querySelector('em');"
        "return [m.getBoundingClientRect().left, e.getBoundingClientRect().left, getComputedStyle(e).display]; })()")
    assert display == "block" and abs(em_left - mark_left) <= 1           # stacked under the name, flush with it
    page.set_viewport_size({"width": 1440, "height": 900})
    assert em.evaluate("e => getComputedStyle(e).display") == "inline"


def test_motion_runs_without_errors(browser, ui_server):
    """With motion allowed the GSAP settle-in must run clean (the other tests reduce motion to measure) and end visible."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, base_url=ui_server.base, reduced_motion="no-preference")
    try:
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)[:200]))
        pg.goto("/login")
        for _ in range(40):                  # poll with evaluate(): wait_for_function would need eval, which the CSP forbids
            if pg.evaluate("getComputedStyle(document.querySelector('.col h1')).opacity") == "1":
                break
            pg.wait_for_timeout(100)
        else:
            pytest.fail("settle-in motion never finished")
        assert not errors
    finally:
        ctx.close()


def test_harness_is_not_vacuous(page):
    """check_page must actually fail on an inaccessible, overflowing page (guards against a silently-passing suite)."""
    page.goto("/login")
    page.evaluate("""() => {
        const m = document.querySelector('main');
        m.insertAdjacentHTML('beforeend', '<button></button><div style="height:4px"></div>');   // CSP blocks the style attribute
        const w = document.createElement('div'); w.style.width = '2400px'; w.style.height = '4px'; m.append(w);
    }""")
    with pytest.raises(AssertionError) as e:
        check_page(page, "harness-selfcheck")
    msg = str(e.value)
    assert "axe[1440/light] button-name (critical" in msg and "horizontal overflow at 320px" in msg
    assert "first: " in msg and "CSP violation" in msg                   # the inline style above is reported too
    assert "--- server log (last 40 lines) ---" in msg and "GET /login" in msg      # the server's side of the story


# ---------------------------------------------------------------------------------------------- sign-in flow
ENDED = "Your session ended. Sign in again to continue."


def _request_code(page, email: str) -> None:
    """Email step through the real form; leaves the browser on the code page."""
    page.goto("/login")
    page.fill('form[action="/login/email"] input[name="email"]', email)
    page.ui_server.mark_outbox()
    page.click('form[action="/login/email"] button[type="submit"]')
    page.wait_for_url("**/login/code")


def _submit_code(page, code: str) -> None:
    page.fill('input[name="code"]', code)
    page.click('form[action="/login/code"] button[type="submit"]')


def _wrong(code: str) -> str:
    return "000000" if code != "000000" else "111111"


def _steps(page) -> tuple[list[str], str]:
    items = [" ".join(li.inner_text().split()) for li in page.locator("ol.steps li").all()]
    cur = page.locator("ol.steps li[aria-current='step']")
    assert cur.count() == 1
    return items, cur.inner_text().strip()


def _field_error(page, text: str) -> None:
    """The error sits at the field: aria-invalid, described by the message that follows the input."""
    inp = page.locator('input[name="code"]')
    assert inp.get_attribute("aria-invalid") == "true"
    err = page.locator(".field p.error")
    assert err.count() == 1 and text in err.inner_text()
    assert err.get_attribute("id") in inp.get_attribute("aria-describedby").split()
    assert inp.evaluate("el => el.nextElementSibling && el.nextElementSibling.classList.contains('error')")
    assert inp.evaluate("el => document.activeElement === el")             # focus returns to the field that failed


def test_signin_flow_pages(page):
    srv = page.ui_server
    srv.add_user("flow-staff@example.com", "employee", "Fran Flow")
    srv.add_user("flow-admin@example.com", "admin", "Ada Flow")

    # 1. email step
    page.goto("/login")
    assert page.locator("h1").count() == 1 and "security portal" in page.locator("h1").inner_text()
    assert CLIENT_NAME in page.locator("h1").inner_text() and page.locator("h1 b").count() == 0
    items, cur = _steps(page)
    assert items[:2] == ["Email", "Code"] and cur == "Email"
    assert page.locator('input[name="email"]').get_attribute("aria-describedby") == "f-email-help"
    check_page(page, "signin-email")

    # 2. code step, then a wrong code: error at the field, status 400, same page
    _request_code(page, "flow-staff@example.com")
    items, cur = _steps(page)
    assert cur == "Code" and page.locator('input[name="code"]').get_attribute("aria-invalid") is None
    check_page(page, "signin-code")
    real = srv.emailed_code("flow-staff@example.com")
    _submit_code(page, _wrong(real))
    page.wait_for_load_state("networkidle")
    assert page.url.endswith("/login/code")
    _field_error(page, "That code is invalid or has expired.")
    check_page(page, "signin-code-error", status=400)
    _submit_code(page, real)                                              # the right code still works afterwards
    page.wait_for_url(lambda url: "/login" not in url)

    # 3. an administrator: authenticator enrolment (QR + key), a wrong code, then the code
    page.context.clear_cookies()
    _request_code(page, "flow-admin@example.com")
    _submit_code(page, srv.emailed_code("flow-admin@example.com"))
    page.wait_for_url("**/login/totp")
    items, cur = _steps(page)
    assert items == ["Sign in (done)", "Authenticator", "Signed in"] and cur == "Authenticator"   # neutral: OIDC admins arrive here too
    m = re.search(r"Key: <code>([A-Z2-7]+)</code>", page.content())
    assert m is not None, "enrolment page has no key"
    secret = m.group(1)
    assert page.locator(".qrbox svg.qr").is_visible() and page.locator(".qrbox svg.qr title").count() == 1
    page.emulate_media(color_scheme="dark")                               # the QR keeps a white quiet zone in dark mode
    assert page.evaluate("getComputedStyle(document.querySelector('.qrbox svg.qr')).backgroundColor") == "rgb(255, 255, 255)"
    page.emulate_media(color_scheme="light")
    qr = page.evaluate("(() => { const r = document.querySelector('.qrbox svg.qr').getBoundingClientRect(); "
                       "return [r.width, r.height, getComputedStyle(document.querySelector('.qrbox svg.qr')).shapeRendering]; })()")
    assert qr == [228, 228, "crispedges"]                                 # 342 viewBox units -> whole pixels per module
    for w in (320, 390):                                                  # the long key wraps inside its box, never past the screen
        page.set_viewport_size({"width": w, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), w
        assert page.evaluate("(() => { const k = document.querySelector('.key code').getBoundingClientRect(); "
                             "return k.left >= 0 && k.right <= window.innerWidth; })()"), w
    page.set_viewport_size({"width": 1440, "height": 900})
    check_page(page, "signin-totp-enrol")
    page.fill('input[name="code"]', "000000")
    page.click('form[action="/login/totp"] button[type="submit"]')
    page.wait_for_load_state("networkidle")
    _field_error(page, "That code is not valid.")
    assert "Key: <code>" in page.content()                                # the retry keeps the enrolment on screen
    check_page(page, "signin-totp-enrol-error", status=400)
    code, step = totp_after(secret, 0)
    page.fill('input[name="code"]', code)
    page.click('form[action="/login/totp"] button[type="submit"]')
    page.wait_for_url(lambda url: "/login" not in url)

    # 4. the same administrator again: the check page (no QR, no key) takes the next step's code
    page.context.clear_cookies()
    _request_code(page, "flow-admin@example.com")
    _submit_code(page, srv.emailed_code("flow-admin@example.com"))
    page.wait_for_url("**/login/totp")
    items, cur = _steps(page)
    assert items == ["Sign in (done)", "Authenticator", "Signed in"] and cur == "Authenticator"   # neutral: OIDC admins arrive here too
    assert page.locator("svg.qr").count() == 0 and "Key: <code>" not in page.content()
    check_page(page, "signin-totp-check")
    code, step = totp_after(secret, step)
    page.fill('input[name="code"]', code)
    page.click('form[action="/login/totp"] button[type="submit"]')
    page.wait_for_url(lambda url: "/login" not in url)
    del secret, code


def test_session_ended_notice(page):
    srv = page.ui_server
    email = "ended@example.com"
    srv.add_user(email, "employee", "Eve Ended")
    _request_code(page, email)
    _submit_code(page, srv.emailed_code(email))
    page.wait_for_url(lambda url: "/login" not in url)
    page.goto("/policies")
    assert page.url.endswith("/policies")

    # the server forgets this one session; the browser keeps its cookie
    db = sqlite3.connect(srv.db_path(), timeout=30)
    try:
        with db:
            n = db.execute("DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE email = ?)", (email,)).rowcount
    finally:
        db.close()
    assert n == 1
    page.goto("/policies")
    assert page.url.endswith("/login")                                    # unchanged behaviour: a redirect to sign-in
    notice = page.locator("main [role='status']")
    assert notice.count() == 1 and notice.inner_text().strip() == ENDED
    check_page(page, "signin-session-ended")
    page.goto("/login")                                                   # the notice is for that one visit
    assert page.locator("main [role='status']").count() == 0

    # a normal sign-out clears the cookie, so no notice
    _request_code(page, email)
    _submit_code(page, srv.emailed_code(email))
    page.wait_for_url(lambda url: "/login" not in url)
    page.locator("header.mast .who > form button").click()
    page.wait_for_url(lambda url: url.endswith("/"))
    page.goto("/login")
    assert page.locator("form[action='/login/email']").count() == 1
    assert ENDED not in page.content()


# ---------------------------------------------------------------------------------------------- Your tasks
def _db(srv, sql: str, args=()):
    db = sqlite3.connect(srv.db_path(), timeout=30)
    try:
        with db:
            return db.execute(sql, args).rowcount
    finally:
        db.close()


def _ids(srv, table: str, col: str = "id") -> set:
    db = sqlite3.connect(srv.db_path(), timeout=30)
    try:
        return {r[0] for r in db.execute(f"SELECT {col} FROM {table}")}
    finally:
        db.close()


def _files(root) -> set:
    return {p for p in root.rglob("*") if p.is_file()} if root.exists() else set()


def _sign_in_fresh(page, email: str) -> None:
    page.context.clear_cookies()
    _request_code(page, email)
    _submit_code(page, page.ui_server.emailed_code(email))
    page.wait_for_url(lambda url: "/login" not in url)


def test_tasks_page(page):
    """An employee with an overdue policy, training due soon and a later policy; then one with everything done."""
    from trustkit import policies as kit_policies
    from trustportal import content
    from trustportal.core import Portal
    srv = page.ui_server
    today = datetime.now(timezone.utc).date()
    mix, done = "tasks-mix@example.com", "tasks-done@example.com"
    srv.add_user(mix, "employee", "Mia Mix")
    srv.add_user(done, "employee", "Dan Done")
    pdir = srv.client_dir / "policies"
    saved = {f: f.read_text(encoding="utf-8") for f in pdir.glob("*.md")}
    try:
        pol_files = {kit_policies.parse_policy(f).meta.id: f for f in saved}
        # POL-103 (approved by the harness) approved 45 days ago -> overdue; POL-101 approved 3 days ago -> later
        for pid, age in (("POL-103", 45), ("POL-101", 3)):
            f = pol_files[pid]
            f.write_text(kit_policies.set_front_matter(f.read_text(encoding="utf-8"), {
                "approved_at": str(today - timedelta(days=age)), "approved_by": "CEO", "version": "1.0"}), encoding="utf-8")
        created = (today - timedelta(days=55)).isoformat() + "T00:00:00+00:00"          # training due in 5 days -> soon
        _db(srv, "UPDATE users SET created_at=? WHERE email=?", (created, mix))

        _sign_in_fresh(page, mix)
        assert page.url.endswith("/tasks")                                  # employees land here
        assert page.locator("h1").count() == 1
        titles = [t.strip() for t in page.locator("ol.tasks li.task h3").all_inner_texts()]
        assert len(titles) >= 3
        over = page.locator("ol.tasks li.task.over")
        assert over.count() == 1 and "Overdue since" in over.inner_text()
        assert page.locator("ol.tasks li.task").first.get_attribute("class") == "task over"       # overdue first
        assert page.locator("ol.tasks .soon").count() >= 1 and page.locator("ol.tasks .later").count() == 1
        assert page.locator("ol.tasks a.btn-primary").count() == 1
        assert page.locator("ol.tasks li.task").first.locator("a.btn-primary").count() == 1
        assert page.locator(".margin .meter").count() == 2
        assert page.locator(".margin .meter").first.get_attribute("aria-label") == "0 of 2 policies acknowledged"
        badge = page.locator(f"{NAV} a[href='/tasks'] .n")
        assert badge.inner_text().replace("open", "").strip() == str(len(titles))
        check_page(page, "tasks")

        portal = Portal(srv.client_dir, srv.client_dir.name)
        mods = content.training_modules(portal)
        ts = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        for x in content.policies(portal).values():
            if x["approved"]:
                _db(srv, "INSERT INTO policy_acks(user_id, policy_id, version, ts) "
                         "SELECT id, ?, ?, ? FROM users WHERE email=?", (x["id"], x["version"], ts, done))
        for mid in mods:
            _db(srv, "INSERT INTO training_completions(user_id, module_id, score, completed_at) "
                     "SELECT id, ?, 90, ? FROM users WHERE email=?", (mid, ts, done))
        _sign_in_fresh(page, done)
        assert page.url.endswith("/tasks")
        assert page.locator("h1").inner_text().strip() == "Nothing to do. You're up to date."
        assert page.locator("ol.tasks").count() == 0 and page.locator(".empty").count() == 1
        assert page.locator("ul.done li").count() == 2 + len(mods)
        assert page.locator(".margin .meter").first.get_attribute("aria-label") == "2 of 2 policies acknowledged"
        assert page.locator(f"{NAV} a[href='/tasks'] .n").count() == 0
        check_page(page, "tasks-empty")
    finally:
        for f, text in saved.items():
            f.write_text(text, encoding="utf-8")
        # rows this test wrote: left behind, POL-101@1.0 acks made the next record-acks POST on this worker 500
        # (test_no_js timed out whenever both tests shared an xdist worker)
        for t in ("sessions", "login_codes", "policy_acks", "training_completions"):
            _db(srv, f"DELETE FROM {t} WHERE user_id IN (SELECT id FROM users WHERE email IN (?, ?))", (mix, done))
        _db(srv, "DELETE FROM users WHERE email IN (?, ?)", (mix, done))


# ---------------------------------------------------------------------------------------------- policies, training, My controls
def test_staff_pages(page):
    """Employee: policies, reader, training, module (then the acknowledged/completed states); owner: My controls with a
    failing automated check seeded through the evidence store the same way `trust check` writes it."""
    from trustkit import content as tk_content
    from trustkit.evidence import EvidenceStore
    srv = page.ui_server

    signed_in(page, "employee")
    page.goto("/policies")
    page.set_viewport_size({"width": 390, "height": 844})        # the scope label sits below its heading on phones
    assert page.evaluate("(() => { const h = document.querySelector('#policies .sh h2').getBoundingClientRect(); "
                         "const p = document.querySelector('#policies .sh p').getBoundingClientRect(); "
                         "return p.top >= h.bottom - 1 && p.height < 40; })()")
    page.set_viewport_size({"width": 1440, "height": 900})
    assert page.locator("h1").count() == 1 and page.locator("ul.rows li.row").count() >= 1
    assert page.locator("ul.rows li.row").first.locator("a").count() >= 1
    check_page(page, "policies")
    page.locator("ul.rows li.row a").first.click()
    page.wait_for_url(re.compile(r".*/policies/POL-\d+$"))
    assert page.locator("main h1").count() == 1
    assert page.locator("form[action$='/ack'] button.btn-primary").inner_text().strip() == "I have read and acknowledge this policy"
    assert page.locator("div.prose").count() == 1 and page.locator(".margin").inner_text().count("Version") >= 1
    width = page.evaluate("document.querySelector('div.prose').getBoundingClientRect().width")
    assert width <= 680.5, f"reading column is {width}px wide"
    check_page(page, "policy")
    page.goto("/training")
    assert page.locator("ul.rows li.row").count() >= 1
    check_page(page, "training")
    page.goto("/training/security-awareness")
    n = len(tk_content.load_training()["security-awareness"].questions)
    assert page.locator("form[action='/training/security-awareness'] fieldset").count() == n
    assert page.locator("fieldset legend").count() == n and page.locator("fieldset input[type=radio]").count() >= 2 * n
    check_page(page, "training-module")

    # a fresh person goes through the whole flow: acknowledge, pass the quiz, see the finished states
    email = "staff-flow@example.com"
    srv.add_user(email, "employee", "Sam Staff")
    _sign_in_fresh(page, email)
    page.goto("/policies/POL-103")
    page.click("form[action$='/ack'] button.btn-primary")
    page.wait_for_url("**/policies")
    assert page.locator("main [role='status']").count() == 1 and "Acknowledged" in page.locator("main [role='status']").inner_text()
    assert page.locator("ul.rows li.row .status.pass").count() == 1
    check_page(page, "policies-acknowledged")
    page.goto("/policies/POL-103")
    assert page.locator("form[action$='/ack']").count() == 0 and page.locator(".status.pass").count() >= 1
    check_page(page, "policy-acknowledged")
    page.goto("/training/security-awareness")
    qs = tk_content.load_training()["security-awareness"].questions
    for i, q in enumerate(qs):                                   # a failed attempt: every answer wrong
        page.check(f"input[name='q{i}'][value='{(q.answer + 1) % len(q.options)}']")
    page.click("form[action='/training/security-awareness'] button[type=submit]")
    page.wait_for_url("**/training/security-awareness")
    flash = page.locator("main [role='status']")
    assert flash.count() == 1 and "Try again" in flash.inner_text()
    assert flash.evaluate("el => el.nextElementSibling.tagName") == "FORM"      # directly above the quiz form
    assert flash.evaluate("el => !!el.closest('section#quiz')")
    check_page(page, "training-module-failed")
    for i, q in enumerate(qs):
        page.check(f"input[name='q{i}'][value='{q.answer}']")
    page.click("form[action='/training/security-awareness'] button[type=submit]")
    page.wait_for_url("**/training")
    assert "Passed" in page.locator("main [role='status']").inner_text()
    check_page(page, "training-completed")

    # owner: one failing automated check (device encryption) with two failures in a row
    page.context.clear_cookies()
    store = EvidenceStore(srv.client_dir)
    manifest = store.manifest
    before = manifest.read_bytes() if manifest.exists() else b""
    known = {f.name for f in (store.root / "files").glob("*")} if (store.root / "files").exists() else set()
    now = datetime.now(timezone.utc)
    try:
        store.add_bytes(b"{}", name="devices.jsonl", now=now - timedelta(days=6), meta={"source": "portal", "dataset": "devices"})
        for days in (4, 1):
            store.add_bytes(b'{"exception_count": 1}', name="sql.devices.unencrypted.json", now=now - timedelta(days=days),
                            meta={"source": "sql", "check": "sql.devices.unencrypted", "result": "fail"})
        signed_in(page, "owner")
        page.goto("/owner")
        assert page.locator("h1").count() == 1
        assert page.locator("article.finding").count() >= 2
        failing = page.locator("article.finding#END-01")
        assert failing.get_attribute("class") == "finding st-fail" and "Failing since" in failing.inner_text()
        assert failing.locator(".status.fail").count() >= 1 and failing.locator("form[action='/owner/upload']").count() == 1
        assert page.locator("form[action='/owner/upload'] input[type=file]").first.get_attribute("id")
        assert page.locator("article.finding").first.get_attribute("id") == "END-01"           # failing first
        assert page.locator("article.finding[aria-labelledby]").count() == page.locator("article.finding").count()
        assert page.locator("input[type=file][aria-describedby~='accepted-types']").count() == page.locator("input[type=file]").count()
        check_page(page, "owner-controls")
    finally:
        manifest.write_bytes(before)                      # leave the shared client as it was found
        for f in (store.root / "files").glob("*"):
            if f.name not in known:
                f.unlink()


# ---------------------------------------------------------------------------------------------- admin: readiness brief, audit log
def test_admin_brief_and_audit(page):
    """The readiness brief with one failing automated check among passing evidence, then the audit log."""
    from trustkit.evidence import EvidenceStore
    srv = page.ui_server
    store = EvidenceStore(srv.client_dir)
    manifest = store.manifest
    before = manifest.read_bytes() if manifest.exists() else b""
    known = {f.name for f in (store.root / "files").glob("*")} if (store.root / "files").exists() else set()
    now = datetime.now(timezone.utc)
    git_dir = srv.client_dir / ".git"
    had_git = git_dir.exists()
    status_dir = srv.client_dir / "status"
    latest = status_dir / "latest.json"
    had_status_dir = status_dir.exists()                  # what the test finds is what it leaves
    latest_before = latest.read_bytes() if latest.exists() else None
    try:
        if not had_git:                                   # four readings of the framework's readiness, 28 to 4 days ago
            _git = lambda *a: subprocess.run(["git", "-C", str(srv.client_dir), *a], check=True, capture_output=True)  # noqa: E731
            _git("init", "-q")
            _git("config", "user.email", "ui@example.com")
            _git("config", "user.name", "ui")
            (srv.client_dir / "status").mkdir(exist_ok=True)
            for days, pct in ((28, 4.0), (19, 11.5), (11, 9.0), (4, 13.0)):
                (srv.client_dir / "status" / "latest.json").write_text(json.dumps(
                    {"generated_at": (now - timedelta(days=days)).isoformat(timespec="seconds"),
                     "frameworks": {"soc2-2017": {"readiness": pct}}}), encoding="utf-8")
                _git("add", "status/latest.json")
                _git("commit", "-q", "-m", f"status {days}")
        store.add_bytes(b"{}", name="devices.jsonl", now=now - timedelta(days=6), meta={"source": "portal", "dataset": "devices"})
        for days in (4, 1):
            store.add_bytes(b'{"exception_count": 1}', name="sql.devices.unencrypted.json", now=now - timedelta(days=days),
                            meta={"source": "sql", "check": "sql.devices.unencrypted", "result": "fail"})
        store.add_bytes(b'{"exception_count": 0}', name="sql.devices.inactive.json", now=now - timedelta(days=2),
                        meta={"source": "sql", "check": "sql.devices.inactive", "result": "pass"})
        signed_in(page, "admin")
        page.goto("/admin")
        assert page.locator("h1").count() == 1 and "of the way to" in page.locator("h1").inner_text()
        assert page.locator(".dateline").inner_text().startswith("Readiness brief, ")
        index = page.locator("nav.index a")
        assert index.all_inner_texts()[:4] == ["Summary", "Frameworks", "Findings", "Evidence"]
        for href in index.evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            assert page.locator(href).count() == 1, href
        assert page.locator(".fw").count() >= 1 and page.locator(".fwbar[role=img]").first.get_attribute("aria-label")
        assert page.locator("article.finding").count() == 1
        assert page.locator("article.finding a[href='/owner#END-01']").count() == 1
        # a footnote lands on its evidence note, which the page highlights with :target
        page.locator("article.finding sup a").first.click()
        target = page.evaluate("document.querySelector('.notes li:target')?.id")
        assert target and target == page.url.rsplit("#", 1)[1]
        assert page.locator(".attest .stamp").count() == 1 and "intact" in page.locator(".attest").inner_text()
        assert page.locator("aside.margin .ledger li").count() >= 1
        assert page.locator(".colophon").inner_text().count("not an audit opinion") == 1
        # the readings list is native <details>, closed by default; opened, its table fits the narrowest screen
        readings = page.locator("details.readings")
        assert readings.count() == 1 and readings.locator("summary").inner_text() == "Readings (4)"
        assert readings.evaluate("d => d.open") is False and not readings.locator("table").is_visible()
        readings.locator("summary").click()
        assert readings.evaluate("d => d.open") is True and readings.locator("tbody tr").count() == 4
        assert readings.locator("tbody tr td:last-child").all_inner_texts() == ["Oldest", "", "", "Newest"]
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.set_viewport_size({"width": 1440, "height": 900})
        readings.locator("summary").click()
        assert readings.evaluate("d => d.open") is False
        # the legend marks: each status has its own shape (the unmapped one is the dash, not stale's hatched circle)
        shapes = page.evaluate("[...document.querySelectorAll('.counts .mk')].map(m => m.className)")
        assert len(shapes) == len(set(shapes))
        check_page(page, "admin-brief")
        check_print(page, "admin-brief")

        page.goto("/admin/audit")
        assert page.locator("h1").count() == 1
        first_table = page.evaluate("""() => { const t = document.querySelector('table.log'), s = document.querySelector('.attest');
            return !!(s.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING); }""")
        assert first_table and "audit log is intact" in page.locator(".attest").inner_text()
        assert page.locator("table.log tbody tr").count() >= 1
        assert page.locator("table.log th").all_inner_texts() == ["Time (UTC)", "Actor", "Action", "Object"]
        page.set_viewport_size({"width": 390, "height": 844})                       # rows stack below 768px
        assert page.evaluate("getComputedStyle(document.querySelector('table.log tbody tr')).display") == "block"
        assert page.evaluate("getComputedStyle(document.querySelector('table.log td')).display") == "grid"
        page.set_viewport_size({"width": 1440, "height": 900})
        check_page(page, "admin-audit")
        check_print(page, "admin-audit")
    finally:
        if not had_git and git_dir.exists():              # the history made above goes too
            shutil.rmtree(git_dir, onerror=lambda f, p, e: (os.chmod(p, stat.S_IWRITE), f(p)))
            if latest_before is not None:
                latest.write_bytes(latest_before)         # the client's own status snapshot, as found
            else:
                latest.unlink(missing_ok=True)
                if not had_status_dir:
                    try:
                        status_dir.rmdir()                # only the directory this test made, and only when it is empty
                    except OSError:
                        pass
        manifest.write_bytes(before)                      # leave the shared client as it was found
        for f in (store.root / "files").glob("*"):
            if f.name not in known:
                f.unlink()


# ---------------------------------------------------------------------------------------------- admin: people, approvals, reviews, vendors, requests
def test_admin_pages_ui(page):
    """People (add, then the two-step revoke), policy approvals, access review campaigns, vendors and trust requests as
    the admin; the reviewer's list and decision page as an owner. Data is created through the real forms where there is
    a form, and everything is removed afterwards so the shared client is left as found."""
    import hashlib
    from trustkit.evidence import EvidenceStore
    from trustportal.core import Portal
    srv = page.ui_server
    cdir = srv.client_dir
    store = EvidenceStore(cdir)
    manifest = store.manifest
    before = manifest.read_bytes() if manifest.exists() else b""
    known = {f.name for f in (store.root / "files").glob("*")} if (store.root / "files").exists() else set()
    docs = cdir / "trustcenter" / "docs"
    # what was there before: the test removes only what it created itself (by id, path and address), never a whole table or directory it found
    had = {name: (cdir / name).exists() for name in ("campaigns", "datasets", "trustcenter")}
    had_docs = docs.exists()
    files_before = _files(cdir / "campaigns") | _files(cdir / "datasets")
    dirs_before = {p for p in list((cdir / "campaigns").rglob("*")) + list((cdir / "datasets").rglob("*")) if p.is_dir()} if (had["campaigns"] or had["datasets"]) else set()
    requests_before, invites_before = _ids(srv, "access_requests"), _ids(srv, "vendor_invites")
    people = ("ui-nia@example.com", "ui-vendor@example.com", "pat@prospect.example.com", "quinn@prospect.example.com",
              "robin@prospect.example.com")                           # the three requesters become guests when approved
    emails_before = _ids(srv, "users", "email")
    new_people = tuple(e for e in people if e not in emails_before)

    def stacked(sel_row="table.tbl tbody tr", sel_cell="table.tbl td"):
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate(f"getComputedStyle(document.querySelector('{sel_row}')).display") == "block"
        assert page.evaluate(f"getComputedStyle(document.querySelector('{sel_cell}')).display") == "block"       # label above its value: cells hold several lines
        assert page.locator("table.tbl thead").evaluate("el => el.getBoundingClientRect().width <= 1")      # visually hidden header
        page.set_viewport_size({"width": 1440, "height": 900})

    try:
        signed_in(page, "admin")

        # --- people: add through the form, see the invitation, revoke with two deliberate clicks
        page.goto("/admin/users")
        assert page.locator("h1").count() == 1 and "have access" in page.locator("h1").inner_text()
        page.fill("#f-email", "ui-nia@example.com")
        page.fill("#f-name", "Nia New")
        page.select_option("#f-role", "employee")
        page.click("form[action='/admin/users'] button[type=submit]")
        page.wait_for_url("**/admin/users")
        assert "saved as employee" in page.locator("main [role='status']").inner_text()
        assert page.locator("main [role='status']").evaluate("el => !!el.closest('section#add')")      # flash beside the form
        row = page.locator("table.tbl tbody tr", has_text="Nia New")
        assert row.count() == 1 and "Invited" in row.inner_text()
        assert page.locator("table.tbl tbody tr", has_text="(you)").locator("details.confirm").count() == 0     # nobody revokes themselves here
        details = row.locator("details.confirm")
        assert details.evaluate("d => d.open") is False
        assert not details.locator("form button").is_visible()                                          # not one click away
        tbl = page.evaluate("""() => { const t = document.querySelector('table.tbl'), th = t.querySelector('th'), td = t.querySelector('td'), c = getComputedStyle;
            return {collapse: c(t).borderCollapse, wide: t.getBoundingClientRect().width / t.parentElement.getBoundingClientRect().width,
                    head: c(th).borderBottomStyle, pad: c(td).paddingTop, rule: c(td).borderBottomStyle}; }""")
        assert tbl["collapse"] == "collapse" and tbl["wide"] > 0.99 and tbl["head"] == "solid" and tbl["rule"] == "solid" and tbl["pad"] == "10px", tbl
        stacked()
        check_page(page, "admin-people")
        details.locator("summary").click()
        assert details.locator("form button").is_visible() and "Revoke Nia New's access" in details.locator("form button").inner_text()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.set_viewport_size({"width": 1440, "height": 900})
        details.locator("form button").click()
        page.wait_for_url("**/admin/users")
        assert page.locator("main [role='status']").inner_text().strip() == "Access revoked."
        assert "Revoked" in page.locator("table.tbl tbody tr", has_text="Nia New").inner_text()
        assert page.locator("table.tbl tbody tr", has_text="Nia New").locator("details.confirm").count() == 0
        check_page(page, "admin-people-revoked")

        # --- policy approvals: the seeded client has approved and draft policies
        page.goto("/admin/policies")
        assert page.locator("h1").count() == 1 and "waiting for approval" in page.locator("h1").inner_text()
        assert page.locator("#waiting").count() == 1 and page.locator("#approved table.tbl").count() == 1
        assert page.locator("form[action='/admin/policies/record-acks']").count() == 1
        stacked("#approved table.tbl tbody tr", "#approved table.tbl td")
        check_page(page, "admin-policies")

        # --- access review campaigns: the empty state, then one created through the form
        page.goto("/admin/campaigns")
        assert "No access reviews have been started." in page.locator("h1").inner_text()
        assert page.locator("main .empty").count() >= 1
        check_page(page, "admin-campaigns-empty")
        Portal(cdir, cdir.name).write_dataset("accounts", "okta", [
            {"system": "okta", "email": "ui-ann@example.com", "username": "ann", "status": "active", "is_admin": True,
             "last_login": "2026-12-01"},
            {"system": "okta", "email": "ui-ben@example.com", "username": "ben", "status": "active"},
            {"system": "okta", "email": "owner@example.com", "username": "owner-self", "status": "active"}])
        page.goto("/admin/campaigns")
        page.select_option("#f-system", "okta")
        page.fill("#f-reviewer_role", "Head of IT")
        page.click("form[action='/admin/campaigns'] button[type=submit]")
        page.wait_for_url(re.compile(r".*/reviews/AR-okta-\d+(-\d+)?$"))
        cid = page.url.rsplit("/", 1)[1]
        assert "created with 3 accounts" in page.locator("main [role='status']").inner_text()
        page.goto("/admin/campaigns")
        assert "0 of 3 decisions made" in page.locator("h1").inner_text()
        stacked()
        check_page(page, "admin-campaigns")

        # --- vendors: empty, then one invitation through the form, then its detail page
        page.goto("/admin/vendors")
        assert "No vendor questionnaires have been sent." in page.locator("h1").inner_text()
        check_page(page, "admin-vendors-empty")
        page.fill("#f-vendor", "Example Hosting Ltd")
        page.fill("#f-email", "ui-vendor@example.com")
        page.click("form[action='/admin/vendors'] button[type=submit]")
        page.wait_for_url("**/admin/vendors")
        assert "Invitation" in page.locator("main [role='status']").inner_text()
        assert "waiting for a vendor to submit" in page.locator("h1").inner_text()
        stacked()
        check_page(page, "admin-vendors")
        page.locator("table.tbl tbody tr a").first.click()
        page.wait_for_url(re.compile(r".*/admin/vendors/\d+$"))
        assert page.locator("h1").count() == 1 and "questions answered" in page.locator("h1").inner_text()
        assert page.locator("nav.index a").count() >= 1 and page.locator("dl.qa dt").count() >= 1
        check_page(page, "admin-vendor")

        # --- trust requests: empty, then one pending + one approved + one denied
        page.goto("/admin/requests")
        assert "No one has asked for documents yet." in page.locator("h1").inner_text()
        check_page(page, "admin-requests-empty")
        docs.mkdir(parents=True, exist_ok=True)
        (docs / "ui-pen-test.txt").write_bytes(b"synthetic")
        did = hashlib.sha256(b"ui-pen-test.txt").hexdigest()[:12]
        for who in ("Pat Prospect", "Quinn Query", "Robin Request"):
            _db(srv, "INSERT INTO access_requests(name, company, email, doc_id, nda_sha256, requested_at) VALUES (?,?,?,?,?,?)",
                (who, "Prospect Inc", who.split()[0].lower() + "@prospect.example.com", did, "0" * 64, "2026-12-14T10:00:00+00:00"))
        page.goto("/admin/requests")
        assert "Three requests are waiting for a decision." in page.locator("h1").inner_text()
        pending = page.locator("#waiting li.req")
        assert pending.count() == 3
        first = pending.first
        assert first.locator("form[action$='/approve'] input[name='days']").input_value().isdigit()
        assert first.locator("form[action$='/approve'] label").count() == 1
        box = lambda loc: loc.bounding_box()                                                            # noqa: E731
        btn, field_, summ = (box(first.locator("form[action$='/approve'] button")), box(first.locator("form[action$='/approve'] input[name='days']")),
                             box(first.locator("details.confirm summary")))
        assert abs(btn["y"] - field_["y"]) <= 2, (btn, field_)       # approve sits level with its field
        assert abs((summ["y"] + summ["height"] / 2) - (btn["y"] + btn["height"] / 2)) <= 4, (summ, btn)    # and the deny link level with both
        deny = pending.nth(1).locator("details.confirm")
        assert deny.evaluate("d => d.open") is False and not deny.locator("form button").is_visible()
        check_page(page, "admin-requests")
        deny.locator("summary").click()
        deny.locator("form button").click()                                                              # second click
        page.wait_for_url("**/admin/requests")
        assert "denied" in page.locator("main [role='status']").inner_text()
        page.locator("#waiting li.req").first.locator("form[action$='/approve'] button").click()
        page.wait_for_url("**/admin/requests")
        assert "approved for" in page.locator("main [role='status']").inner_text()
        assert "One request is waiting for a decision." in page.locator("h1").inner_text()
        stacked("#decided table.tbl tbody tr", "#decided table.tbl td")
        check_page(page, "admin-requests-decided")

        # --- the reviewer: an owner whose role is the campaign's reviewer role
        page.context.clear_cookies()
        signed_in(page, "owner")
        page.goto("/reviews")
        assert page.locator("h1").count() == 1 and "waiting for your decision" in page.locator("h1").inner_text()
        assert page.locator("#sys-okta").count() == 1 and "0 of 3 decided" in page.locator("#sys-okta").inner_text()
        check_page(page, "reviews")
        page.goto(f"/reviews/{cid}")
        assert "0 of 3 decisions made" in page.locator("h1").inner_text()
        assert "0 of 3 decided" in page.locator("#sys-okta .sh").inner_text()
        assert page.locator(f"form[action='/reviews/{cid}/save'] input[type=radio]").count() == 4        # two accounts x keep/revoke; the owner's own row has none
        assert page.locator("fieldset.dec").count() == 2 and "your own access" in page.locator("main").inner_text()
        for r in page.locator("fieldset.dec label").all():                                               # targets of at least 44px
            assert r.bounding_box()["height"] >= 43.5
        page.locator("fieldset.dec").first.locator("input[value=keep]").check()
        page.fill("input[name^='n_']:visible >> nth=0", "Still on the team")
        page.click(f"form[action='/reviews/{cid}/save'] button[type=submit]")
        page.wait_for_url(f"**/reviews/{cid}")
        assert "1 of 3 decided" in page.locator("#sys-okta .sh").inner_text()
        assert page.locator("#sys-okta").locator("..").locator("[role='status']").count() == 1
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("getComputedStyle(document.querySelector('table.tbl tbody tr')).display") == "block"
        page.set_viewport_size({"width": 1440, "height": 900})
        check_page(page, "review")
    finally:
        manifest.write_bytes(before)
        for f in (store.root / "files").glob("*"):
            if f.name not in known:
                f.unlink()
        for f in (_files(cdir / "campaigns") | _files(cdir / "datasets")) - files_before:        # only the files this test wrote
            f.unlink(missing_ok=True)
        for root in ("campaigns", "datasets"):                                                   # and the directories it made, deepest first
            if (cdir / root).exists():
                made = sorted((p for p in (cdir / root).rglob("*") if p.is_dir() and p not in dirs_before), reverse=True)
                for d in made + ([] if had[root] else [cdir / root]):
                    try:
                        d.rmdir()
                    except OSError:
                        pass                                                                      # not empty: it holds something that was there before
        (docs / "ui-pen-test.txt").unlink(missing_ok=True)
        for d in ((docs,) if not had_docs else ()) + ((cdir / "trustcenter",) if not had["trustcenter"] else ()):
            try:
                d.rmdir()
            except OSError:
                pass
        for table, before_ids in (("access_requests", requests_before), ("vendor_invites", invites_before)):
            new_ids = _ids(srv, table) - before_ids
            if table == "vendor_invites":
                for i in new_ids:
                    _db(srv, "DELETE FROM vendor_answers WHERE invite_id=?", (i,))
            for i in new_ids:
                _db(srv, f"DELETE FROM {table} WHERE id=?", (i,))
        for e in new_people:
            _db(srv, "DELETE FROM users WHERE email=?", (e,))


# ---------------------------------------------------------------------------------------------- auditor workspace, print, vendor questionnaires
PRINT_JS = """() => {
    const KEEP = '.rq, .tbl tr, .fw, .finding, .notes li, .qa > div';       // dossier.css print: break-inside: avoid
    const cs = (sel) => { const e = document.querySelector(sel); return e ? getComputedStyle(e) : null; };
    const ph = document.querySelector('.printhead');
    return {mast: cs('header.mast').display, index: cs('nav.index') ? cs('nav.index').display : 'none',
            head: ph ? getComputedStyle(ph).display : null, headText: ph ? ph.innerText : '',
            btns: [...document.querySelectorAll('.btn')].filter(b => getComputedStyle(b).display !== 'none').length,
            noprint: [...document.querySelectorAll('.noprint, .evl td:last-child, .evl th:last-child')]
                       .filter(b => getComputedStyle(b).display !== 'none').length,
            foot: [...document.querySelectorAll('footer.foot')].filter(b => getComputedStyle(b).display !== 'none').length,
            colophon: document.querySelectorAll('.colophon').length,
            said: document.body.innerText.split('Readiness information, not an audit opinion.').length - 1,
            bg: getComputedStyle(document.body).backgroundColor, ink: cs('main h1').color,
            main: document.querySelector('main').getBoundingClientRect().width,
            sw: document.documentElement.scrollWidth, iw: window.innerWidth,
            avoid: cs(KEEP) ? cs(KEEP).breakInside : ''};      // the first block the print sheet keeps whole
}"""


def check_print(page, name: str):
    """The print stylesheet: no masthead, index or buttons, black on white in either scheme, the reading column across
    the sheet, a printed header line, blocks kept whole; no overflow at an A4-ish width. Screenshot for review."""
    page.set_viewport_size({"width": 794, "height": 1123})
    try:
        for scheme in ("light", "dark"):
            page.emulate_media(media="print", color_scheme=scheme)
            settle(page)
            r = page.evaluate(PRINT_JS)
            assert r["mast"] == "none" and r["index"] == "none" and r["btns"] == 0, r
            assert r["noprint"] == 0, r                                  # browser-only notes and Download links
            assert r["colophon"] == 1 and r["foot"] == 0 and r["said"] == 1, r     # the disclaimer once: in the printed header
            assert r["head"] == "block" and "Readiness information, not an audit opinion." in r["headText"], r
            assert r["bg"] == "rgb(255, 255, 255)" and r["ink"] == "rgb(0, 0, 0)", r
            assert r["sw"] <= r["iw"] and r["main"] >= r["iw"] - 2 * 48 - 1, r
            assert r["avoid"] in ("avoid", "avoid-page"), r
            if scheme == "light":
                page.screenshot(path=str(SHOTS / f"{name}-print.png"), full_page=True)
    finally:
        page.emulate_media(media="screen", color_scheme="light")
        page.set_viewport_size({"width": 1440, "height": 900})


def test_auditor_vendor_pages(page):
    """Auditor overview, framework matrix (with print), evidence (with print), audit requests and the expired state;
    the vendor's empty list, then a draft and a submitted questionnaire. Everything seeded is removed afterwards."""
    from trustkit import audits
    from trustkit.evidence import EvidenceStore
    from trustkit import content as tk_content
    from trustportal.core import Portal
    srv = page.ui_server
    cdir = srv.client_dir
    store = EvidenceStore(cdir)
    manifest = store.manifest
    before = manifest.read_bytes() if manifest.exists() else b""
    known = {f.name for f in (store.root / "files").glob("*")} if (store.root / "files").exists() else set()
    audits_dir = cdir / "audits"
    had_audits = audits_dir.exists()
    audit_files = _files(audits_dir)
    invites_before = _ids(srv, "vendor_invites")
    expired = "ui-aud-ended@example.com"
    now = datetime.now(timezone.utc)
    today = now.date()
    try:
        store.add_bytes(b"policy v1", name="policy.txt", now=now - timedelta(days=3),
                        meta={"source": "portal", "spec": "POL-01.M1", "method": "portal upload"})
        for days in (4, 1):
            store.add_bytes(b'{"exception_count": 1}', name="sql.devices.unencrypted.json", now=now - timedelta(days=days),
                            meta={"source": "sql", "check": "sql.devices.unencrypted", "result": "fail"})
        portal = Portal(cdir, cdir.name)
        ctx = portal.ctx()
        audits.create_audit(ctx, "UI-SOC2", "soc2-2017", "soc2-type2", "Example Audit LLP",
                            period_start=today - timedelta(days=60), period_end=today + timedelta(days=30))
        audits.add_request(ctx, "UI-SOC2", "Provide the approved information security policy", today + timedelta(days=2), ["POL-01"])
        audits.add_request(ctx, "UI-SOC2", "Provide the quarterly access review", today - timedelta(days=5), ["IAM-04"])

        signed_in(page, "auditor")
        page.goto("/auditor")
        assert page.locator("h1").count() == 1
        assert re.fullmatch(r".+: \d+ of 61 requirements have current, passing evidence\.", page.locator("h1").inner_text().strip())
        assert "Your access ends on 31 Dec 2099." in page.locator("main").inner_text()
        assert page.locator("a[href='/auditor/framework/soc2-2017']").count() >= 1
        assert "UI-SOC2" in page.locator("main").inner_text()
        check_page(page, "auditor-home")

        page.goto("/auditor/framework/soc2-2017")
        assert page.locator("h1").count() == 1 and page.locator("article.rq").count() == 61
        index = page.locator("nav.index a")
        assert index.count() >= 10
        for href in index.evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            assert page.locator(f"[id='{href[1:]}']").count() == 1, href
        assert page.locator("article.rq .status.fail").count() >= 1
        assert page.locator("ol.thread li").count() >= 1
        assert page.locator(".printhead").evaluate("e => getComputedStyle(e).display") == "none"      # print only
        assert re.search(r"Readiness: \d+(\.\d)?% of applicable requirements", page.locator(".mpct").inner_text())
        assert page.locator("ul.sps li").count() >= 61 and page.locator(".thread .rests").count() >= 1
        page.set_viewport_size({"width": 390, "height": 844})       # phones: a control's status on its own line, under its title
        below = page.evaluate("""() => [...document.querySelectorAll('.ctls .c')].slice(0, 20).every(c => {
            const t = c.querySelector('span').getBoundingClientRect(), s = c.querySelector('.status').getBoundingClientRect();
            return s.top >= t.bottom - 1 && Math.abs(s.left - c.getBoundingClientRect().left) <= 1; })""")
        assert below
        page.set_viewport_size({"width": 1440, "height": 900})
        check_page(page, "auditor-matrix")
        check_print(page, "auditor-matrix")

        page.goto("/auditor/evidence")
        rows = page.locator("table.tbl tbody tr").count()
        assert rows >= 3 and page.locator("table.tbl a[href$='/download']").count() == rows     # the three seeded, and what the client had
        # dates, short hashes, ids and Download never break inside at 1440: each is one line
        cells = page.evaluate("""() => ['.evl time', '.evl .h', '.evl .ev', '.evl td:last-child a'].map(sel => {
            const e = document.querySelector(sel), cs = getComputedStyle(e), r = e.getBoundingClientRect();
            return {sel, ws: cs.whiteSpace, wrap: cs.overflowWrap, h: r.height, lh: parseFloat(cs.lineHeight) || 0}; })""")
        for c in cells:
            assert c["ws"] == "nowrap" and c["wrap"] == "normal", c
            assert c["h"] <= (c["lh"] or c["h"]) * 1.5, c                                          # a single line box
        assert page.evaluate("document.querySelector('.evl time').getClientRects().length") == 1
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("getComputedStyle(document.querySelector('table.tbl tbody tr')).display") == "block"
        page.set_viewport_size({"width": 1440, "height": 900})
        check_page(page, "auditor-evidence")
        check_print(page, "auditor-evidence")

        page.goto("/auditor/audits")
        assert "UI-SOC2" in page.locator("h1").inner_text() and page.locator("table.tbl tbody tr").count() == 2
        check_page(page, "auditor-audits")
        check_print(page, "auditor-audits")

        # an auditor whose access window has closed: the designed 403 page, not the role wording
        Portal(cdir, cdir.name).add_user(expired, "auditor", name="Eli Ended", expires_at="2099-12-31")
        _sign_in_fresh(page, expired)
        _db(srv, "UPDATE users SET expires_at=? WHERE email=?", ("2020-01-01T00:00:00+00:00", expired))
        page.goto("/auditor")
        assert page.locator("h1").inner_text().strip() == "Your access to this portal has ended."
        assert page.locator("main form[action='/logout'] button").count() == 1
        assert page.locator("header.mast a[href='/login']").count() == 0          # no Sign in beside the body's Sign out
        check_page(page, "auditor-expired", status=403)

        # the vendor: nothing yet, then a draft and a submitted questionnaire
        page.context.clear_cookies()
        signed_in(page, "vendor")
        page.goto("/vendor")
        assert page.locator("h1").inner_text().strip() == "No questionnaires have been sent to you." and page.locator(".empty").count() == 1
        check_page(page, "vendor-list-empty")
        q = tk_content.load_questionnaires()["vendor-security-lite"]
        qs = q.all_questions()
        ids = {}
        for state in ("draft", "submitted"):
            _db(srv, "INSERT INTO vendor_invites(user_id, vendor_name, questionnaire_id, status, created_by, created_at, submitted_at) "
                     "SELECT id, 'Example Vendor Ltd', 'vendor-security-lite', ?, id, ?, ? FROM users WHERE email=?",
                (state, now.isoformat(timespec="seconds"), now.isoformat(timespec="seconds") if state == "submitted" else None,
                 srv.emails["vendor"]))
            ids[state] = max(_ids(srv, "vendor_invites"))
            for x in (qs[:5] if state == "draft" else qs):
                ans = "yes" if x.type == "yesno" else x.options[0] if x.type == "choice" else "Reviewed every quarter by the security lead."
                _db(srv, "INSERT INTO vendor_answers(invite_id, question_id, answer) VALUES (?,?,?)", (ids[state], x.id, ans))
        page.goto("/vendor")
        assert page.locator("table.tbl tbody tr").count() == 2
        check_page(page, "vendor-list")
        page.goto(f"/vendor/{ids['draft']}")
        assert page.locator("h1").inner_text().strip() == f"You have answered 5 of {len(qs)} questions."
        assert page.locator("form fieldset legend").count() == len(q.sections)
        for x in qs[:3]:
            assert page.locator(f"label[for='q-{x.id}']").count() == 1
        # the textarea is styled by .field textarea itself (as .field select is), not by the legacy neutral block
        ta, sel = (page.evaluate(f"""() => {{ const cs = getComputedStyle(document.querySelector('.field {t}'));
            return [cs.borderTopWidth, cs.borderTopColor, cs.borderRadius, cs.minHeight, cs.paddingLeft]; }}""")
                   for t in ("textarea", "select"))
        assert ta[:3] == sel[:3] and ta[3] == "120px" and ta[4] == sel[4], (ta, sel)
        page.focus(".field textarea")
        assert page.evaluate("getComputedStyle(document.querySelector('.field textarea')).outlineStyle") == "solid"
        page.evaluate("document.activeElement.blur()")
        check_page(page, "vendor-form")
        page.goto(f"/vendor/{ids['submitted']}")
        assert "You submitted this questionnaire" in page.locator("h1").inner_text()
        assert page.locator("main textarea, main select").count() == 0 and page.locator("dl.qa dt").count() == len(qs)
        check_page(page, "vendor-form-locked")
    finally:
        manifest.write_bytes(before)
        for f in (store.root / "files").glob("*"):
            if f.name not in known:
                f.unlink()
        for f in _files(audits_dir) - audit_files:
            f.unlink(missing_ok=True)
        if not had_audits and audits_dir.exists():
            try:
                audits_dir.rmdir()
            except OSError:
                pass
        for i in _ids(srv, "vendor_invites") - invites_before:
            _db(srv, "DELETE FROM vendor_answers WHERE invite_id=?", (i,))
            _db(srv, "DELETE FROM vendor_invites WHERE id=?", (i,))
        for table in ("sessions", "login_codes"):
            _db(srv, f"DELETE FROM {table} WHERE user_id IN (SELECT id FROM users WHERE email=?)", (expired,))
        _db(srv, "DELETE FROM users WHERE email=?", (expired,))


# ---------------------------------------------------------------------------------------------- public trust center
HOSTILE_DOC = "Pen test <script>alert(1)</script> summary"       # a document title is client-supplied text: it stays text
DISCLAIMER = "Readiness information, not an audit opinion."


class _TrustDocs:
    """Publish one public and one gated document in the shared client for the length of a test, then remove exactly
    what was added (files, the index, the folders if they were made here)."""

    def __init__(self, srv):
        import hashlib
        self.root = srv.client_dir / "trustcenter"
        self.docs = self.root / "docs"
        self.files = {"ui-tc-whitepaper.pdf": b"%PDF-1.4 synthetic", "ui-tc-pentest.txt": b"synthetic"}
        self.gated = hashlib.sha256(b"ui-tc-pentest.txt").hexdigest()[:12]

    def __enter__(self):
        self.had_root, self.had_docs = self.root.exists(), self.docs.exists()
        self.index = self.docs / "index.yaml"
        self.index_before = self.index.read_bytes() if self.index.exists() else None
        self.docs.mkdir(parents=True, exist_ok=True)
        for name, data in self.files.items():
            (self.docs / name).write_bytes(data)
        self.index.write_text(json.dumps([{"file": "ui-tc-whitepaper.pdf", "title": "Security whitepaper", "gated": False},
                                          {"file": "ui-tc-pentest.txt", "title": HOSTILE_DOC, "gated": True}]),
                              encoding="utf-8")                         # JSON is YAML: content.trust_docs reads it as is
        return self

    def __exit__(self, *exc):
        for name in self.files:
            (self.docs / name).unlink(missing_ok=True)
        if self.index_before is None:
            self.index.unlink(missing_ok=True)
        else:
            self.index.write_bytes(self.index_before)
        for d, had in ((self.docs, self.had_docs), (self.root, self.had_root)):
            if not had:
                try:
                    d.rmdir()
                except OSError:
                    pass


def test_off_origin_rule():
    base = "http://127.0.0.1:5123"
    assert not off_origin(base + "/static/dossier.css", base) and not off_origin(base + "/", base)
    assert not off_origin("data:font/woff2;base64,AAAA", base)
    for url in ("https://fonts.googleapis.com/css2", "http://127.0.0.1:5124/x", "http://127.0.0.1:51234/x",
                "http://localhost:5123/x"):
        assert off_origin(url, base), url


def test_trust_center_pages(page):
    """Anonymous: the trust center, the request form (then its field errors, then a sent request); the guest's
    downloads, empty and then with an approved document. Requests and grants made here are removed afterwards."""
    srv = page.ui_server
    requester = "ui-tc-req@prospect.example.com"
    requests_before = _ids(srv, "access_requests")
    with _TrustDocs(srv) as docs:
        try:
            page.goto("/")
            assert page.locator("h1").count() == 1 and page.locator("h1 b, header.mast .mark b").count() == 0
            main = page.locator("main")
            assert HOSTILE_DOC in main.inner_text() and page.locator("script:not([src])").count() == 0     # text, not markup
            assert "program in progress" in main.inner_text()                  # framework status in words, nothing finer
            primary = page.locator("a.btn-primary, button.btn-primary")
            assert primary.count() == 1 and primary.inner_text().strip() == "Request access"
            assert page.locator("img, picture, video, canvas").count() == 0     # no photographs
            assert page.content().count(DISCLAIMER) == 1
            assert page.locator(f"main a[href='/request-access?doc={docs.gated}']").count() >= 1
            check_page(page, "trust-home")

            primary.click()
            page.wait_for_url(f"**/request-access?doc={docs.gated}")
            assert page.locator("h1").count() == 1 and HOSTILE_DOC in page.locator("main").inner_text()
            for name in ("name", "company", "email", "accept"):
                assert page.locator(f"label[for='f-{name}']").count() == 1, name
            assert page.locator("[aria-invalid]").count() == 0
            check_page(page, "trust-request")

            # the server's own check (the browser's `required` would stop an empty form first): errors at each field
            page.locator("form[action='/request-access']").evaluate("f => { f.noValidate = true; }")
            page.fill("#f-company", "Prospect Inc")
            page.fill("#f-email", "not-an-address")
            page.click("form[action='/request-access'] button[type=submit]")
            page.wait_for_load_state("networkidle")
            assert page.locator("[aria-invalid='true']").count() == 3
            summary = page.locator("main .err")
            assert summary.count() == 1 and summary.locator("a").count() == 3
            assert page.locator("#f-company").input_value() == "Prospect Inc"
            check_page(page, "trust-request-error", status=400)

            page.fill("#f-name", "Uma Requester")
            page.fill("#f-email", requester)
            page.check("#f-accept")
            page.click("form[action='/request-access'] button[type=submit]")
            page.wait_for_load_state("networkidle")
            assert "Request received" in page.locator("h1").inner_text()
            assert page.locator("main a[href='/']").count() >= 1
            check_page(page, "trust-requested")

            signed_in(page, "guest")
            page.goto("/trust/downloads")
            assert page.locator("h1").count() == 1 and page.locator("main .empty").count() == 1
            assert page.locator("main a[href^='/trust/download/']").count() == 0
            check_page(page, "trust-downloads-empty")
            _db(srv, "INSERT INTO access_requests(name, company, email, doc_id, nda_sha256, requested_at, status, expires_at) "
                     "VALUES (?,?,?,?,?,?,?,?)", ("Gus Guest", "Example Buyer", srv.emails["guest"], docs.gated, "0" * 64,
                                                 "2026-12-14T10:00:00+00:00", "approved", "2099-12-31T00:00:00+00:00"))
            page.goto("/trust/downloads")
            link = page.locator(f"main a[href='/trust/download/{docs.gated}']")
            assert link.count() == 1 and HOSTILE_DOC in page.locator("main").inner_text()
            check_page(page, "trust-downloads")
        finally:
            for i in _ids(srv, "access_requests") - requests_before:
                _db(srv, "DELETE FROM access_requests WHERE id=?", (i,))


# ---------------------------------------------------------------------------------------------- budgets and no-JS proof
STATIC_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "src", "trustportal", "static")


def test_budgets(page, browser):
    """What a browser actually downloads, from its own network log, on three representative pages (anonymous sign-in,
    the public trust center, the auditor matrix: the one that also sets evidence ids in Plex Mono), each in a fresh
    context so nothing comes from the cache: CSS under 14 KB gzip and 64 KB raw, own JavaScript under 5 KB, fonts under
    120 KB, and not one request off the portal's loopback origin."""
    import glob
    srv = page.ui_server
    own_js = [f for f in glob.glob(os.path.join(STATIC_DIR, "**", "*.js"), recursive=True)
              if os.sep + "vendor" + os.sep not in f and "/vendor/" not in f.replace(os.sep, "/")]
    assert own_js and sum(os.path.getsize(f) for f in own_js) < 5 * 1024, own_js
    signed_in(page, "auditor")
    auditor = page.context.cookies()
    report = {}
    with _TrustDocs(srv):
        for path, cookies in (("/login", []), ("/", []), ("/auditor/framework/soc2-2017", auditor)):
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, base_url=srv.base, reduced_motion="reduce")
            try:
                if cookies:
                    ctx.add_cookies(cookies)
                pg = ctx.new_page()
                seen = []
                pg.on("request", lambda r: seen.append(r))
                pg.goto(path)
                pg.wait_for_load_state("networkidle")
                settle(pg)
                assert pg.url.endswith(path), (path, pg.url)
                off = [r.url for r in seen if off_origin(r.url, srv.base)]
                assert not off, (path, off)
                css = [r for r in seen if r.url.endswith("/static/dossier.css")]
                assert len(css) == 1, (path, [r.url for r in seen])
                resp = css[0].response()
                raw, wire = len(resp.body()), css[0].sizes()["responseBodySize"]
                assert resp.headers.get("content-encoding") == "gzip", path
                assert raw < 64 * 1024 and wire < 14 * 1024, (path, raw, wire)
                fonts = {r.url.rsplit("/", 1)[1]: len(r.response().body()) for r in seen if r.resource_type == "font"}
                assert fonts and sum(fonts.values()) < 120 * 1024, (path, fonts)
                js = {r.url.rsplit("/", 1)[1]: len(r.response().body()) for r in seen
                      if r.resource_type == "script" and "/static/vendor/" not in r.url}
                assert sum(js.values()) < 5 * 1024, (path, js)
                report[path] = {"requests": len(seen), "css_raw": raw, "css_gzip": wire, "fonts": sum(fonts.values()),
                                "font_files": sorted(fonts), "own_js": sum(js.values())}
            finally:
                ctx.close()
    print("budgets", json.dumps(report))


def test_no_js(page, browser):
    """JavaScript off: an employee signs in end to end (the emailed code read from the outbox as the harness does),
    opens Your tasks, opens the policy and acknowledges it; the administrator then records the acknowledgement as
    evidence, also without JavaScript. The shared client is restored afterwards."""
    from trustkit.evidence import EvidenceStore
    srv = page.ui_server
    cdir = srv.client_dir
    email = "ui-nojs@example.com"
    srv.add_user(email, "employee", "Noor Noscript")
    store = EvidenceStore(cdir)
    manifest = store.manifest
    before = manifest.read_bytes() if manifest.exists() else b""
    known = {f.name for f in (store.root / "files").glob("*")} if (store.root / "files").exists() else set()
    ack_log = cdir / "policies" / "acknowledgements.jsonl"
    ack_before = ack_log.read_bytes() if ack_log.exists() else None
    signed_in(page, "admin")                     # the authenticator step is scripted with JS on; its cookie is reused below
    admin = [c for c in page.context.cookies() if c["name"].endswith("session")]
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, base_url=srv.base, java_script_enabled=False)
    try:
        pg = ctx.new_page()
        pg.goto("/login")
        pg.fill('form[action="/login/email"] input[name="email"]', email)
        srv.mark_outbox()
        pg.click('form[action="/login/email"] button[type="submit"]')
        pg.wait_for_url("**/login/code")
        pg.fill('input[name="code"]', srv.emailed_code(email))
        pg.click('form[action="/login/code"] button[type="submit"]')
        pg.wait_for_url("**/tasks")
        assert pg.locator("h1").count() == 1
        task = pg.locator("ol.tasks a.btn-primary[href='/policies/POL-103']")
        assert task.count() == 1
        task.click()
        pg.wait_for_url("**/policies/POL-103")
        pg.click("form[action$='/ack'] button.btn-primary")
        pg.wait_for_url("**/policies")
        assert "Acknowledged" in pg.locator("main [role='status']").inner_text()
        db = sqlite3.connect(srv.db_path(), timeout=30)
        try:
            acks = db.execute("SELECT COUNT(*) FROM policy_acks a JOIN users u ON u.id=a.user_id "
                              "WHERE u.email=? AND a.policy_id='POL-103'", (email,)).fetchone()[0]
            logged = db.execute("SELECT COUNT(*) FROM audit_log l JOIN users u ON u.id=l.actor_user_id "
                                "WHERE u.email=? AND l.action='policy.ack'", (email,)).fetchone()[0]
        finally:
            db.close()
        assert acks == 1 and logged == 1
        pg.goto("/tasks")
        assert pg.locator("ol.tasks a[href='/policies/POL-103']").count() == 0      # done: no longer a task

        ctx.clear_cookies()
        ctx.add_cookies(admin)
        pg.goto("/admin/policies")
        n = len(store.entries())
        pg.click("form[action='/admin/policies/record-acks'] button[type=submit]")
        pg.wait_for_url("**/admin/policies")
        assert "recorded for POL-01.M2" in pg.locator("main [role='status']").inner_text()
        new = store.entries()[n:]
        assert any(e.get("spec") == "POL-01.M2" for e in new), new                 # the evidence was written
        assert ack_log.exists() and email not in ack_log.read_text(encoding="utf-8")   # person ids only

        # sign-in itself: the email step and a wrong code show their states without JavaScript
        ctx.clear_cookies()
        pg.goto("/login")
        pg.fill('form[action="/login/email"] input[name="email"]', email)
        srv.mark_outbox()
        pg.click('form[action="/login/email"] button[type="submit"]')
        pg.wait_for_url("**/login/code")
        real = srv.emailed_code(email)
        pg.fill('input[name="code"]', "000000" if real != "000000" else "111111")
        pg.click('form[action="/login/code"] button[type="submit"]')
        pg.wait_for_load_state("load")
        assert pg.locator('input[name="code"][aria-invalid="true"]').count() == 1
        pg.fill('input[name="code"]', real)
        pg.click('form[action="/login/code"] button[type="submit"]')
        pg.wait_for_url("**/tasks")
        del real
    finally:
        ctx.close()
        manifest.write_bytes(before)
        for f in (store.root / "files").glob("*"):
            if f.name not in known:
                f.unlink()
        if ack_before is None:
            ack_log.unlink(missing_ok=True)
        else:
            ack_log.write_bytes(ack_before)
        for table in ("sessions", "login_codes", "policy_acks"):
            _db(srv, f"DELETE FROM {table} WHERE user_id IN (SELECT id FROM users WHERE email=?)", (email,))
        _db(srv, "DELETE FROM users WHERE email=?", (email,))
