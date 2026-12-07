"""Owner digests and outbox delivery.

Digests are built from computed status (failing / error / stale / no-evidence controls grouped by the
control's owner_role) plus policies that are unapproved or past their review date. Messages land in
<client>/outbox/*.eml. Delivery uses smtplib with credentials read from env vars NAMED in notify.yaml.
Counts are reported; email addresses never are.
"""
from __future__ import annotations

import os
import re
import smtplib
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

import yaml

from . import outbox

ATTENTION = ("fail", "error", "stale", "no-evidence")
_RANK = {s: i for i, s in enumerate(ATTENTION)}
_FM = re.compile(r"\A---\r?\n(.*?)\r?\n---", re.S)


@dataclass
class Digest:
    role: str
    subject: str
    body: str
    controls: int
    policies: int


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(d.day, [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    return date(year, month, day)


def _as_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def due_policies(client_dir: Path, today: date) -> list[tuple[str, str, str, str]]:
    """(owner_role, policy id, reason, due) for unapproved or overdue policies. Tolerant of other front matter."""
    out = []
    d = Path(client_dir) / "policies"
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        m = _FM.match(f.read_text(encoding="utf-8", errors="replace"))
        if not m:
            continue
        try:
            meta = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            continue
        if not isinstance(meta, dict) or not meta.get("owner_role"):
            continue
        pid = str(meta.get("id") or f.stem)
        approved = _as_date(meta.get("approved_at"))
        if approved is None:
            out.append((str(meta["owner_role"]), pid, "UNAPPROVED", "-"))
            continue
        try:
            cycle = int(meta.get("review_cycle_months") or 12)
        except (TypeError, ValueError):
            cycle = 12
        due = _add_months(approved, cycle)
        if due < today:
            out.append((str(meta["owner_role"]), pid, "OVERDUE", due.isoformat()))
    return out


def build_digests(c, status: dict, today: date | None = None) -> list[Digest]:
    today = today or datetime.now(timezone.utc).date()
    items: dict[str, list[tuple[str, str, str, list[str]]]] = defaultdict(list)
    for cid, ctl in status.get("controls", {}).items():
        st = ctl.get("status")
        spec = c.catalog.controls.get(cid)
        if st not in ATTENTION or spec is None:
            continue
        bad = [f"{sid} {s['status']}" for sid, s in sorted(ctl.get("specs", {}).items()) if s.get("status") in ATTENTION]
        items[spec.owner_role].append((st, cid, spec.title, bad))
    pols: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for role, pid, reason, due in due_policies(c.dir, today):
        pols[role].append((pid, reason, due))
    digests = []
    for role in sorted(set(items) | set(pols)):
        rows = sorted(items.get(role, []), key=lambda r: (_RANK[r[0]], r[1]))
        lines = [f"Readiness digest for {c.program.name} ({c.slug}), {today.isoformat()}", f"Owner role: {role}", ""]
        if rows:
            lines.append(f"Controls needing attention ({len(rows)}):")
            lines += [f"  {st.upper():12} {cid}  {title}" + (f"  [{', '.join(bad)}]" if bad else "") for st, cid, title, bad in rows]
            lines.append("")
        if pols.get(role):
            lines.append(f"Policies due ({len(pols[role])}):")
            lines += [f"  {reason:10} {pid}" + (f"  (review was due {due})" if due != "-" else "") for pid, reason, due in pols[role]]
            lines.append("")
        lines += [f"Next: trust fixit {c.slug} (failing automated checks) or trust status {c.slug}.",
                  "Readiness signal from the platform; not an audit opinion."]
        subject = f"[{c.slug}] readiness digest: {len(rows)} control(s), {len(pols.get(role, []))} policy(ies) need attention"
        digests.append(Digest(role, subject, "\n".join(lines) + "\n", len(rows), len(pols.get(role, []))))
    return digests


def write_digests(c, status: dict, now: datetime | None = None) -> tuple[list[Path], int]:
    """-> (files written, number of digests whose role has no address in owners.yaml)"""
    now = now or datetime.now(timezone.utc)
    owners = outbox.load_owners(c.dir)
    paths, unaddressed = [], 0
    for d in build_digests(c, status, now.date()):
        paths.append(outbox.write_message(c.dir, d.role, d.subject, d.body, kind="digest", now=now))
        unaddressed += not owners.get(d.role)
    return paths, unaddressed


@dataclass
class SendResult:
    messages: int = 0          # messages in the outbox
    recipients: int = 0        # distinct addresses that would receive/received mail (count only)
    sent: int = 0
    skipped_no_recipient: int = 0
    failed: int = 0


def _connect(cfg: outbox.NotifyConfig, env: Mapping[str, str], factory: Callable | None):
    host = env.get(cfg.host_env)
    if not host:
        raise ValueError(f"environment variable {cfg.host_env} (SMTP host) is not set")
    if factory:
        smtp = factory(host, cfg.port)
    elif cfg.port == 465:
        smtp = smtplib.SMTP_SSL(host, cfg.port, timeout=30)
    else:
        smtp = smtplib.SMTP(host, cfg.port, timeout=30)
    if not factory and cfg.port != 465:
        smtp.ehlo()
        if smtp.has_extn("starttls"):
            smtp.starttls()
            smtp.ehlo()
    if cfg.user_env or cfg.password_env:
        user, pw = env.get(cfg.user_env or ""), env.get(cfg.password_env or "")
        if not user or not pw:
            smtp.quit()
            raise ValueError(f"environment variables {cfg.user_env} / {cfg.password_env} must both be set")
        smtp.login(user, pw)
    return smtp


def send_outbox(c, *, send: bool = False, env: Mapping[str, str] | None = None,
                smtp_factory: Callable | None = None) -> SendResult:
    """Dry-run by default. With send=True each message is delivered and moved to outbox/sent/."""
    env = os.environ if env is None else env
    owners = outbox.load_owners(c.dir)
    res = SendResult()
    queue = []
    seen: set[str] = set()
    for path in outbox.list_outbox(c.dir):
        msg = outbox.read_message(path)
        res.messages += 1
        if not msg["To"]:
            role = str(msg["X-Owner-Role"] or "")
            if owners.get(role):
                msg["To"] = ", ".join(owners[role])
        addrs = [a.strip() for a in str(msg["To"] or "").split(",") if a.strip()]
        if not addrs:
            res.skipped_no_recipient += 1
            continue
        seen.update(a.lower() for a in addrs)
        queue.append((path, msg, addrs))
    res.recipients = len(seen)
    if not send or not queue:
        return res
    cfg = outbox.load_notify_config(c.dir)
    if cfg is None:
        raise ValueError("notify.yaml is required to send (host_env, port, user_env, password_env, from)")
    smtp = _connect(cfg, env, smtp_factory)
    sent_dir = c.dir / outbox.OUTBOX / "sent"
    try:
        for path, msg, addrs in queue:
            try:
                if "From" in msg:
                    del msg["From"]
                msg["From"] = cfg.from_
                smtp.send_message(msg, from_addr=cfg.from_, to_addrs=addrs)
            except smtplib.SMTPException:
                res.failed += 1
                continue
            sent_dir.mkdir(exist_ok=True)
            path.replace(sent_dir / path.name)
            res.sent += 1
    finally:
        try:
            smtp.quit()
        except smtplib.SMTPException:
            pass
    return res
