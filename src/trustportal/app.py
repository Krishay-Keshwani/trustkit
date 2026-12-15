"""FastAPI application factory. One deployment serves exactly one client."""
from __future__ import annotations

import importlib
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from trustkit.client import client_dir as _client_dir

from .core import Portal
from .mailer import Mailer
from .web import PKG, BodyLimitMiddleware, NeedLogin, SecurityMiddleware, apply_security_headers, render

log = logging.getLogger("trustportal")
ROUTERS = ["auth", "admin", "owner", "tasks", "policies", "training", "access_review", "auditor", "vendor", "trustcenter", "api"]


class StaticTextGzip:
    """Gzip for text assets under /static only (.css, .js); fonts and everything else go out as stored.

    HTML is deliberately never compressed: every page carries a constant per-session CSRF token next to reflected
    text, the shape of a BREACH attack. Static files hold no secrets and nothing reflected, so they are safe to
    compress. The wrapped app (StaticFiles) keeps its headers; the security and caching headers are added around it
    by SecurityMiddleware either way. Vary: Accept-Encoding is on every css/js answer (Starlette adds it for bodies
    of at least `minimum_size` bytes)."""

    def __init__(self, app, minimum_size: int = 500):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].lower().endswith((".css", ".js")):
            return await self.gzip(scope, receive, send)
        return await self.app(scope, receive, send)


def create_app(slug: str, *, client_dir: Path | None = None, mailer: Mailer | None = None, clock=None,
               content_dir: Path | None = None, cfg=None) -> FastAPI:
    d = Path(client_dir) if client_dir else _client_dir(slug)
    if not (d / "program.yaml").exists():
        raise FileNotFoundError(f"unknown client {slug!r}: {d / 'program.yaml'} missing")
    portal = Portal(d, slug, cfg=cfg, mailer=mailer, clock=clock, content_dir=content_dir)
    app = FastAPI(title=f"Trust portal ({slug})", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.portal = portal
    app.mount("/static", StaticTextGzip(StaticFiles(directory=str(PKG / "static")), minimum_size=500), name="static")
    for name in ROUTERS:
        try:
            mod = importlib.import_module(f"trustportal.{name}")
        except ModuleNotFoundError as exc:      # pragma: no cover - during incremental development only
            if exc.name == f"trustportal.{name}":
                continue
            raise
        app.include_router(mod.router)

    @app.exception_handler(NeedLogin)
    async def _need_login(request: Request, exc: NeedLogin):
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
        try:
            return render(request, "error.html", status_code=exc.status_code, code=exc.status_code, detail=exc.detail)
        except Exception:  # pragma: no cover
            return HTMLResponse(f"<h1>{exc.status_code}</h1>", status_code=exc.status_code)

    @app.exception_handler(404)
    async def _not_found(request: Request, exc):
        return await _http_error(request, HTTPException(404, "not found"))

    @app.exception_handler(Exception)
    async def _server_error(request: Request, exc: Exception):
        # Starlette runs this outside SecurityMiddleware, so the response must carry the security headers itself.
        log.error("unhandled %s on %s", type(exc).__name__, request.url.path)      # type and path only: no message, no PII
        secure = portal.cfg.cookie_secure
        if request.url.path.startswith("/api/"):
            resp = JSONResponse({"detail": "internal error"}, status_code=500)
        else:
            try:
                resp = render(request, "error.html", status_code=500, code=500, detail="")
            except Exception:  # noqa: BLE001 - the error page itself must never raise
                resp = HTMLResponse("<h1>500</h1><p>Something went wrong on our side.</p>", status_code=500)
        apply_security_headers(resp.headers, secure=secure)
        return resp

    app.add_middleware(BodyLimitMiddleware, limit=portal.cfg.upload_max_bytes + 64 * 1024)
    app.add_middleware(SecurityMiddleware, secure=portal.cfg.cookie_secure)
    return app


def app_factory() -> FastAPI:
    """For `uvicorn trustportal.app:app_factory --factory` (env TRUST_HOME + TRUST_CLIENT)."""
    slug = os.environ.get("TRUST_CLIENT")
    if not slug:
        raise RuntimeError("TRUST_CLIENT (client slug) is not set")
    from .logsafe import install_on_uvicorn
    install_on_uvicorn()          # also when started as `uvicorn ... --factory`, not only via `trust portal serve`
    return create_app(slug)
