"""Portal configuration: <client>/portal/config.yaml. Secrets are referenced by env-var NAME only."""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OIDCConfig(_S):
    issuer: str
    client_id_env: str                      # NAME of the env var holding the client id
    client_secret_env: str                  # NAME of the env var holding the client secret
    redirect_uri: str | None = None         # default: <base_url>/login/oidc/callback
    scopes: list[str] = Field(default_factory=lambda: ["openid", "email"])
    response_mode: Literal["form_post", "query"] = "form_post"   # form_post keeps the code out of URLs


class SmtpConfig(_S):
    host_env: str = "SMTP_HOST"
    port_env: str = "SMTP_PORT"
    user_env: str = "SMTP_USER"
    password_env: str = "SMTP_PASSWORD"
    starttls: bool = True


class MailerConfig(_S):
    type: Literal["file", "smtp"] = "file"
    from_addr: str = "trust-portal@localhost"
    smtp: SmtpConfig = Field(default_factory=SmtpConfig)


class TrustCenterConfig(_S):
    report_available: list[str] = Field(default_factory=list)   # framework ids shown as "report available on request"
    default_access_days: int = Field(default=7, ge=1, le=90)


class ApiConfig(_S):
    token_sha256: str | None = None         # hex sha256 of the bearer token
    token_env: str | None = None            # NAME of an env var holding the bearer token (hashed at start-up)


class Limits(_S):
    code_requests_per_email: int = 5        # per window
    code_requests_per_ip: int = 20
    verify_attempts_per_ip: int = 40
    api_failures_per_ip: int = 30
    access_requests_per_ip: int = 10
    window_minutes: int = 15


class Deadlines(_S):
    policy_days: int = Field(default=30, ge=1, le=365)      # days to acknowledge a policy
    training_days: int = Field(default=60, ge=1, le=365)    # days to complete training


class PortalConfig(_S):
    base_url: str = ""
    cookie_secure: bool = True              # false only honoured for loopback dev (enforced by `trust portal serve`)
    session_hours: int = Field(default=8, ge=1, le=72)
    idle_minutes: int = Field(default=60, ge=5, le=1440)
    session_secret_env: str | None = None
    client_ip_header: str = ""              # e.g. CF-Connecting-IP when behind Cloudflare Tunnel; empty = socket peer
    ingest_secret_env: str | None = None
    ingest_max_bytes: int = 2 * 1024 * 1024
    upload_max_bytes: int = 10 * 1024 * 1024
    policy_ack_evidence: Literal["manual", "each"] = "manual"
    commit: bool = True                     # git-commit the client repo after evidence is written
    oidc: OIDCConfig | None = None
    mailer: MailerConfig = Field(default_factory=MailerConfig)
    trustcenter: TrustCenterConfig = Field(default_factory=TrustCenterConfig)
    api: ApiConfig = Field(default_factory=ApiConfig)
    limits: Limits = Field(default_factory=Limits)
    deadlines: Deadlines = Field(default_factory=Deadlines)


def portal_dir(client_dir: Path) -> Path:
    return Path(client_dir) / "portal"


def load_config(client_dir: Path) -> PortalConfig:
    f = portal_dir(client_dir) / "config.yaml"
    if not f.exists():
        return PortalConfig()
    return PortalConfig.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})


def ensure_gitignore(client_dir: Path) -> None:
    """The portal's app state (SQLite, outbox, session key) must never be committed."""
    gi = Path(client_dir) / ".gitignore"
    lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    if not any(x.strip() in ("portal/", "/portal/", "portal") for x in lines):
        lines.append("portal/")
        gi.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def session_secret(client_dir: Path, cfg: PortalConfig) -> bytes:
    if cfg.session_secret_env:
        v = os.environ.get(cfg.session_secret_env)
        if v:
            return v.encode()
    d = portal_dir(client_dir)
    d.mkdir(parents=True, exist_ok=True)
    f = d / "session.key"
    if not f.exists():
        f.write_text(secrets.token_hex(32), encoding="utf-8")
        try:
            f.chmod(0o600)
        except OSError:  # pragma: no cover - Windows
            pass
    return f.read_text(encoding="utf-8").strip().encode()
