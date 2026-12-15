"""Sign-in pages (Dossier): client name escaping, field-level errors, steps, session-ended notice.
Synthetic users only (example.com)."""
import re

import pyotp
import yaml

ENDED = "Your session ended. Sign in again to continue."


def _set_client_name(env, name: str) -> None:
    f = env.dir / "program.yaml"
    data = yaml.safe_load(f.read_text(encoding="utf-8"))
    data["name"] = name
    f.write_text(yaml.safe_dump(data), encoding="utf-8")


def _request_code(env, c, email: str):
    tok = env.csrf(c)
    assert c.post("/login/email", data={"email": email, "csrf": tok}).status_code == 303


def test_login_escapes_client_name(env):
    _set_client_name(env, "Demo <b>Co</b>")
    for path in ("/login", "/login/code"):
        html = env.client().get(path).text
        assert "&lt;b&gt;" in html, path
        assert "<b>Co</b>" not in html and "Demo <b>" not in html, path


def test_login_page_is_step_one_and_oidc_button_is_only_when_enabled(env):
    html = env.client().get("/login").text
    assert re.search(r'<li aria-current="step">\s*Email', html) and "Email me a sign-in code" in html
    assert 'name="email"' in html and 'action="/login/email"' in html
    assert "/login/oidc" not in html and "Your session ended" not in html


def test_login_code_error_is_at_the_field(env):
    env.add("emp@example.com", "employee")
    c = env.client()
    _request_code(env, c, "emp@example.com")
    r = c.get("/login/code")
    assert r.status_code == 200 and "aria-invalid" not in r.text
    assert re.search(r'<li aria-current="step">\s*Code', r.text)
    r = c.post("/login/code", data={"code": "000000", "csrf": env.csrf(c, "/login/code")})
    assert r.status_code == 400
    assert "That code is invalid or has expired." in r.text
    inp = re.search(r'<input[^>]*name="code"[^>]*>', r.text).group(0)
    assert 'aria-invalid="true"' in inp
    err_id = re.search(r'<p class="error" id="([^"]+)">\s*That code is invalid', r.text).group(1)
    assert err_id in re.search(r'aria-describedby="([^"]+)"', inp).group(1).split()
    assert 'autocomplete="one-time-code"' in inp and 'inputmode="numeric"' in inp


def test_totp_error_is_at_the_field_and_steps_are_truthful(env):
    env.add("adm@example.com", "admin")
    c = env.login("adm@example.com")           # enrols the authenticator
    c.post("/logout", data={"csrf": env.csrf(c, "/admin")})
    c = env.client()
    _request_code(env, c, "adm@example.com")
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    r = c.post("/login/code", data={"code": code, "csrf": env.csrf(c, "/login/code")})
    assert r.status_code == 303 and r.headers["location"] == "/login/totp"
    page = c.get("/login/totp")
    assert "Key: <code>" not in page.text                           # already enrolled: a check, not an enrolment
    assert re.search(r'<li aria-current="step">\s*Authenticator', page.text)
    r = c.post("/login/totp", data={"code": "000000", "csrf": env.csrf(c, "/login/totp")})
    assert r.status_code == 400 and "That code is not valid." in r.text
    inp = re.search(r'<input[^>]*name="code"[^>]*>', r.text).group(0)
    assert 'aria-invalid="true"' in inp and 'id="f-code-err"' in r.text and "f-code-err" in inp


def test_totp_enrol_page_keeps_key_qr_and_issuer(env):
    env.add("adm@example.com", "admin")
    c = env.client()
    _request_code(env, c, "adm@example.com")
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    c.post("/login/code", data={"code": code, "csrf": env.csrf(c, "/login/code")})
    html = c.get("/login/totp").text
    m = re.search(r"Key: <code>([A-Z2-7]+)</code>", html)
    assert m and "<svg" in html and 'class="qr"' in html and "Demo Portal Co" in html
    assert "style=" not in html                                       # CSP: no inline style attributes anywhere
    assert re.search(r'<div class="qrbox">\s*<svg[^>]*viewBox="0 0 (\d+) \1"', html)   # scalable by CSS, so the quiet zone is never cropped
    r = c.post("/login/totp", data={"code": "000000", "csrf": env.csrf(c, "/login/totp")})
    assert r.status_code == 400 and "Key: <code>" in r.text and "<svg" in r.text      # the retry keeps the enrolment
    assert pyotp.TOTP(m.group(1)).verify(pyotp.TOTP(m.group(1)).now())


