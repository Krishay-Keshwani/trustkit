"""Request plumbing: templates, session/CSRF/role dependencies, ASGI middleware."""
from __future__ import annotations

import hmac
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt
from markupsafe import Markup
from starlette.datastructures import FormData, MutableHeaders

from . import sessions
from .core import Portal

PKG = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(PKG / "templates"))
_md = MarkdownIt("js-default").enable("table")      # raw HTML disabled; javascript: links rejected


def md_parse(text: str) -> list:
    """markdown-it tokens for `text` (the same parser as md_html), for callers that adjust them before rendering."""
    return _md.parse(text)


def md_render(tokens: list) -> Markup:
    return Markup(_md.renderer.render(tokens, _md.options, {}))


def md_html(text: str) -> Markup:
    return Markup(_md.render(text))


templates.env.filters["md"] = md_html
log = logging.getLogger("trustportal.web")
# The 403 detail for a signed-in person whose access was revoked or whose window closed. error.html and base.html key on
# it (the "access ended" page: Sign out, no Sign in), so it is one constant, not a repeated literal.
ACCESS_ENDED = "access revoked or expired"


# Template globals import views/auth lazily: both import this module, so a top-level import would be a cycle.
def _nav_links(role):
    from .views import nav_links
    return nav_links(role)


def _nav_current(role, path):
    from .views import nav_current
    return nav_current(role, path)


def _nav_counts(request) -> dict:
    """Open-item counts for the masthead; a failure here must never break the page being rendered."""
    try:
        from .views import nav_counts
        return nav_counts(request)
    except Exception as exc:        # noqa: BLE001 - navigation is decoration
        log.warning("nav counts unavailable: %s", type(exc).__name__)
        return {}


def _home_for(role):
    from .auth import home_for
    return home_for(role) if role else "/login"


templates.env.globals.update(nav_links=_nav_links, nav_current=_nav_current, nav_counts=_nav_counts, home_for=_home_for)
templates.env.globals["ACCESS_ENDED"] = ACCESS_ENDED


class NeedLogin(Exception):
    pass


def portal_of(request: Request) -> Portal:
    return request.app.state.portal


def client_ip(request: Request) -> str:
    p = portal_of(request)
    hdr = p.cfg.client_ip_header
    if hdr:
        v = request.headers.get(hdr, "").split(",")[0].strip()
        if v:
            return v
    return request.client.host if request.client else "unknown"


# ------------------------------------------------------------------ sessions
def get_session(request: Request) -> sessions.Session | None:
    if not hasattr(request.state, "_sess"):
        p = portal_of(request)
        request.state._sess = sessions.load(p, request.cookies.get(sessions.cookie_name(p)))
    return request.state._sess


def cookie_header(portal: Portal, name: str, value: str, max_age: int, *, samesite: str = "Lax", path: str = "/") -> str:
    parts = [f"{name}={value}", f"Path={path}", f"Max-Age={max_age}", "HttpOnly", f"SameSite={samesite}"]
    if portal.cfg.cookie_secure or samesite == "None":
        parts.append("Secure")
    return "; ".join(parts)


def _queue_cookie(request: Request, header: str) -> None:
    request.scope.setdefault("state", {}).setdefault("set_cookies", []).append(header)


def start_session(request: Request, *, user_id: int | None = None, pending_user_id: int | None = None,
                  stage: str = "anon") -> sessions.Session:
    """Create a fresh session (rotating any old one) and queue its cookie."""
    p = portal_of(request)
    old = get_session(request)
    if old:
        sessions.destroy(p, old.sid_hash)
    value, sess = sessions.create(p, user_id=user_id, pending_user_id=pending_user_id, stage=stage)
    _queue_cookie(request, cookie_header(p, sessions.cookie_name(p), value, p.cfg.session_hours * 3600))
    request.state._sess = sess
    return sess


def ensure_session(request: Request) -> sessions.Session:
    return get_session(request) or start_session(request)


def end_session(request: Request) -> None:
    p = portal_of(request)
    s = get_session(request)
    if s:
        sessions.destroy(p, s.sid_hash)
    _queue_cookie(request, cookie_header(p, sessions.cookie_name(p), "", 0))
    request.state._sess = None


