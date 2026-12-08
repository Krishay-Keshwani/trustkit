"""Portal service object: state, users, audit log, rate limits, evidence + git helpers."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import yaml

from trustkit import datasets
from trustkit.catalog import Catalog
from trustkit.client import git_commit
from trustkit.commands._util import Ctx
from trustkit.evidence import EvidenceStore
from trustkit.models import Program
from trustkit.redact import redact

from .config import PortalConfig, ensure_gitignore, load_config, portal_dir, session_secret
from .db import DB, ROLES
from .mailer import Mailer, build_mailer

log = logging.getLogger("trustportal")
EMAIL_RE = re.compile(r"^[^@\s<>\"',;]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,}$")
GENESIS = "0" * 64


def mask_email(email: str) -> str:
    local, _, dom = email.partition("@")
    return f"{local[:1]}***@{dom}"


def normalise_expiry(value: str | None) -> str | None:
    """Date-only values expire at the end of that (UTC) day; naive datetimes are taken as UTC."""
    if not value:
        return None
    v = value.strip()
    dt = datetime.fromisoformat(v + "T23:59:59" if len(v) <= 10 else v)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def normalise_email(email: str) -> str:
    e = (email or "").strip().lower()
    if not EMAIL_RE.match(e):
        raise ValueError("invalid email address")
    return e


class Portal:
    def __init__(self, client_dir: Path, slug: str, *, cfg: PortalConfig | None = None, mailer: Mailer | None = None,
                 clock: Callable[[], datetime] | None = None, content_dir: Path | None = None):
        self.dir = Path(client_dir)
        self.slug = slug
        self.cfg = cfg or load_config(self.dir)
        ensure_gitignore(self.dir)
        self.pdir = portal_dir(self.dir)
        self.pdir.mkdir(parents=True, exist_ok=True)
        self.db = DB(self.pdir / "app.db")
        self.mailer = mailer or build_mailer(self.cfg.mailer, self.pdir / "outbox")
        self.secret = session_secret(self.dir, self.cfg)
        self.catalog = Catalog.for_client(self.dir)
        self.lock = threading.RLock()            # serialises evidence writes + git commits (single process)
        self._clock = clock
        self.content_dir = content_dir
        self.salt = datasets._salt(self.dir)

    # ------------------------------------------------------------------ basics
    def now(self) -> datetime:
        return self._clock() if self._clock else datetime.now(timezone.utc)

    def iso(self, dt: datetime | None = None) -> str:
        return (dt or self.now()).isoformat(timespec="seconds")

    def ctx(self) -> Ctx:
        program = Program.model_validate(yaml.safe_load((self.dir / "program.yaml").read_text(encoding="utf-8")))
        return Ctx(self.slug, self.dir, program, self.catalog, EvidenceStore(self.dir))

    def hkey(self, kind: str, value: str) -> str:
        return hmac.new(self.secret, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()

    def person_id(self, email: str) -> str:
        return datasets.person_id(self.salt, email)

    # ------------------------------------------------------------------ audit log (append-only, hash-chained)
    def audit(self, actor: int | None, action: str, object_id: str = "") -> None:
        with self.db.tx() as c:
            row = c.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
            prev = row[0] if row else GENESIS
            ts = self.iso()
            h = hashlib.sha256(f"{prev}|{ts}|{actor}|{action}|{object_id}".encode()).hexdigest()
            c.execute("INSERT INTO audit_log(ts, actor_user_id, action, object_id, prev_hash, entry_hash) VALUES (?,?,?,?,?,?)",
                      (ts, actor, action, str(object_id), prev, h))

    def audit_rows(self, after_id: int = 0, limit: int | None = None) -> list[dict]:
        sql = "SELECT id, ts, actor_user_id, action, object_id, prev_hash, entry_hash FROM audit_log WHERE id > ? ORDER BY id"
        params: tuple = (after_id,)
        if limit:
            sql += " LIMIT ?"
            params += (limit,)
        return [dict(r) for r in self.db.q(sql, params)]

    def audit_verify(self) -> list[str]:
        problems, prev = [], GENESIS
        for r in self.audit_rows():
            h = hashlib.sha256(f"{prev}|{r['ts']}|{r['actor_user_id']}|{r['action']}|{r['object_id']}".encode()).hexdigest()
            if r["prev_hash"] != prev or r["entry_hash"] != h:
                problems.append(f"audit row {r['id']}: chain broken")
            prev = r["entry_hash"]
        return problems

    # ------------------------------------------------------------------ rate limiting
    def rate_allow(self, kind: str, value: str, limit: int) -> bool:
        """Count-and-check in one step. Returns False (without recording) once `limit` events are in the window."""
        key = self.hkey(kind, value)
        now = self.now().timestamp()
        window = self.cfg.limits.window_minutes * 60
        with self.db.tx() as c:
            c.execute("DELETE FROM rate_events WHERE ts < ?", (now - window * 4,))
            n = c.execute("SELECT COUNT(*) FROM rate_events WHERE key=? AND ts>=?", (key, now - window)).fetchone()[0]
            if n >= limit:
                return False
            c.execute("INSERT INTO rate_events(key, ts) VALUES (?,?)", (key, now))
            return True

    def rate_blocked(self, kind: str, value: str, limit: int) -> bool:
        key = self.hkey(kind, value)
        now = self.now().timestamp()
        n = self.db.one("SELECT COUNT(*) FROM rate_events WHERE key=? AND ts>=?",
                        (key, now - self.cfg.limits.window_minutes * 60))[0]
        return n >= limit

    def rate_record(self, kind: str, value: str) -> None:
        self.db.run("INSERT INTO rate_events(key, ts) VALUES (?,?)", (self.hkey(kind, value), self.now().timestamp()))

    # ------------------------------------------------------------------ users
    def user_by_email(self, email: str) -> dict | None:
        try:
            e = normalise_email(email)
        except ValueError:
            return None
        r = self.db.one("SELECT * FROM users WHERE email=?", (e,))
        return dict(r) if r else None

    def user_by_id(self, uid: int) -> dict | None:
        r = self.db.one("SELECT * FROM users WHERE id=?", (uid,))
        return dict(r) if r else None

    def user_active(self, u: dict) -> bool:
        if u["revoked_at"]:
            return False
        return not (u["expires_at"] and u["expires_at"] <= self.iso())

    def add_user(self, email: str, role: str, *, owner_roles: list[str] | None = None, name: str = "",
                 expires_at: str | None = None, vendor_name: str | None = None, actor: int | None = None) -> dict:
        if role not in ROLES:
            raise ValueError(f"role must be one of {', '.join(ROLES)}")
        e = normalise_email(email)
        expires_at = normalise_expiry(expires_at)
        roles_json = json.dumps(sorted(set(owner_roles or [])))
        existing = self.user_by_email(e)
        with self.db.tx() as c:
            if existing:
                c.execute("UPDATE users SET role=?, owner_roles=?, name=COALESCE(NULLIF(?, ''), name), expires_at=?, "
                          "vendor_name=COALESCE(?, vendor_name), revoked_at=NULL WHERE id=?",
                          (role, roles_json, name, expires_at, vendor_name, existing["id"]))
                uid = existing["id"]
            else:
                uid = c.execute("INSERT INTO users(email, name, role, owner_roles, person_id, vendor_name, expires_at, created_at)"
                                " VALUES (?,?,?,?,?,?,?,?)",
                                (e, name, role, roles_json, self.person_id(e), vendor_name, expires_at, self.iso())).lastrowid
        self.audit(actor, "user.update" if existing else "user.add", str(uid))
        return self.user_by_id(uid)  # type: ignore[return-value]

    def revoke_user(self, email: str, actor: int | None = None) -> bool:
        u = self.user_by_email(email)
        if not u:
            return False
        self.db.run("UPDATE users SET revoked_at=? WHERE id=?", (self.iso(), u["id"]))
        self.audit(actor, "user.revoke", str(u["id"]))
        return True

    def revoke_user_id(self, uid: int, actor: int | None = None) -> bool:
        u = self.user_by_id(uid)
        if not u:
            return False
        self.db.run("UPDATE users SET revoked_at=? WHERE id=?", (self.iso(), uid))
        self.audit(actor, "user.revoke", str(uid))
        return True

    def list_users(self) -> list[dict]:
        return [dict(r) for r in self.db.q("SELECT * FROM users ORDER BY id")]

    # ------------------------------------------------------------------ evidence + git
    def commit(self, msg: str) -> None:
        if not self.cfg.commit or not (self.dir / ".git").exists():
            return
        try:
            git_commit(self.dir, msg)
        except Exception:  # never fail a user action because git failed; never log output (may hold paths)
            log.warning("git commit failed for client repo")

    def add_manual_evidence(self, data: bytes, *, name: str, spec: str, method: str, note: str = "",
                            text: bool = True, extra: dict | None = None) -> dict:
        with self.lock:
            c = self.ctx()
            s = c.catalog.evidence_spec(spec)
            if s.kind != "manual":
                raise ValueError(f"{spec} is not a manual evidence spec")
            if text:
                data = redact(data.decode("utf-8", errors="replace"), c.program.redact_emails).encode("utf-8")
            e = c.store.add_bytes(data, name=name, now=self.now(),
                                  meta={"source": "portal", "spec": spec, "method": method, "note": note, **(extra or {})})
            self.commit(f"portal: {e['id']} {spec}")
        log.info("evidence added id=%s spec=%s bytes=%d", e["id"], spec, len(data))
        return e

    def add_json_evidence(self, obj: object, *, name: str, spec: str, method: str, note: str = "") -> dict:
        return self.add_manual_evidence(json.dumps(obj, indent=2, sort_keys=True, default=str).encode("utf-8"),
                                        name=name, spec=spec, method=method, note=note)

    def write_dataset(self, dataset: str, source: str, rows: list[dict], method: str = "") -> dict:
        with self.lock:
            c = self.ctx()
            e = datasets.write_snapshot(c.dir, c.store, c.program, dataset, source, rows, now=self.now(), method=method)
            self.commit(f"portal: dataset {dataset}/{source} {e['id']}")
        log.info("dataset snapshot id=%s dataset=%s records=%d", e["id"], dataset, len(rows))
        return e
