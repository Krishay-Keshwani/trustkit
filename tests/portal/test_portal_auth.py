import re
from datetime import datetime, timedelta, timezone

import pyotp
import pytest

from trustportal.sessions import cookie_name


def test_unauthenticated_redirects_to_login(env):
    c = env.client()
    r = c.get("/admin")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert c.get("/owner").status_code == 303


def test_security_headers(env):
    r = env.client().get("/login")
    assert r.headers["content-security-policy"].startswith("default-src 'self'")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-content-type-options"] == "nosniff"
    sc = r.headers["set-cookie"]
    assert "HttpOnly" in sc and "Secure" in sc and "SameSite=Lax" in sc and sc.startswith("__Host-tp_session=")


def test_email_code_login_for_employee(env):
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    assert c.get("/policies").status_code == 200
    assert c.get("/admin").status_code == 403           # role check from the session, server side
    assert env.portal.db.one("SELECT COUNT(*) FROM audit_log WHERE action='login.success'")[0] == 1


def test_code_is_hashed_one_time_and_not_in_url(env):
    env.add("alice@example.com", "employee")
    c = env.client()
    tok = env.csrf(c)
    r = c.post("/login/email", data={"email": "alice@example.com", "csrf": tok})
    assert r.headers["location"] == "/login/code" and "?" not in r.headers["location"]
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    row = env.portal.db.one("SELECT * FROM login_codes")
    assert code not in str(dict(row)) and len(row["code_hash"]) == 64 and row["salt"]
    tok = env.csrf(c, "/login/code")
    assert c.post("/login/code", data={"code": code, "csrf": tok}).status_code == 303
    c2 = env.client()                      # replay of a consumed code on a fresh session fails
    tok2 = env.csrf(c2)
    c2.post("/login/email", data={"email": "nobody@example.com", "csrf": tok2})
    tok2 = env.csrf(c2, "/login/code")
    assert c2.post("/login/code", data={"code": code, "csrf": tok2}).status_code == 400


def test_code_expires_after_10_minutes(env):
    now = [datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)]
    env.portal._clock = lambda: now[0]
    env.add("alice@example.com", "employee")
    c = env.client()
    tok = env.csrf(c)
    c.post("/login/email", data={"email": "alice@example.com", "csrf": tok})
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    now[0] += timedelta(minutes=10, seconds=1)
    tok = env.csrf(c, "/login/code")
    assert c.post("/login/code", data={"code": code, "csrf": tok}).status_code == 400


def test_max_five_attempts_then_correct_code_fails(env):
    env.add("alice@example.com", "employee")
    c = env.client()
    tok = env.csrf(c)
    c.post("/login/email", data={"email": "alice@example.com", "csrf": tok})
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        tok = env.csrf(c, "/login/code")
        assert c.post("/login/code", data={"code": wrong, "csrf": tok}).status_code == 400
    tok = env.csrf(c, "/login/code")
    assert c.post("/login/code", data={"code": code, "csrf": tok}).status_code == 400


def test_rate_limit_per_email_and_ip(env):
    env.add("alice@example.com", "employee")
    c = env.client()
    tok = env.csrf(c)
    codes = [c.post("/login/email", data={"email": "alice@example.com", "csrf": tok}).status_code for _ in range(7)]
    assert codes[:5] == [303] * 5 and codes[5:] == [429, 429]
    assert len(env.mailer.sent) == 5
    # per-IP limit across different addresses
    env.portal.cfg.limits.code_requests_per_ip = 3
    c2 = env.client()
    tok = env.csrf(c2)
    res = [c2.post("/login/email", data={"email": f"u{i}@example.com", "csrf": tok}).status_code for i in range(6)]
    assert 429 in res


def test_unknown_email_gets_same_response_and_no_mail(env):
    c = env.client()
    tok = env.csrf(c)
    r = c.post("/login/email", data={"email": "ghost@example.com", "csrf": tok})
    assert r.status_code == 303 and r.headers["location"] == "/login/code" and not env.mailer.sent


def test_csrf_required_on_post(env):
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    assert c.post("/logout", data={}).status_code == 403
    assert c.post("/logout", data={"csrf": "wrong"}).status_code == 403
    assert env.post(c, "/logout", page="/policies").status_code == 303
    assert c.get("/policies").status_code == 303


def test_session_fixation_rotated_on_login(env):
    env.add("alice@example.com", "employee")
    c = env.client()
    c.get("/login")
    before = c.cookies.get(cookie_name(env.portal))
    c = env.login("alice@example.com", c)
    assert c.cookies.get(cookie_name(env.portal)) != before


def test_tampered_cookie_rejected(env):
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    name = cookie_name(env.portal)
    c.cookies.set(name, c.cookies.get(name)[:-2] + "xx", domain="testserver.local")
    c.cookies.delete(name)
    c.cookies.set(name, "abc.def")
    assert c.get("/policies").status_code == 303


def test_idle_and_absolute_session_expiry(env):
    now = [datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)]
    env.portal._clock = lambda: now[0]
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    now[0] += timedelta(minutes=30)
    assert c.get("/policies").status_code == 200
    now[0] += timedelta(minutes=61)
    assert c.get("/policies").status_code == 303


