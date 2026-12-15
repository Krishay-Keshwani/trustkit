import hashlib
import hmac
import json
import logging
import re
import subprocess
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from trustkit.cli import main
from trustportal.app import create_app
from trustportal.config import ApiConfig, MailerConfig, OIDCConfig, PortalConfig, SmtpConfig
from trustportal.mailer import FileMailer, SmtpMailer


def ev(env):
    return env.portal.ctx().store.entries()


# ------------------------------------------------------------------ OIDC (authlib)
ISSUER = "https://idp.example.test"


def _oidc_env(env, monkeypatch, email="olivia@example.com", nonce_override=None, role="owner"):
    from joserfc import jwt as jjwt
    from joserfc.jwk import RSAKey
    monkeypatch.setenv("TEST_OIDC_ID", "client-123")
    monkeypatch.setenv("TEST_OIDC_SECRET", "synthetic-oidc-client-secret")
    env.rebuild(PortalConfig(base_url="https://portal.example.test",
                             oidc=OIDCConfig(issuer=ISSUER, client_id_env="TEST_OIDC_ID", client_secret_env="TEST_OIDC_SECRET")))
    env.add(email, role, owner_roles=["x"])
    key = RSAKey.generate_key(2048, parameters={"kid": "k1"})
    state = {"nonce": None, "token_requests": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                                             "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks"})
        if path == "/jwks":
            return httpx.Response(200, json={"keys": [key.as_dict(private=False)]})
        if path == "/token":
            form = parse_qs(request.content.decode())
            state["token_requests"].append(form)
            import time
            claims = {"iss": ISSUER, "aud": "client-123", "sub": "u1", "email": email, "email_verified": True,
                      "nonce": nonce_override or state["nonce"], "exp": int(time.time()) + 300, "iat": int(time.time())}
            return httpx.Response(200, json={"access_token": "at", "token_type": "Bearer",
                                             "id_token": jjwt.encode({"alg": "RS256", "kid": "k1"}, claims, key)})
        return httpx.Response(404)

    env.portal.oidc_transport = httpx.MockTransport(handler)
    return state


def _start(env, c, state):
    r = c.get("/login/oidc")
    assert r.status_code == 303
    loc = urlparse(r.headers["location"])
    q = parse_qs(loc.query)
    state["nonce"] = q["nonce"][0]
    return loc, q


def test_oidc_button_hidden_without_env_vars(env, monkeypatch):
    env.rebuild(PortalConfig(oidc=OIDCConfig(issuer=ISSUER, client_id_env="NOPE_ID", client_secret_env="NOPE_SECRET")))
    assert "/login/oidc" not in env.client().get("/login").text
    assert env.client().get("/login/oidc").status_code == 404


def test_oidc_login_success_with_pkce_form_post(env, monkeypatch):
    st = _oidc_env(env, monkeypatch)
    c = env.client()
    assert "Sign in with your company account" in c.get("/login").text
    loc, q = _start(env, c, st)
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == f"{ISSUER}/authorize"
    assert q["response_mode"] == ["form_post"] and q["code_challenge_method"] == ["S256"] and q["client_id"] == ["client-123"]
    assert q["redirect_uri"] == ["https://portal.example.test/login/oidc/callback"]
    r = c.post("/login/oidc/callback", data={"code": "authcode", "state": q["state"][0]})      # code in BODY, not URL
    assert r.status_code == 303 and r.headers["location"] == "/owner"
    assert c.get("/owner").status_code == 200
    form = st["token_requests"][0]
    assert form["code"] == ["authcode"] and form["code_verifier"] and form["grant_type"] == ["authorization_code"]
    # PKCE: challenge sent earlier matches the verifier used at the token endpoint
    import base64
    digest = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"][0].encode()).digest()).rstrip(b"=").decode()
    assert digest == q["code_challenge"][0]


def test_oidc_rejects_replay_wrong_binding_wrong_nonce_unknown_user(env, monkeypatch):
    st = _oidc_env(env, monkeypatch)
    c = env.client()
    _, q = _start(env, c, st)
    assert c.post("/login/oidc/callback", data={"code": "x", "state": "bogus"}).status_code == 403
    assert c.post("/login/oidc/callback", data={"code": "x", "state": q["state"][0]}).status_code == 303
    assert env.client().post("/login/oidc/callback", data={"code": "x", "state": q["state"][0]}).status_code == 403   # replay
    # state valid but browser lacks the binding cookie (login CSRF)
    c2 = env.client()
    _, q2 = _start(env, c2, st)
    assert env.client().post("/login/oidc/callback", data={"code": "x", "state": q2["state"][0]}).status_code == 403
    # wrong nonce in the id_token
    st2 = _oidc_env(env, monkeypatch, nonce_override="not-the-nonce")
    c3 = env.client()
    _, q3 = _start(env, c3, st2)
    assert c3.post("/login/oidc/callback", data={"code": "x", "state": q3["state"][0]}).status_code == 403
    # authenticated at the IdP but not a portal user: no auto-provisioning
    st4 = _oidc_env(env, monkeypatch, email="stranger@example.com")
    env.portal.revoke_user("stranger@example.com")
    c4 = env.client()
    _, q4 = _start(env, c4, st4)
    assert c4.post("/login/oidc/callback", data={"code": "x", "state": q4["state"][0]}).status_code == 403


