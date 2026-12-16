import os
import re
import shutil
import tempfile
from pathlib import Path

import pyotp
import pytest
from fastapi.testclient import TestClient

from trustkit.cli import main
from trustportal.app import create_app
from trustportal.mailer import MemoryMailer

_TEMPLATE: list[Path] = []


def _template_client() -> Path:
    if not _TEMPLATE:
        root = Path(tempfile.mkdtemp(prefix="portal-tpl-"))
        old = os.environ.get("TRUST_HOME")
        os.environ["TRUST_HOME"] = str(root)
        try:
            assert main(["--no-git", "client", "init", "demo-portal", "--name", "Demo Portal Co",
                         "--frameworks", "soc2-2017,iso27001-2022"]) == 0
        finally:
            if old is None:
                os.environ.pop("TRUST_HOME", None)
            else:
                os.environ["TRUST_HOME"] = old
        _TEMPLATE.append(root / "clients" / "demo-portal")
    return _TEMPLATE[0]


class Env:
    """A temp client + app + helpers. Users are synthetic (example.com)."""

    def __init__(self, home: Path, monkeypatch):
        self.home, self.slug = home, "demo-portal"
        monkeypatch.setenv("TRUST_HOME", str(home))
        monkeypatch.delenv("TRUST_CONTENT", raising=False)       # platform content/ from the repo is used
        self.dir = home / "clients" / self.slug
        self.dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(_template_client(), self.dir)               # `client init` takes seconds: do it once per session
        self.mailer = MemoryMailer()
        self.app = create_app(self.slug, mailer=self.mailer)
        self.portal = self.app.state.portal
        self.totp: dict[str, str] = {}

    def rebuild(self, cfg):
        """Recreate the app with a given PortalConfig (same client dir, same mailer)."""
        self.app = create_app(self.slug, mailer=self.mailer, cfg=cfg)
        self.portal = self.app.state.portal
        return self

    def client(self) -> TestClient:
        return TestClient(self.app, base_url="https://testserver", follow_redirects=False)

    def csrf(self, c: TestClient, path: str = "/login") -> str:
        r = c.get(path)
        m = re.search(r'name="csrf" value="([^"]+)"', r.text)
        assert m, f"no csrf on {path}: {r.status_code}"
        return m.group(1)

    def approve_policy(self, pid: str = "POL-103", by: str = "CEO"):
        """Copy the shipped policy templates into the client and approve one (trustkit.policies)."""
        from trustkit import policies
        c = self.portal.ctx()
        if not (self.dir / "policies").exists() or not list((self.dir / "policies").glob("*.md")):
            policies.init_policies(c)
        pol, _entries, _warn = policies.approve_policy(c, pid, by, now=self.portal.now())
        return pol

    def add(self, email: str, role: str, **kw):
        return self.portal.add_user(email, role, **kw)

    def login(self, email: str, c: TestClient | None = None) -> TestClient:
        c = c or self.client()
        tok = self.csrf(c)
        n = len(self.mailer.sent)
        assert c.post("/login/email", data={"email": email, "csrf": tok}).status_code == 303
        assert len(self.mailer.sent) == n + 1, "no code mailed"
        code = re.search(r"code is (\d{6})", self.mailer.sent[-1][2]).group(1)
        tok = self.csrf(c, "/login/code")
        r = c.post("/login/code", data={"code": code, "csrf": tok})
        assert r.status_code == 303, r.text
        if r.headers["location"] == "/login/totp":
            tok = self.csrf(c, "/login/totp")
            page = c.get("/login/totp").text
            m = re.search(r"Key: <code>([A-Z2-7]+)</code>", page)
            if m:
                self.totp[email] = m.group(1)
            r = c.post("/login/totp", data={"code": pyotp.TOTP(self.totp[email]).at(self.portal.now()), "csrf": tok})
            assert r.status_code == 303, r.text
        return c

    def post(self, c: TestClient, path: str, data: dict | None = None, page: str = "/", **kw):
        return c.post(path, data={"csrf": self.csrf(c, page), **(data or {})}, **kw)


@pytest.fixture(autouse=True)
def _fresh_caches():
    """The chain-verify and trend caches are module-level: start every test with them empty."""
    from trustportal import admin, views
    views._CHAIN_CACHE.clear()
    admin._TREND_CACHE.clear()
    yield


@pytest.fixture
def env(trust_home, monkeypatch):
    return Env(trust_home, monkeypatch)