# ------------------------------------------------------------------ auth dependencies
@dataclass
class Auth:
    user: dict
    session: sessions.Session

    @property
    def role(self) -> str:
        return self.user["role"]

    @property
    def uid(self) -> int:
        return self.user["id"]


def auth_optional(request: Request) -> Auth | None:
    p = portal_of(request)
    s = get_session(request)
    if not s or s.stage != "active" or not s.user_id:
        return None
    u = p.user_by_id(s.user_id)
    if not u:
        return None
    if not p.user_active(u):
        raise HTTPException(403, ACCESS_ENDED)
    return Auth(u, s)


def require(*roles: str):
    def dep(request: Request) -> Auth:
        a = auth_optional(request)
        if a is None:
            raise NeedLogin()
        if roles and a.role not in roles:
            raise HTTPException(403, "your role cannot access this page")
        request.state.auth = a
        return a
    return dep


async def post_form(request: Request) -> FormData:
    """Parse the form body and enforce the per-session CSRF token. Used by every POST route."""
    form = await request.form()
    s = get_session(request)
    token = str(form.get("csrf", ""))
    if not s or not token or not hmac.compare_digest(token, s.csrf):
        raise HTTPException(403, "CSRF token missing or invalid")
    return form


# ------------------------------------------------------------------ rendering
def render(request: Request, name: str, status_code: int = 200, forms: bool = False, **ctx) -> HTMLResponse:
    p = portal_of(request)
    sess = ensure_session(request) if forms else get_session(request)
    auth = None
    try:
        auth = auth_optional(request)
    except HTTPException:
        pass
    if auth is not None:
        request.state.auth = auth        # lets nav_counts work on pages that use auth_optional (and on error pages)
    flash = sessions.pop_flash(p, sess) if sess else None
    c = p.ctx()
    base = {"request": request, "csrf": sess.csrf if sess else "", "auth": auth, "flash": flash,
            "client_name": c.program.name, "slug": p.slug, "status_code": status_code}
    return templates.TemplateResponse(request, name, {**base, **ctx}, status_code=status_code)


def redirect(request: Request, url: str, flash: str | None = None) -> RedirectResponse:
    if flash:
        s = get_session(request) or ensure_session(request)
        sessions.set_flash(portal_of(request), s, flash)
    return RedirectResponse(url, status_code=303)


# ------------------------------------------------------------------ ASGI middleware
CSP = "default-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"


def apply_security_headers(h: MutableHeaders, *, secure: bool, static: bool = False) -> None:
    """The one list of security headers. SecurityMiddleware uses it, and so does the 500 handler (Starlette runs
    that outside the middleware stack, so its response would otherwise go out bare)."""
    h.setdefault("Content-Security-Policy", CSP)
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "no-referrer")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if not static:
        h.setdefault("Cache-Control", "no-store")
    if secure:
        h.setdefault("Strict-Transport-Security", "max-age=31536000")


class SecurityMiddleware:
    """Security headers + queued Set-Cookie headers (pure ASGI so it never buffers bodies)."""

    def __init__(self, app, secure: bool):
        self.app, self.secure = app, secure

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        scope.setdefault("state", {})
        static = scope["path"].startswith("/static/")

        async def wrapped(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                apply_security_headers(h, secure=self.secure, static=static)
                for c in scope["state"].get("set_cookies", []):
                    h.append("Set-Cookie", c)
            await send(message)

        await self.app(scope, receive, wrapped)


class BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    """413 for oversized request bodies (declared or streamed). /api/ingest enforces its own limit."""

    def __init__(self, app, limit: int):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith("/api/ingest/"):
            return await self.app(scope, receive, send)
        declared = dict(scope["headers"]).get(b"content-length")
        started = False

        async def respond():
            await send({"type": "http.response.start", "status": 413,
                        "headers": [(b"content-type", b"text/plain"), (b"connection", b"close")]})
            await send({"type": "http.response.body", "body": b"request body too large"})

        if declared and declared.isdigit() and int(declared) > self.limit:
            return await respond()
        seen = 0

        async def counting_receive():
            nonlocal seen
            m = await receive()
            if m["type"] == "http.request":
                seen += len(m.get("body", b""))
                if seen > self.limit:
                    raise BodyTooLarge()
            return m

        async def tracking_send(m):
            nonlocal started
            started = started or m["type"] == "http.response.start"
            await send(m)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except BodyTooLarge:
            if not started:
                await respond()