def test_admin_requires_totp_enrolment_then_totp(env):
    # The portal's clock is frozen 15 s into a 30 s TOTP step, so no step boundary can fall between the codes below
    # (a replay of the same code is then the same step, and the next step is exactly 30 s later).
    t0 = datetime(2026, 12, 16, 10, 0, 15, tzinfo=timezone.utc)
    assert int(t0.timestamp()) % 30 == 15
    now = [t0]
    env.portal._clock = lambda: now[0]
    env.add("root@example.com", "admin")
    c = env.client()
    tok = env.csrf(c)
    c.post("/login/email", data={"email": "root@example.com", "csrf": tok})
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    tok = env.csrf(c, "/login/code")
    r = c.post("/login/code", data={"code": code, "csrf": tok})
    assert r.headers["location"] == "/login/totp"
    assert c.get("/admin").status_code == 303                 # first factor alone is not a session
    page = c.get("/login/totp").text
    secret = re.search(r"Key: <code>([A-Z2-7]+)</code>", page).group(1)
    tok = env.csrf(c, "/login/totp")
    assert c.post("/login/totp", data={"code": "000000", "csrf": tok}).status_code == 400
    code_now = pyotp.TOTP(secret).at(now[0])
    assert c.post("/login/totp", data={"code": code_now, "csrf": tok}).status_code == 303
    assert c.get("/admin").status_code == 200
    # next login: TOTP required (no enrolment page), and a replayed step is refused
    c2 = env.client()
    tok = env.csrf(c2)
    c2.post("/login/email", data={"email": "root@example.com", "csrf": tok})
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    tok = env.csrf(c2, "/login/code")
    assert c2.post("/login/code", data={"code": code, "csrf": tok}).headers["location"] == "/login/totp"
    assert "Key:" not in c2.get("/login/totp").text
    tok = env.csrf(c2, "/login/totp")
    assert c2.post("/login/totp", data={"code": code_now, "csrf": tok}).status_code == 400  # replay of the used step
    now[0] = t0 + timedelta(seconds=30)                                                      # the next step
    assert c2.post("/login/totp", data={"code": pyotp.TOTP(secret).at(now[0]), "csrf": tok}).status_code == 303


def test_revoked_user_gets_403_on_existing_session(env):
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    env.portal.revoke_user("alice@example.com")
    assert c.get("/policies").status_code == 403


def test_non_admin_cannot_reach_admin_pages(env):
    for role in ("owner", "employee", "auditor", "vendor"):
        env.add(f"{role}@example.com", role)
        c = env.login(f"{role}@example.com")
        for path in ("/admin", "/admin/users", "/admin/audit"):
            assert c.get(path).status_code == 403, (role, path)


def test_audit_log_is_append_only_and_chained(env):
    env.portal.audit(1, "x.y", "o1")
    env.portal.audit(1, "x.z", "o2")
    assert env.portal.audit_verify() == []
    import sqlite3
    with pytest.raises(sqlite3.DatabaseError):
        env.portal.db.run("UPDATE audit_log SET action='tamper'")
    with pytest.raises(sqlite3.DatabaseError):
        env.portal.db.run("DELETE FROM audit_log")


def test_gitignore_gets_portal_entry(env):
    assert "portal/" in (env.dir / ".gitignore").read_text().splitlines()
    from trustportal.config import ensure_gitignore
    ensure_gitignore(env.dir)
    assert (env.dir / ".gitignore").read_text().count("portal/") == 1


def test_admin_adds_and_revokes_user_via_ui(env):
    env.add("root@example.com", "admin")
    c = env.login("root@example.com")
    r = env.post(c, "/admin/users", {"email": "newbie@example.com", "role": "employee"}, page="/admin/users")
    assert r.status_code == 303 and env.portal.user_by_email("newbie@example.com")["role"] == "employee"
    uid = env.portal.user_by_email("newbie@example.com")["id"]
    env.post(c, f"/admin/users/{uid}/revoke", page="/admin/users")
    assert env.portal.user_by_email("newbie@example.com")["revoked_at"]


def test_totp_enrolment_shows_inline_qr_and_consistent_issuer(env):
    env.add("root@example.com", "admin")
    c = env.client()
    c.post("/login/email", data={"email": "root@example.com", "csrf": env.csrf(c)})
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    c.post("/login/code", data={"code": code, "csrf": env.csrf(c, "/login/code")})
    page = c.get("/login/totp").text
    assert "<svg" in page and 'class="qr"' in page                       # inline SVG: no external image, CSP-safe
    assert "data:image" not in page and "<img" not in page
    scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", page, re.S | re.I)
    assert scripts, "no script tags at all"
    assert all('src="/static/' in attrs for attrs, _ in scripts), scripts           # external /static scripts only...
    assert all(not body.strip() for _, body in scripts), scripts                    # ...never an inline body
    assert not re.search(r"\son[a-z]+\s*=", page, re.I)                             # no inline event-handler attributes
    issuer = re.search(r"issuer=([^&\"<\s]+)", page).group(1)
    assert "root@example.com" not in page                                # label is the person_id, never the email
    r = c.post("/login/totp", data={"code": "000000", "csrf": env.csrf(c, "/login/totp")})
    assert r.status_code == 400 and "<svg" in r.text
    assert re.search(r"issuer=([^&\"<\s]+)", r.text).group(1) == issuer   # same issuer after a wrong code
