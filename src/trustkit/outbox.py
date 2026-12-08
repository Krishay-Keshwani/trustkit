"""Local outbox of owner messages (.eml files) plus the owners.yaml / notify.yaml client files.

owners.yaml  {owner_role: [emails]}   local only; kept out of git and never copied into evidence
notify.yaml  {host_env, port, user_env, password_env, from}   env var NAMES only, never values
Email addresses are never logged or printed; callers report counts.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

OUTBOX = "outbox"
IGNORE_LINES = ("owners.yaml", "outbox/")
_EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


class NotifyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    host_env: str                          # NAME of the env var holding the SMTP host
    port: int = Field(default=587, ge=1, le=65535)
    user_env: str | None = None            # NAME of the env var holding the SMTP user
    password_env: str | None = None        # NAME of the env var holding the SMTP password
    from_: str = Field(alias="from")       # sender address


def load_notify_config(client_dir: Path) -> NotifyConfig | None:
    f = Path(client_dir) / "notify.yaml"
    if not f.exists():
        return None
    try:
        return NotifyConfig.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except ValidationError as exc:
        raise ValueError(f"notify.yaml invalid: {len(exc.errors())} problem(s); fields: "
                         + ", ".join(sorted({str(e['loc'][0]) for e in exc.errors() if e['loc']}))) from None


def load_owners(client_dir: Path) -> dict[str, list[str]]:
    f = Path(client_dir) / "owners.yaml"
    if not f.exists():
        return {}
    data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in data.values()):
        raise ValueError("owners.yaml must map owner role -> list of email addresses")
    bad = sum(1 for v in data.values() for x in v if not _EMAIL.match(x))
    if bad:
        raise ValueError(f"owners.yaml has {bad} invalid address(es)")
    return {str(k): list(v) for k, v in data.items()}


def ensure_gitignore(client_dir: Path) -> None:
    """Keep owners.yaml and outbox/ out of the client's git history (they hold addresses)."""
    f = Path(client_dir) / ".gitignore"
    have = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    missing = [x for x in IGNORE_LINES if x not in have]
    if missing:
        f.write_text("".join(line + "\n" for line in have + missing), encoding="utf-8", newline="\n")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "role"


def write_message(client_dir: Path, role: str, subject: str, body: str, *, kind: str,
                  now: datetime | None = None) -> Path:
    """Write one .eml into <client>/outbox/. Recipients come from owners.yaml (may be empty)."""
    client_dir = Path(client_dir)
    now = now or datetime.now(timezone.utc)
    ensure_gitignore(client_dir)
    cfg = load_notify_config(client_dir)
    msg = EmailMessage(policy=policy.default)
    msg["Subject"] = subject
    msg["From"] = cfg.from_ if cfg else "trust@localhost"
    recipients = load_owners(client_dir).get(role, [])
    if recipients:
        msg["To"] = ", ".join(recipients)
    msg["Date"] = now
    msg["X-Owner-Role"] = role
    msg["X-Trust-Kind"] = kind
    msg.set_content(body)
    out = client_dir / OUTBOX
    out.mkdir(exist_ok=True)
    digest = hashlib.sha256(f"{role}|{subject}|{body}".encode()).hexdigest()[:8]
    path = out / f"{now:%Y%m%dT%H%M%SZ}-{_slug(role)}-{kind}-{digest}.eml"
    n = 1
    while path.exists():
        n += 1
        path = out / f"{now:%Y%m%dT%H%M%SZ}-{_slug(role)}-{kind}-{digest}-{n}.eml"
    path.write_bytes(bytes(msg))
    return path


def read_message(path: Path) -> EmailMessage:
    return BytesParser(policy=policy.default).parsebytes(Path(path).read_bytes())  # type: ignore[return-value]


def list_outbox(client_dir: Path) -> list[Path]:
    d = Path(client_dir) / OUTBOX
    return sorted(d.glob("*.eml")) if d.exists() else []