def test_session_ended_notice_only_when_a_cookie_lost_its_session(env):
    env.add("emp@example.com", "employee")
    from trustportal import sessions
    name = sessions.cookie_name(env.portal)
    c = env.login("emp@example.com")
    assert c.get("/login").status_code == 200 and ENDED not in c.get("/login").text
    env.portal.db.run("DELETE FROM sessions")                             # the server forgot it; the cookie stays
    r = c.get("/policies")
    assert r.status_code == 303 and r.headers["location"] == "/login"     # unchanged behaviour
    r = c.get("/login")
    assert ENDED in r.text and 'role="status"' in r.text
    assert ENDED not in c.get("/login").text                              # shown once: the page issued a fresh session
    assert ENDED not in env.client().get("/login").text                   # a visitor with no cookie never sees it
    c2 = env.login("emp@example.com")
    c2.post("/logout", data={"csrf": env.csrf(c2, "/policies")})          # normal sign-out clears the cookie
    assert name not in c2.cookies or not c2.cookies.get(name)
    assert ENDED not in c2.get("/login").text


def test_foreign_cookie_with_bad_signature_gives_no_notice(env):
    """Cookies ignore ports: another portal on the same host may send us its own `tp_session`. Not ours: no notice."""
    from trustportal import sessions
    c = env.client()
    c.cookies.set(sessions.cookie_name(env.portal), "some-other-portals-sid.0123456789abcdef0123456789abcdef")
    r = c.get("/login")
    assert r.status_code == 200 and ENDED not in r.text
    c = env.client()
    c.cookies.set(sessions.cookie_name(env.portal), "no-dot-at-all")
    assert ENDED not in c.get("/login").text


def test_issued_here_checks_only_the_signature(env):
    from trustportal import sessions
    p = env.portal
    cookie, sess = sessions.create(p)
    assert sessions.issued_here(p, cookie)
    sessions.destroy(p, sess.sid_hash)                                    # row gone, signature still ours
    assert sessions.issued_here(p, cookie) and sessions.load(p, cookie) is None
    sid, _, sig = cookie.rpartition(".")
    assert not sessions.issued_here(p, f"{sid}.{'0' * len(sig)}")
    assert not sessions.issued_here(p, f"{sid}x.{sig}")
    assert not sessions.issued_here(p, None) and not sessions.issued_here(p, "") and not sessions.issued_here(p, "nodot")


def test_signed_cookie_whose_row_was_deleted_gives_notice(env):
    from trustportal import sessions
    cookie, sess = sessions.create(env.portal)
    sessions.destroy(env.portal, sess.sid_hash)
    c = env.client()
    c.cookies.set(sessions.cookie_name(env.portal), cookie)
    assert ENDED in c.get("/login").text


def test_email_field_is_password_manager_friendly(env):
    html = env.client().get("/login").text
    inp = re.search(r'<input[^>]*name="email"[^>]*>', html).group(0)
    assert 'type="email"' in inp and 'autocomplete="username"' in inp and 'inputmode="email"' in inp


def _admin_at_totp(env):
    env.add("adm@example.com", "admin")
    c = env.client()
    _request_code(env, c, "adm@example.com")
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    c.post("/login/code", data={"code": code, "csrf": env.csrf(c, "/login/code")})
    return c


def test_totp_steps_are_neutral_and_earlier_ones_marked_done(env):
    """The TOTP page cannot tell an email-code sign-in from a company (OIDC) one, so it must not name the first step."""
    html = _admin_at_totp(env).get("/login/totp").text
    steps = re.search(r'<ol class="steps".*?</ol>', html, re.S).group(0)
    labels = [re.sub(r"<[^>]+>", "", li).strip() for li in re.findall(r"<li[^>]*>.*?</li>", steps, re.S)]
    assert labels == ["Sign in (done)", "Authenticator", "Signed in"]
    assert '<span class="vh"> (done)</span>' in steps and "Email" not in steps and "style=" not in steps
    assert re.search(r'<li aria-current="step">\s*Authenticator', steps)
    # the email-code page marks what is behind the visitor too
    c = env.client()
    _request_code(env, c, "adm@example.com")
    steps = re.search(r'<ol class="steps".*?</ol>', c.get("/login/code").text, re.S).group(0)
    assert re.search(r'<li class="done">Email<span class="vh"> \(done\)</span></li>', steps)


def test_key_stays_one_plain_code_element(env):
    """No chunking markup inside the key: tests and the browser harness parse `Key: <code>KEY</code>`."""
    assert re.search(r"Key: <code>[A-Z2-7]{16,}</code>", _admin_at_totp(env).get("/login/totp").text)