def test_oidc_admin_still_needs_totp(env, monkeypatch):
    st = _oidc_env(env, monkeypatch, email="root@example.com", role="admin")
    c = env.client()
    _, q = _start(env, c, st)
    r = c.post("/login/oidc/callback", data={"code": "x", "state": q["state"][0]})
    assert r.status_code == 303 and r.headers["location"] == "/login/totp"
    assert c.get("/admin").status_code == 303


# ------------------------------------------------------------------ mailers
def test_default_mailer_writes_eml_outbox(env):
    app = create_app(env.slug)              # default FileMailer
    p = app.state.portal
    assert isinstance(p.mailer, FileMailer)
    p.add_user("alice@example.com", "employee")
    from fastapi.testclient import TestClient
    c = TestClient(app, base_url="https://testserver", follow_redirects=False)
    tok = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").text).group(1)
    c.post("/login/email", data={"email": "alice@example.com", "csrf": tok})
    files = list((env.dir / "portal" / "outbox").glob("*.eml"))
    assert len(files) == 1 and "alice" not in files[0].name
    text = files[0].read_text()
    assert "alice@example.com" in text and re.search(r"code is \d{6}", text)


def test_smtp_mailer_uses_env_var_names(monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["conn"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            sent["tls"] = True

        def login(self, u, p):
            sent["login"] = (u, p)

        def send_message(self, msg):
            sent["to"], sent["subject"] = msg["To"], msg["Subject"]

    monkeypatch.setattr("trustportal.mailer.smtplib.SMTP", FakeSMTP)
    monkeypatch.setenv("TP_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("TP_SMTP_PORT", "2525")
    monkeypatch.setenv("TP_SMTP_USER", "mailer")
    monkeypatch.setenv("TP_SMTP_PASS", "synthetic-pass")
    cfg = MailerConfig(type="smtp", from_addr="trust@example.test",
                       smtp=SmtpConfig(host_env="TP_SMTP_HOST", port_env="TP_SMTP_PORT", user_env="TP_SMTP_USER", password_env="TP_SMTP_PASS"))
    SmtpMailer(cfg).send("alice@example.com", "hi", "body")
    assert sent["conn"] == ("smtp.example.test", 2525) and sent["tls"] and sent["login"] == ("mailer", "synthetic-pass")
    assert sent["to"] == "alice@example.com"


def test_config_rejects_unknown_keys_and_literal_secrets(env):
    import yaml
    from pydantic import ValidationError
    from trustportal.config import load_config
    (env.dir / "portal").mkdir(exist_ok=True)
    (env.dir / "portal" / "config.yaml").write_text(yaml.safe_dump({"ingest_secret": "oops"}), encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(env.dir)
    (env.dir / "portal" / "config.yaml").write_text(yaml.safe_dump({"ingest_secret_env": "X", "api": {"token_env": "Y"}}), encoding="utf-8")
    assert load_config(env.dir).ingest_secret_env == "X"


# ------------------------------------------------------------------ CLI
def test_cli_user_add_list_revoke(env, capsys):
    assert main(["--no-git", "portal", "user", "add", env.slug, "boss@example.com", "--role", "admin"]) == 0
    assert main(["--no-git", "portal", "user", "add", env.slug, "aud@example.com", "--role", "auditor", "--expires", "2030-12-31"]) == 0
    assert main(["--no-git", "portal", "user", "add", env.slug, "own@example.com", "--role", "owner",
                 "--owner-roles", "People Lead, CEO"]) == 0
    capsys.readouterr()
    assert main(["--no-git", "portal", "user", "list", env.slug]) == 0
    out = capsys.readouterr().out
    assert "boss@example.com" not in out and "b***@example.com" in out                    # masked on screen
    assert "auditor" in out and "2030-12-31T23:59:59" in out and "People Lead" in out
    assert main(["--no-git", "portal", "user", "revoke", env.slug, "aud@example.com"]) == 0
    assert env.portal.user_by_email("aud@example.com")["revoked_at"]
    assert main(["--no-git", "portal", "user", "revoke", env.slug, "ghost@example.com"]) == 2
    assert main(["--no-git", "portal", "user", "add", env.slug, "bad", "--role", "admin"]) == 2
    assert env.portal.audit_verify() == []


def test_cli_audit_export_is_incremental_evidence(env, capsys):
    env.portal.audit(None, "test.one", "a")
    env.portal.audit(None, "test.two", "b")
    assert main(["--no-git", "portal", "audit-export", env.slug]) == 0
    es = [e for e in ev(env) if e.get("method") == "audit-export"]
    assert len(es) == 1 and es[0]["records"] == 2 and es[0]["audit_from"] == 1
    lines = (env.dir / "evidence" / es[0]["path"]).read_text().splitlines()
    assert [json.loads(l)["action"] for l in lines] == ["test.one", "test.two"]
    capsys.readouterr()
    assert main(["--no-git", "portal", "audit-export", env.slug]) == 0
    assert "nothing new" in capsys.readouterr().out
    env.portal.audit(None, "test.three", "c")
    assert main(["--no-git", "portal", "audit-export", env.slug]) == 0
    es = [e for e in ev(env) if e.get("method") == "audit-export"]
    assert len(es) == 2 and es[1]["audit_from"] == 3 and env.portal.ctx().store.verify() == []


def test_cli_serve_binds_loopback_only(env, monkeypatch):
    calls = []
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append(kw))
    assert main(["portal", "serve", env.slug]) == 0
    assert calls[0]["host"] == "127.0.0.1" and calls[0]["port"] == 8800
    assert main(["portal", "serve", env.slug, "--host", "0.0.0.0"]) == 2                          # refused without --allow-remote
    assert main(["portal", "serve", env.slug, "--host", "192.0.2.10"]) == 2
    assert main(["portal", "serve", env.slug, "--host", "localhost"]) == 0                        # loopback names are fine
    assert len(calls) == 2
    assert main(["portal", "serve", env.slug, "--host", "0.0.0.0", "--allow-remote"]) == 0
    (env.dir / "portal" / "config.yaml").write_text("cookie_secure: false\n", encoding="utf-8")
    assert main(["portal", "serve", env.slug, "--port", "8801"]) == 0 and calls[-1]["port"] == 8801
    assert main(["portal", "serve", env.slug, "--host", "0.0.0.0", "--allow-remote"]) == 2     # insecure cookies off-loopback


def test_cli_token_hash(monkeypatch, capsys):
    monkeypatch.setenv("TP_TOK", "abc")
    assert main(["portal", "token-hash", "--env", "TP_TOK"]) == 0
    assert capsys.readouterr().out.strip() == hashlib.sha256(b"abc").hexdigest()
    assert main(["portal", "token-hash", "--env", "TP_MISSING_NAME"]) == 2


# ------------------------------------------------------------------ git is the source of truth
def test_portal_evidence_is_committed_and_app_state_is_not(env):
    d = env.dir
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    subprocess.run(["git", "-C", str(d), "config", "user.email", "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(d), "config", "user.name", "t"], check=True)
    e = env.portal.add_manual_evidence(b"hello", name="a.txt", spec="POL-01.M1", method="t")
    log = subprocess.run(["git", "-C", str(d), "log", "--format=%s"], capture_output=True, text=True).stdout
    assert f"portal: {e['id']} POL-01.M1" in log
    files = subprocess.run(["git", "-C", str(d), "ls-files"], capture_output=True, text=True).stdout
    assert "evidence/manifest.jsonl" in files and ".gitignore" in files
    assert "portal/app.db" not in files and "session.key" not in files and "outbox" not in files


# ------------------------------------------------------------------ logging hygiene
def test_logs_never_contain_emails_codes_cookies_or_bodies(env, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("TEST_INGEST_KEY", "k-synthetic")
    env.rebuild(PortalConfig(ingest_secret_env="TEST_INGEST_KEY"))
    env.add("alice@example.com", "employee")
    c = env.login("alice@example.com")
    code = re.search(r"code is (\d{6})", env.mailer.sent[-1][2]).group(1)
    cookie = c.cookies.get("__Host-tp_session")
    body = json.dumps([{"device_id": "dev-LOGCHECK", "email": "alice@example.com"}]).encode()
    sig = "sha256=" + hmac.new(b"k-synthetic", body, hashlib.sha256).hexdigest()
    assert c.post("/api/ingest/agent/devices", content=body, headers={"X-Trust-Signature": sig}).status_code == 200
    c.post("/api/ingest/agent/devices", content=body, headers={"X-Trust-Signature": "sha256=" + "0" * 64})
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ("alice@example.com", code, cookie, "dev-LOGCHECK", sig, "k-synthetic"):
        assert secret and secret not in text
    assert "ingest accepted" in text
