"""Login: email one-time code, OIDC (authlib), admin TOTP, logout."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import httpx
import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from joserfc import jwt as jose_jwt
from joserfc.jwk import KeySet

from . import sessions
from .core import Portal, normalise_email
from .web import (client_ip, cookie_header, _queue_cookie, end_session, ensure_session, get_session, portal_of,
                  post_form, redirect, render, start_session)

log = logging.getLogger("trustportal.auth")
router = APIRouter()
CODE_TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5


def _hash_code(salt: str, code: str) -> str:
    return hashlib.sha256((salt + ":" + code).encode()).hexdigest()


def issue_code(p: Portal, user: dict) -> None:
    code = f"{secrets.randbelow(10**6):06d}"
    salt = secrets.token_hex(16)
    now = p.now()
    with p.db.tx() as c:
        c.execute("UPDATE login_codes SET consumed_at=? WHERE user_id=? AND consumed_at IS NULL", (p.iso(now), user["id"]))
        c.execute("INSERT INTO login_codes(user_id, salt, code_hash, created_at, expires_at) VALUES (?,?,?,?,?)",
                  (user["id"], salt, _hash_code(salt, code), p.iso(now), p.iso(now + CODE_TTL)))
    p.mailer.send(user["email"], "Your sign-in code",
                  f"Your sign-in code is {code}. It expires in 10 minutes and works once. "
                  "If you did not request it, ignore this email.")
    p.audit(user["id"], "login.code_sent", str(user["id"]))


def check_code(p: Portal, user_id: int, code: str) -> bool:
    """Verify against the newest live code; every try (right or wrong) counts toward the 5-attempt cap."""
    now = p.iso()
    with p.db.tx() as c:
        row = c.execute("SELECT * FROM login_codes WHERE user_id=? AND consumed_at IS NULL ORDER BY id DESC LIMIT 1",
                        (user_id,)).fetchone()
        if not row or row["expires_at"] <= now or row["attempts"] >= MAX_ATTEMPTS:
            return False
        c.execute("UPDATE login_codes SET attempts=attempts+1 WHERE id=?", (row["id"],))
        ok = hmac.compare_digest(_hash_code(row["salt"], code), row["code_hash"])
        if ok:
            c.execute("UPDATE login_codes SET consumed_at=? WHERE id=?", (now, row["id"]))
        return ok


def complete_first_factor(request: Request, user: dict):
    """After email-code or OIDC: admins continue to TOTP; everyone else is signed in."""
    p = portal_of(request)
    if user["role"] == "admin":
        stage = "mfa" if user["totp_confirmed"] else "totp_enrol"
        start_session(request, pending_user_id=user["id"], stage=stage)
        return redirect(request, "/login/totp")
    return _activate(request, user)


def _activate(request: Request, user: dict):
    p = portal_of(request)
    start_session(request, user_id=user["id"], stage="active")
    p.db.run("UPDATE users SET last_login_at=? WHERE id=?", (p.iso(), user["id"]))
    p.audit(user["id"], "login.success", str(user["id"]))
    log.info("login ok user_id=%s role=%s", user["id"], user["role"])
    return redirect(request, home_for(user["role"]))


def home_for(role: str) -> str:
    return {"admin": "/admin", "owner": "/owner", "employee": "/policies", "auditor": "/auditor",
            "vendor": "/vendor", "guest": "/trust/downloads"}.get(role, "/")


# ------------------------------------------------------------------ email code
@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    p = portal_of(request)
    # a cookie this portal signed but no longer knows (expired, idle, forgotten): say so once. Sign-out clears the cookie, so no
    # notice then; a cookie another portal on this host set (cookies ignore ports) fails the signature, so no notice either.
    ended = sessions.issued_here(p, request.cookies.get(sessions.cookie_name(p))) and get_session(request) is None
    return render(request, "login.html", forms=True, oidc=oidc_enabled(p), ended=ended)


@router.post("/login/email")
def login_email(request: Request, form=Depends(post_form)):
    p = portal_of(request)
    ip, lim = client_ip(request), p.cfg.limits
    raw = str(form.get("email", ""))[:254]
    email = raw.strip().lower()
    if not p.rate_allow("code-ip", ip, lim.code_requests_per_ip) or not p.rate_allow("code-email", email, lim.code_requests_per_email):
        p.audit(None, "login.rate_limited", "code-request")
        raise HTTPException(429, "Too many sign-in requests. Try again later.")
    user = p.user_by_email(email)
    sess = get_session(request)
    if user and p.user_active(user):
        issue_code(p, user)
        sessions.set_pending(p, sess, user["id"])
    else:
        sessions.set_pending(p, sess, None)       # same response either way: no account enumeration
    return redirect(request, "/login/code")


@router.get("/login/code", response_class=HTMLResponse)
def code_page(request: Request):
    return render(request, "login_code.html", forms=True)


@router.post("/login/code")
def login_code(request: Request, form=Depends(post_form)):
    p = portal_of(request)
    sess = get_session(request)
    if not p.rate_allow("verify-ip", client_ip(request), p.cfg.limits.verify_attempts_per_ip):
        raise HTTPException(429, "Too many attempts. Try again later.")
    code = str(form.get("code", "")).strip()
    uid = sess.pending_user_id if sess and sess.stage == "anon" else None
    user = p.user_by_id(uid) if uid else None
    if user and p.user_active(user) and code.isdigit() and len(code) == 6 and check_code(p, user["id"], code):
        return complete_first_factor(request, user)
    if user:
        p.audit(user["id"], "login.code_failed", str(user["id"]))
    return render(request, "login_code.html", status_code=400, forms=True, error="That code is invalid or has expired.")


# ------------------------------------------------------------------ TOTP (admins)
def _verify_totp(p: Portal, user: dict, code: str) -> bool:
    if not user["totp_secret"] or not code.isdigit() or len(code) != 6:
        return False
    totp = pyotp.TOTP(user["totp_secret"])
    now_step = int(p.now().timestamp() // 30)
    for step in (now_step - 1, now_step, now_step + 1):
        if hmac.compare_digest(totp.generate_otp(step), code) and step > user["totp_last_step"]:   # no replay
            p.db.run("UPDATE users SET totp_last_step=?, totp_confirmed=1 WHERE id=?", (step, user["id"]))
            return True
    return False


def _pending_admin(request: Request) -> tuple[dict, str]:
    p = portal_of(request)
    s = get_session(request)
    if not s or s.stage not in ("mfa", "totp_enrol") or not s.pending_user_id:
        raise HTTPException(403, "sign in first")
    u = p.user_by_id(s.pending_user_id)
    if not u or not p.user_active(u):
        raise HTTPException(403, "access revoked or expired")
    return u, s.stage


def _enrol_view(p: Portal, u, secret: str) -> dict:
    """Provisioning URI (label = person_id, never the email) and an inline SVG QR code (CSP-safe: no image fetch)."""
    import io

    import segno
    from markupsafe import Markup
    uri = pyotp.TOTP(secret).provisioning_uri(name=u["person_id"], issuer_name=p.ctx().program.name)
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="svg", scale=6, border=4, xmldecl=False, svgns=True,
                                    svgclass="qr", lineclass=None, title="Authenticator QR code",
                                    omitsize=True)      # viewBox instead of width/height: CSS can scale it without cropping the quiet zone
    return {"secret": secret, "uri": uri, "qr": Markup(buf.getvalue().decode("utf-8"))}


@router.get("/login/totp", response_class=HTMLResponse)
def totp_page(request: Request):
    p = portal_of(request)
    u, stage = _pending_admin(request)
    if stage == "totp_enrol":
        if not u["totp_secret"] or u["totp_confirmed"]:
            secret = pyotp.random_base32()
            p.db.run("UPDATE users SET totp_secret=? WHERE id=?", (secret, u["id"]))
        else:
            secret = u["totp_secret"]
        return render(request, "login_totp.html", forms=True, enrol=True, **_enrol_view(p, u, secret))
    return render(request, "login_totp.html", forms=True, enrol=False)


@router.post("/login/totp")
def totp_submit(request: Request, form=Depends(post_form)):
    p = portal_of(request)
    u, stage = _pending_admin(request)
    if not p.rate_allow("totp-user", str(u["id"]), 10):
        raise HTTPException(429, "Too many attempts. Try again later.")
    if _verify_totp(p, u, str(form.get("code", "")).strip()):
        p.audit(u["id"], "login.totp_ok" if stage == "mfa" else "login.totp_enrolled", str(u["id"]))
        return _activate(request, p.user_by_id(u["id"]))
    p.audit(u["id"], "login.totp_failed", str(u["id"]))
    enrol = stage == "totp_enrol"
    secret = u["totp_secret"] if enrol else None
    return render(request, "login_totp.html", status_code=400, forms=True, enrol=enrol,
                  **(_enrol_view(p, u, secret) if secret else {}), error="That code is not valid.")


@router.post("/logout")
def logout(request: Request, form=Depends(post_form)):
    s = get_session(request)
    if s and s.user_id:
        portal_of(request).audit(s.user_id, "logout", str(s.user_id))
    end_session(request)
    return redirect(request, "/")


# ------------------------------------------------------------------ OIDC (authlib PKCE helpers, httpx transport)
def oidc_enabled(p: Portal) -> bool:
    import os
    o = p.cfg.oidc
    return bool(o and os.environ.get(o.client_id_env) and os.environ.get(o.client_secret_env))


def _http(p: Portal) -> httpx.Client:
    return httpx.Client(timeout=15, follow_redirects=False, transport=getattr(p, "oidc_transport", None))


def _discovery(p: Portal) -> dict:
    o = p.cfg.oidc
    with _http(p) as c:
        r = c.get(o.issuer.rstrip("/") + "/.well-known/openid-configuration")
    r.raise_for_status()
    d = r.json()
    if d.get("issuer", "").rstrip("/") != o.issuer.rstrip("/"):
        raise ValueError("issuer mismatch in discovery document")
    return d


def _redirect_uri(p: Portal) -> str:
    return p.cfg.oidc.redirect_uri or (p.cfg.base_url.rstrip("/") + "/login/oidc/callback")


@router.get("/login/oidc")
def oidc_start(request: Request):
    import os
    from authlib.common.security import generate_token
    from authlib.oauth2.rfc7636 import create_s256_code_challenge
    p = portal_of(request)
    if not oidc_enabled(p):
        raise HTTPException(404, "not found")
    if not p.rate_allow("oidc-start", client_ip(request), p.cfg.limits.code_requests_per_ip):
        raise HTTPException(429, "Too many sign-in requests. Try again later.")
    o = p.cfg.oidc
    try:
        disc = _discovery(p)
    except Exception:
        log.warning("oidc discovery failed")
        raise HTTPException(502, "identity provider unavailable")
    state, nonce, verifier, binding = (generate_token(32) for _ in range(4))
    p.db.run("INSERT INTO oidc_flows(state_hash, nonce, verifier, binding_hash, expires_at) VALUES (?,?,?,?,?)",
             (hashlib.sha256(state.encode()).hexdigest(), nonce, verifier, hashlib.sha256(binding.encode()).hexdigest(),
              p.iso(p.now() + timedelta(minutes=10))))
    params = {"response_type": "code", "client_id": os.environ[o.client_id_env], "redirect_uri": _redirect_uri(p),
              "scope": " ".join(o.scopes), "state": state, "nonce": nonce,
              "code_challenge": create_s256_code_challenge(verifier), "code_challenge_method": "S256",
              "response_mode": o.response_mode}
    resp = redirect(request, disc["authorization_endpoint"] + "?" + urlencode(params))
    # cross-site POST from the IdP (form_post) will not carry the Lax session cookie, so bind with a dedicated cookie
    resp.headers.append("Set-Cookie", cookie_header(p, "tp_oidc", binding, 600, samesite="None", path="/login/oidc"))
    return resp


def _oidc_finish(request: Request, code: str, state: str):
    import os
    p = portal_of(request)
    o = p.cfg.oidc
    deny = HTTPException(403, "sign-in was not authorised")
    if not oidc_enabled(p) or not code or not state:
        raise deny
    sh = hashlib.sha256(state.encode()).hexdigest()
    with p.db.tx() as c:                       # single use
        flow = c.execute("SELECT * FROM oidc_flows WHERE state_hash=?", (sh,)).fetchone()
        c.execute("DELETE FROM oidc_flows WHERE state_hash=?", (sh,))
    binding = request.cookies.get("tp_oidc", "")
    if (not flow or flow["expires_at"] <= p.iso()
            or not hmac.compare_digest(hashlib.sha256(binding.encode()).hexdigest(), flow["binding_hash"])):
        p.audit(None, "login.oidc_denied", "state")
        raise deny
    try:
        disc = _discovery(p)
        client_id = os.environ[o.client_id_env]
        # Token exchange (client_secret_basic + PKCE) on the same httpx client as discovery/JWKS,
        # so the flow never depends on which HTTP library authlib picks at import time.
        with _http(p) as c:
            r = c.post(disc["token_endpoint"], auth=(client_id, os.environ[o.client_secret_env]),
                       data={"grant_type": "authorization_code", "code": code,
                             "redirect_uri": _redirect_uri(p), "code_verifier": flow["verifier"]},
                       headers={"Accept": "application/json"})
            r.raise_for_status()
            tok = r.json()
            jwks = c.get(disc["jwks_uri"]).json()
        claims = jose_jwt.decode(tok["id_token"], KeySet.import_key_set(jwks),
                                 algorithms=["RS256", "PS256", "ES256"]).claims
        aud = claims.get("aud")
        if (claims.get("iss", "").rstrip("/") != o.issuer.rstrip("/") or client_id not in ([aud] if isinstance(aud, str) else aud or [])
                or float(claims.get("exp", 0)) < p.now().timestamp() or claims.get("nonce") != flow["nonce"]
                or claims.get("email_verified") is False):
            raise ValueError("claims rejected")
        email = normalise_email(str(claims.get("email", "")))
    except Exception:
        log.warning("oidc token validation failed")
        p.audit(None, "login.oidc_denied", "token")
        raise deny
    user = p.user_by_email(email)
    if not user or not p.user_active(user):
        p.audit(None, "login.oidc_denied", "unknown-user")
        raise deny
    resp = complete_first_factor(request, user)
    resp.headers.append("Set-Cookie", cookie_header(p, "tp_oidc", "", 0, samesite="None", path="/login/oidc"))
    return resp


@router.post("/login/oidc/callback")
async def oidc_callback_post(request: Request):
    from starlette.concurrency import run_in_threadpool
    form = await request.form()
    return await run_in_threadpool(_oidc_finish, request, str(form.get("code", "")), str(form.get("state", "")))


@router.get("/login/oidc/callback")
def oidc_callback_get(request: Request):
    p = portal_of(request)
    if not p.cfg.oidc or p.cfg.oidc.response_mode != "query":
        raise HTTPException(405, "method not allowed")
    return _oidc_finish(request, request.query_params.get("code", ""), request.query_params.get("state", ""))
