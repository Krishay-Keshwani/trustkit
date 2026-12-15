"""Server-side sessions. The cookie carries only <sid>.<hmac>; the DB stores sha256(sid)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta

from .core import Portal


@dataclass
class Session:
    sid_hash: str
    user_id: int | None
    pending_user_id: int | None
    stage: str          # anon | mfa | totp_enrol | active
    csrf: str
    flash: str | None


def cookie_name(portal: Portal) -> str:
    return "__Host-tp_session" if portal.cfg.cookie_secure else "tp_session"


def _sig(portal: Portal, sid: str) -> str:
    return hmac.new(portal.secret, b"session:" + sid.encode(), hashlib.sha256).hexdigest()[:32]


def _hash(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()


def create(portal: Portal, *, user_id: int | None = None, pending_user_id: int | None = None,
           stage: str = "anon") -> tuple[str, Session]:
    sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    now = portal.now()
    portal.db.run(
        "INSERT INTO sessions(sid_hash, user_id, pending_user_id, stage, csrf, created_at, expires_at, last_seen) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (_hash(sid), user_id, pending_user_id, stage, csrf, portal.iso(now),
         portal.iso(now + timedelta(hours=portal.cfg.session_hours)), portal.iso(now)))
    return f"{sid}.{_sig(portal, sid)}", Session(_hash(sid), user_id, pending_user_id, stage, csrf, None)


def _signed_sid(portal: Portal, cookie: str | None) -> str | None:
    """The session id inside a cookie carrying this portal's signature, else None (no DB access). Compares bytes:
    hmac.compare_digest on two str raises TypeError when either holds non-ASCII text, and a cookie is attacker-chosen."""
    if not cookie or "." not in cookie:
        return None
    sid, _, sig = cookie.rpartition(".")
    if hmac.compare_digest(sig.encode("utf-8", "surrogateescape"), _sig(portal, sid).encode()):
        return sid
    return None


def issued_here(portal: Portal, cookie: str | None) -> bool:
    """True when the cookie carries this portal's signature (no DB access). Cookies ignore ports, so a cookie from
    another portal on the same host reaches us too; only a cookie we signed can mean "your session ended"."""
    return _signed_sid(portal, cookie) is not None


def load(portal: Portal, cookie: str | None) -> Session | None:
    sid = _signed_sid(portal, cookie)
    if sid is None:
        return None
    row = portal.db.one("SELECT * FROM sessions WHERE sid_hash=?", (_hash(sid),))
    if not row:
        return None
    now = portal.now()
    idle = timedelta(minutes=portal.cfg.idle_minutes)
    if row["expires_at"] <= portal.iso(now) or row["last_seen"] <= portal.iso(now - idle):
        destroy(portal, row["sid_hash"])
        return None
    if row["last_seen"] <= portal.iso(now - timedelta(seconds=60)):
        portal.db.run("UPDATE sessions SET last_seen=? WHERE sid_hash=?", (portal.iso(now), row["sid_hash"]))
    return Session(row["sid_hash"], row["user_id"], row["pending_user_id"], row["stage"], row["csrf"], row["flash"])


def destroy(portal: Portal, sid_hash: str) -> None:
    portal.db.run("DELETE FROM sessions WHERE sid_hash=?", (sid_hash,))


def set_flash(portal: Portal, sess: Session, msg: str) -> None:
    portal.db.run("UPDATE sessions SET flash=? WHERE sid_hash=?", (msg, sess.sid_hash))


def pop_flash(portal: Portal, sess: Session) -> str | None:
    if sess.flash:
        portal.db.run("UPDATE sessions SET flash=NULL WHERE sid_hash=?", (sess.sid_hash,))
    return sess.flash


def set_pending(portal: Portal, sess: Session, uid: int | None) -> None:
    portal.db.run("UPDATE sessions SET pending_user_id=? WHERE sid_hash=?", (uid, sess.sid_hash))
    sess.pending_user_id = uid
