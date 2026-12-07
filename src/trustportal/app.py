"""FastAPI application factory. One deployment serves exactly one client."""
from __future__ import annotations

import importlib
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from trustkit.client import client_dir as _client_dir

from .core import Portal
from .mailer import Mailer
from .web import PKG, BodyLimitMiddleware, NeedLogin, SecurityMiddleware, render

log = logging.getLogger("trustportal")
ROUTERS = ["auth", "admin", "owner", "policies", "training", "access_review", "auditor", "vendor", "trustcenter", "api"]


def create_app(slug: str, *, client_dir: Path | None = None, mailer: Mailer | None = None, clock=None,
               content_dir: Path | None = None, cfg=None) -> FastAPI:
    d = Path(client_dir) if client_dir else _client_dir(slug)
    if not (d / "program.yaml").exists():
        raise FileNotFoundError(f"unknown client {slug!r}: {d / 'program.yaml'} missing")
    portal = Portal(d, slug, cfg=cfg, mailer=mailer, clock=clock, content_dir=content_dir)
    app = FastAPI(title=f"Trust portal ({slug})", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.portal = portal
    app.mount("/static", StaticFiles(directory=str(PKG / "static")), name="static")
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

    app.add_middleware(BodyLimitMiddleware, limit=portal.cfg.upload_max_bytes + 64 * 1024)
    app.add_middleware(SecurityMiddleware, secure=portal.cfg.cookie_secure)
    return app


def app_factory() -> FastAPI:
    """For `uvicorn trustportal.app:app_factory --factory` (env TRUST_HOME + TRUST_CLIENT)."""
    slug = os.environ.get("TRUST_CLIENT")
    if not slug:
        raise RuntimeError("TRUST_CLIENT (client slug) is not set")
    return create_app(slug)
