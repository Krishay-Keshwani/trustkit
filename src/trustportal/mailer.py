"""Mailer interface. Default implementation writes .eml files (dev); SMTP reads env-var NAMES from config."""
from __future__ import annotations

import os
import secrets
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

from .config import MailerConfig


class Mailer:
    def send(self, to: str, subject: str, body: str) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class FileMailer(Mailer):
    """Dev mailer: <client>/portal/outbox/<utc>-<rand>.eml (file names never contain addresses)."""

    def __init__(self, outbox: Path, from_addr: str):
        self.outbox = Path(outbox)
        self.from_addr = from_addr

    def send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.from_addr, to, subject
        msg.set_content(body)
        self.outbox.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}-{secrets.token_hex(3)}.eml"
        (self.outbox / name).write_bytes(bytes(msg))


class SmtpMailer(Mailer):
    def __init__(self, cfg: MailerConfig):
        self.cfg = cfg

    def send(self, to: str, subject: str, body: str) -> None:
        s = self.cfg.smtp
        host, port = os.environ.get(s.host_env), os.environ.get(s.port_env, "587")
        if not host:
            raise RuntimeError(f"SMTP host env var {s.host_env} is not set")
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.cfg.from_addr, to, subject
        msg.set_content(body)
        with smtplib.SMTP(host, int(port), timeout=20) as smtp:
            if s.starttls:
                smtp.starttls()
            user, pw = os.environ.get(s.user_env), os.environ.get(s.password_env)
            if user and pw:
                smtp.login(user, pw)
            smtp.send_message(msg)


class MemoryMailer(Mailer):
    """For tests: keeps messages in a list."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))


def build_mailer(cfg: MailerConfig, outbox: Path) -> Mailer:
    return SmtpMailer(cfg) if cfg.type == "smtp" else FileMailer(outbox, cfg.from_addr)
